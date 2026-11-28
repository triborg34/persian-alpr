"""Camera workers: pull the freshest RTSP frame and run the ALPR engine."""
from __future__ import annotations

import asyncio
import os
import threading
import time
from typing import Any, Dict, Optional, Set

import cv2

from backend import db
from backend.grabber import FreshestFrame
from engine import ALPREngine, annotate, imwrite_safe, safe_filename

PREVIEW_W = 720
FRAME_W = 1280  # stored full-frame snapshot width
DEDUPE_S = float(os.environ.get("ALPR_DEDUPE_S", "45"))


class EventBus:
    """Fan-out of detection events from worker threads to websocket clients."""

    def __init__(self) -> None:
        self._subs: Set[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = set()
        self._lock = threading.Lock()

    def subscribe(self, loop: asyncio.AbstractEventLoop, q: asyncio.Queue) -> None:
        with self._lock:
            self._subs.add((loop, q))

    def unsubscribe(self, loop: asyncio.AbstractEventLoop, q: asyncio.Queue) -> None:
        with self._lock:
            self._subs.discard((loop, q))

    def publish(self, payload: Dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subs)
        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(q.put_nowait, payload)
            except Exception:
                self.unsubscribe(loop, q)


bus = EventBus()


class CameraWorker(threading.Thread):
    def __init__(self, cam: Dict[str, Any], engine: ALPREngine):
        super().__init__(daemon=True, name=f"cam-{cam['id']}")
        self.cam = cam
        self.engine = engine
        self.sid = int(cam["id"])
        self.url = str(cam["url"])
        self.fps_limit = float(cam.get("fps_limit") or 4.0)
        self.conf = float(cam.get("conf") or 0.35)
        self.stop_flag = threading.Event()
        self.status = "idle"
        self.error: Optional[str] = None
        self.last_frame_ts = 0.0
        self.frames_read = 0
        self.plates_read = 0
        self.preview: Optional[bytes] = None
        self.preview_lock = threading.Lock()
        self._recent: Dict[str, float] = {}
        self._interval = 1.0 / max(0.2, self.fps_limit)
        self.grabber: Optional[FreshestFrame] = None

    # -------------------------------------------------------------------- run
    def run(self) -> None:
        self.status = "connecting"
        self.grabber = FreshestFrame(self.url, name=f"grab-{self.sid}")
        # wait for the first frame (or give up and report offline)
        deadline = time.time() + float(os.environ.get("ALPR_CONNECT_TIMEOUT", "20"))
        while time.time() < deadline and not self.stop_flag.is_set():
            seq, frame = self.grabber.snapshot(wait=True, timeout=0.5)
            if frame is not None:
                break
        if self.stop_flag.is_set():
            self._shutdown()
            return

        self.status = "online"
        last_processed_seq = -1
        last_tick = 0.0

        while not self.stop_flag.is_set():
            seq, frame = self.grabber.snapshot(wait=True, timeout=1.0)
            if frame is None:
                self.status = "reconnecting"
                self.error = (self.grabber.status().get("error") if self.grabber else None) or "no frame"
                time.sleep(0.2)
                continue

            self.status = "online"
            self.error = None
            now = time.time()
            if now - last_tick < self._interval:
                time.sleep(min(0.05, self._interval / 4))
                continue
            # skip work if the grabber did not actually produce a new frame
            if seq == last_processed_seq:
                time.sleep(0.02)
                continue
            last_tick = now
            last_processed_seq = seq

            self.frames_read += 1
            self.last_frame_ts = now

            dets, ms = self.engine.process_frame(frame, max_plates=6)
            vis = annotate(frame, dets) if dets else frame
            self._publish_preview(vis)

            for d in dets:
                if not d.parsed.get("valid"):
                    continue
                if now - self._recent.get(d.plate, 0) < DEDUPE_S:
                    continue
                self._recent[d.plate] = now
                self.plates_read += 1
                self._store(d, ms, vis)

        self.status = "stopped"
        self._shutdown()

    def _shutdown(self) -> None:
        if self.grabber is not None:
            try:
                self.grabber.release()
            except Exception:
                pass

    # ------------------------------------------------------------- publishing
    def _publish_preview(self, vis) -> None:
        h, w = vis.shape[:2]
        if w > PREVIEW_W:
            vis = cv2.resize(vis, (PREVIEW_W, int(h * PREVIEW_W / w)))
        ok, buf = cv2.imencode(".jpg", vis, [int(cv2.IMWRITE_JPEG_QUALITY), 72])
        if ok:
            with self.preview_lock:
                self.preview = buf.tobytes()

    def _store(self, det, ms: float, vis) -> None:
        """Persist the plate crop + the full annotated frame, both with
        ASCII-only filenames (Persian names break cv2.imwrite on Windows)."""
        ts = db.now_iso()
        stamp = ts.replace(":", "-").replace("T", "_")

        crop_name = safe_filename(stamp, det.plate, f"cam{self.sid}", "plate")
        if not imwrite_safe(os.path.join(db.SNAPSHOT_DIR, crop_name), det.crop, quality=90):
            crop_name = None

        # full frame, downscaled for storage but keeping the whole scene
        frame_name = safe_filename(stamp, det.plate, f"cam{self.sid}", "frame")
        full = vis
        h, w = full.shape[:2]
        if w > FRAME_W:
            full = cv2.resize(full, (FRAME_W, int(h * FRAME_W / w)), interpolation=cv2.INTER_AREA)
        if not imwrite_safe(os.path.join(db.SNAPSHOT_DIR, frame_name), full, quality=85):
            frame_name = None

        match = db.match_watch(det.plate)
        payload = {
            "ts": ts,
            "camera_id": self.sid,
            "camera_name": self.cam.get("name"),
            "plate": det.plate,
            "plate_display": det.display,
            "part1": det.parsed.get("part1"),
            "letter": det.parsed.get("letter"),
            "part2": det.parsed.get("part2"),
            "region": det.parsed.get("region"),
            "province": det.parsed.get("province"),
            "usage": det.parsed.get("usage"),
            "det_conf": det.det_conf,
            "ocr_conf": det.ocr_conf,
            "direction": self.cam.get("direction", "both"),
            "snapshot": crop_name,
            "frame_snapshot": frame_name,
            "list_match": match,
            "latency_ms": ms,
            "bbox": str(list(det.bbox)),
        }
        try:
            payload["id"] = db.add_detection(payload)
        except Exception:
            payload["id"] = None
        bus.publish({"type": "detection", "data": payload})

    # ------------------------------------------------------------------ state
    def snapshot_state(self) -> Dict[str, Any]:
        g = self.grabber.status() if self.grabber else {}
        return {
            "id": self.sid,
            "status": self.status,
            "error": self.error,
            "frames_read": self.frames_read,
            "plates_read": self.plates_read,
            "last_frame_age_s": round(time.time() - self.last_frame_ts, 1) if self.last_frame_ts else None,
            "grabber_frames": g.get("frames", 0),
            "live": g.get("live", True),
        }

    def stop(self) -> None:
        self.stop_flag.set()


class CameraManager:
    def __init__(self, engine: ALPREngine):
        self.engine = engine
        self.workers: Dict[int, CameraWorker] = {}
        self._lock = threading.Lock()

    def start(self, cam: Dict[str, Any]) -> None:
        self.stop(int(cam["id"]))
        with self._lock:
            w = CameraWorker(cam, self.engine)
            self.workers[int(cam["id"])] = w
            w.start()

    def stop(self, cid: int) -> None:
        with self._lock:
            w = self.workers.pop(cid, None)
        if w:
            w.stop()
            w.join(timeout=6)

    def stop_all(self) -> None:
        for cid in list(self.workers):
            self.stop(cid)

    def start_all_enabled(self) -> None:
        for cam in db.list_cameras():
            if cam["enabled"] and cam["always_on"]:
                self.start(cam)

    def by_camera(self, cid: int) -> Optional[CameraWorker]:
        return self.workers.get(cid)
