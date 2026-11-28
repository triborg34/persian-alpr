"""Camera workers: consume RTSP/HTTP/webcam/file streams and run the ALPR engine."""
from __future__ import annotations

import asyncio
import os
import threading
import time
from typing import Any, Dict, Optional, Set

import cv2

from backend import db
from engine import ALPREngine, annotate

os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|stimeout;8000000")

PREVIEW_W = 720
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

    # ------------------------------------------------------------------ source
    def _open(self) -> Optional[cv2.VideoCapture]:
        src: Any = self.url
        if self.url.strip().isdigit():
            src = int(self.url.strip())
        cap = cv2.VideoCapture(src, cv2.CAP_FFMPEG) if not isinstance(src, int) else cv2.VideoCapture(src)
        if not cap.isOpened():
            cap.release()
            return None
        try:
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        except Exception:
            pass
        return cap

    def _is_live(self) -> bool:
        u = self.url.lower()
        return u.startswith("rtsp") or u.startswith("http") or self.url.strip().isdigit()

    # -------------------------------------------------------------------- run
    def run(self) -> None:
        backoff = 2.0
        while not self.stop_flag.is_set():
            self.status = "connecting"
            cap = self._open()
            if cap is None:
                self.status = "offline"
                self.error = "cannot open stream"
                self.stop_flag.wait(backoff)
                backoff = min(backoff * 1.7, 20.0)
                continue
            self.status = "online"
            self.error = None
            backoff = 2.0
            try:
                self._loop_stream(cap)
            except Exception as exc:  # keep the camera alive no matter what
                self.error = str(exc)[:300]
                self.status = "error"
            finally:
                cap.release()
            if self.stop_flag.is_set():
                break
            if not self._is_live():
                # file finished -> restart for demo loop
                self.stop_flag.wait(1.0)

    def _loop_stream(self, cap: cv2.VideoCapture) -> None:
        last_proc = 0.0
        while not self.stop_flag.is_set():
            ok, frame = cap.read()
            if not ok or frame is None:
                if not self._is_live():
                    break
                self.status = "reconnecting"
                cap.release()
                time.sleep(1.0)
                new_cap = self._open()
                if new_cap is None:
                    self.status = "offline"
                    return
                cap = new_cap
                self.status = "online"
                continue

            self.frames_read += 1
            self.last_frame_ts = time.time()

            now = time.time()
            if now - last_proc < self._interval:
                continue
            last_proc = now

            dets, ms = self.engine.process_frame(frame, max_plates=6)
            vis = annotate(frame, dets) if dets else frame
            self._publish_preview(vis)

            for d in dets:
                if not d.parsed.get("valid"):
                    continue
                prev = self._recent.get(d.plate, 0)
                if now - prev < DEDUPE_S:
                    continue
                self._recent[d.plate] = now
                self.plates_read += 1
                self._store(d, ms)

    # ------------------------------------------------------------- publishing
    def _publish_preview(self, vis) -> None:
        h, w = vis.shape[:2]
        if w > PREVIEW_W:
            vis = cv2.resize(vis, (PREVIEW_W, int(h * PREVIEW_W / w)))
        ok, buf = cv2.imencode(".jpg", vis, [int(cv2.IMWRITE_JPEG_QUALITY), 72])
        if ok:
            with self.preview_lock:
                self.preview = buf.tobytes()

    def _store(self, det, ms: float) -> None:
        ts = db.now_iso()
        name = f"{ts.replace(':', '-').replace('T', '_')}_{det.plate}_{self.sid}.jpg"
        path = os.path.join(db.SNAPSHOT_DIR, name)
        try:
            cv2.imwrite(path, det.crop)
        except Exception:
            name = ""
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
            "snapshot": name or None,
            "list_match": match,
            "latency_ms": ms,
        }
        try:
            payload["id"] = db.add_detection(payload)
        except Exception:
            payload["id"] = None
        bus.publish({"type": "detection", "data": payload})

    # ------------------------------------------------------------------ state
    def snapshot_state(self) -> Dict[str, Any]:
        return {
            "id": self.sid,
            "status": self.status,
            "error": self.error,
            "frames_read": self.frames_read,
            "plates_read": self.plates_read,
            "last_frame_age_s": round(time.time() - self.last_frame_ts, 1) if self.last_frame_ts else None,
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
            w.join(timeout=3)

    def stop_all(self) -> None:
        for cid in list(self.workers):
            self.stop(cid)

    def start_all_enabled(self) -> None:
        for cam in db.list_cameras():
            if cam["enabled"] and cam["always_on"]:
                self.start(cam)

    def by_camera(self, cid: int) -> Optional[CameraWorker]:
        return self.workers.get(cid)
