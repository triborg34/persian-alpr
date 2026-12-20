"""Camera workers: pull the freshest RTSP frame and run the ALPR engine."""
from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from typing import Any, Dict, Optional, Set

import cv2

from backend import db
from backend.grabber import FreshestFrame
from backend.settings import store
from engine import ALPREngine, annotate, imwrite_safe, safe_filename
from engine import region as region_mod

PREVIEW_W = 720
FRAME_W = 1280  # stored full-frame snapshot width
DEDUPE_S = float(os.environ.get("ALPR_DEDUPE_S", "45"))


class EventBus:
    """Fan-out of detection events from worker threads to websocket clients."""

    def __init__(self) -> None:
        self._subs: Set[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = set()
        self._lock = threading.Lock()
        self._closed = False

    def subscribe(self, loop: asyncio.AbstractEventLoop, q: asyncio.Queue) -> None:
        with self._lock:
            self._subs.add((loop, q))

    def unsubscribe(self, loop: asyncio.AbstractEventLoop, q: asyncio.Queue) -> None:
        with self._lock:
            self._subs.discard((loop, q))

    def publish(self, payload: Dict[str, Any]) -> None:
        with self._lock:
            if self._closed:
                return
            subs = list(self._subs)
        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(q.put_nowait, payload)
            except Exception:
                self.unsubscribe(loop, q)

    def close(self) -> None:
        """Stop fan-out and nudge every subscriber so its loop can finish."""
        with self._lock:
            self._closed = True
            subs = list(self._subs)
            self._subs.clear()
        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(q.put_nowait, {"type": "shutdown"})
            except Exception:
                pass


bus = EventBus()


class CameraWorker(threading.Thread):
    def __init__(self, cam: Dict[str, Any], engine: ALPREngine):
        super().__init__(daemon=True, name=f"cam-{cam['id']}")
        self.cam = cam
        self.engine = engine
        self.sid = int(cam["id"])
        self.url = str(cam["url"])
        self.fps_limit = float(cam.get("fps_limit") or 4.0)
        # 0 (or empty) means "follow the global settings page"
        self.conf_override = float(cam.get("conf") or 0.0)
        self.stop_flag = threading.Event()
        self.status = "idle"
        self.error: Optional[str] = None
        self.last_frame_ts = 0.0
        self.frames_read = 0
        self.plates_read = 0
        self.preview: Optional[bytes] = None
        self.preview_lock = threading.Lock()
        self.preview_seq = 0   # bumped per new frame; the MJPEG stream sends only new ones
        self._recent: Dict[str, float] = {}
        self._interval = 1.0 / max(0.2, self.fps_limit)
        # one tracker per camera: votes are per vehicle pass, never shared
        from engine.tracker import PlateTracker

        self.tracker = PlateTracker()
        self.region = region_mod.from_json(cam.get("region"))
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

            s = store.get()
            det_conf = self.conf_override if self.conf_override > 0 else float(s["det_conf"])
            if not s.get("use_tracker", 1) and self.tracker.tracks:
                self.tracker.reset()
            dets, ms = self.engine.process_frame(
                frame,
                max_plates=int(s["max_plates"]),
                det_conf=det_conf,
                ocr_conf=float(s["ocr_conf"]),
                min_plate_px=int(s["min_plate_px"]),
                use_fallback=bool(s["use_fallback"]),
                freezone=s.get("service_zone") or "national",
                auto_zone=bool(s.get("zone_auto", 1)),
                ocr_model=s.get("ocr_model"),
                det_model=s.get("det_model"),
                vehicle_gate=bool(s.get("vehicle_gate", 0)),
                veh_conf=float(s.get("veh_conf", 0.35)),
                gate_fallback=bool(s.get("gate_fallback", 1)),
                refine=bool(s.get("refine", 1)),
                refine_below_px=int(s.get("refine_below_px", 260)),
                tracker=self.tracker if s.get("use_tracker", 1) else None,
                region=self.region,
            )
            vis = annotate(frame, dets) if dets else frame
            if self.region:
                # show the operator which part of the frame is being watched
                vis = region_mod.dim_outside(vis, self.region, 0.55)
            self._publish_preview(vis)

            dedupe = float(s["dedupe_s"])
            vote_min = int(s.get("vote_min", 1) or 1)
            for d in dets:
                if not d.parsed.get("valid"):
                    continue
                # with vote_min > 1 a plate must agree on several frames before
                # it is written to the database (fewer wrong rows at speed)
                if vote_min > 1 and getattr(d, "votes", 0) < vote_min:
                    continue
                if now - self._recent.get(d.plate, 0) < dedupe:
                    continue
                self._recent[d.plate] = now
                self.plates_read += 1
                self._store(d, ms, vis, s)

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
                self.preview_seq += 1

    def _store(self, det, ms: float, vis, settings: dict | None = None) -> None:
        """Persist the plate crop + the full annotated frame, both with
        ASCII-only filenames (Persian names break cv2.imwrite on Windows)."""
        ts = db.now_iso()
        stamp = ts.replace(":", "-").replace("T", "_")

        crop_name = safe_filename(stamp, det.plate, f"cam{self.sid}", "plate")
        if not imwrite_safe(os.path.join(db.SNAPSHOT_DIR, crop_name), det.crop, quality=90):
            crop_name = None

        # full frame, downscaled for storage but keeping the whole scene
        frame_name = None
        s = settings or {}
        if s.get("save_frames", 1):
            frame_name = safe_filename(stamp, det.plate, f"cam{self.sid}", "frame")
            full = vis
            target_w = int(s.get("frame_width", FRAME_W) or FRAME_W)
            h, w = full.shape[:2]
            if w > target_w:
                full = cv2.resize(full, (target_w, int(h * target_w / w)), interpolation=cv2.INTER_AREA)
            if not imwrite_safe(os.path.join(db.SNAPSHOT_DIR, frame_name), full, quality=85):
                frame_name = None

        person = db.watch_for(det.plate)
        match = (person or {}).get("list_type")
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
            # who the vehicle belongs to, when the plate is on a list
            "person": {
                "name": (person or {}).get("name") or "",
                "first_name": (person or {}).get("first_name") or "",
                "family": (person or {}).get("family") or "",
                "vehicle": (person or {}).get("vehicle") or "",
            } if person else None,
            "plate_type": det.parsed.get("plate_type", "national"),
            "area": det.parsed.get("area"),
            "plate_color": det.parsed.get("plate_bg"),
            "vehicle": getattr(det, "vehicle", "") or None,
            "votes": int(getattr(det, "votes", 0) or 0),
            "track_id": int(getattr(det, "track_id", 0) or 0),
            "latency_ms": ms,
            "bbox": str(list(det.bbox)),
        }
        try:
            payload["id"] = db.add_detection(payload)
        except Exception:
            payload["id"] = None
        bus.publish({"type": "detection", "data": payload})

        # Listed plates: the gate for a whitelist hit, the bell for white and
        # black, the alarm for black. Never raises — the plate is already stored.
        if match in ("whitelist", "blacklist"):
            try:
                from backend import notify

                notify.on_detection(payload)
            except Exception as exc:  # noqa: BLE001 - a broken alert must not stop the camera
                logging.warning("alert for %s failed: %s", det.plate, exc)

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
