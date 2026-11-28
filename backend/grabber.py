"""Freshest-frame camera reader.

Adapted from `engine/camera.py` in triborg34/Persian-Anpr-Engine (FreshestFrame):
a background thread drains the RTSP socket continuously and only ever exposes the
**newest** frame, so the detector never processes a stale buffer. Without this,
OpenCV's internal buffer makes a busy RTSP stream lag seconds behind real time.

Kept here (backend-side) so the ALPR worker stays thin, and extended with:
  * interruptible backoff (a stop() during a 30 s backoff still returns promptly)
  * a `snapshot()` that also reports the frame sequence number
  * support for webcam indexes and local video files
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Optional, Tuple

import cv2
import numpy as np

logger = logging.getLogger("alpr.grabber")

os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|stimeout;8000000")


class FreshestFrame(threading.Thread):
    RECONNECT_INITIAL_DELAY = 2.0
    RECONNECT_MAX_DELAY = 30.0
    RELEASE_TIMEOUT = 5.0

    def __init__(self, url: str, name: str = "FreshestFrame", loop_files: bool = True):
        self.url = url
        self.loop_files = loop_files
        self.cap: Optional[cv2.VideoCapture] = None
        self.cond = threading.Condition()
        self.running = False
        self.frame: Optional[np.ndarray] = None
        self.latestnum = 0
        self.opened = False
        self.last_error: Optional[str] = None
        self.total_frames = 0
        self._native_fps = 0.0
        self._last_read = 0.0
        super().__init__(name=name, daemon=True)
        self.start()

    # ------------------------------------------------------------------ source
    @property
    def is_live(self) -> bool:
        u = self.url.lower()
        return u.startswith(("rtsp://", "rtmp://", "http://", "https://", "udp://")) or self.url.strip().isdigit()

    def _create_capture(self) -> bool:
        try:
            src = int(self.url) if self.url.strip().isdigit() else self.url
            self.cap = cv2.VideoCapture(src, cv2.CAP_FFMPEG) if not isinstance(src, int) else cv2.VideoCapture(src)
            try:
                self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:
                pass
            if not self.cap.isOpened():
                self.opened = False
                self.last_error = "capture failed to open"
                logger.warning("%s: VideoCapture failed to open", self.url)
                return False
            self.opened = True
            self.last_error = None
            # pace file sources at their native frame rate; live streams are
            # drained as fast as they arrive so we always hold the newest frame
            self._native_fps = 0.0
            if not self.is_live:
                try:
                    fps = float(self.cap.get(cv2.CAP_PROP_FPS) or 0)
                    self._native_fps = fps if 1.0 < fps < 120.0 else 25.0
                except Exception:
                    self._native_fps = 25.0
            return True
        except Exception as exc:  # pragma: no cover - depends on ffmpeg build
            self.opened = False
            self.last_error = str(exc)[:200]
            logger.warning("%s: _create_capture failed: %s", self.url, exc)
            return False

    # -------------------------------------------------------------------- run
    def start(self):  # noqa: D401 - matches upstream API
        self.running = True
        super().start()

    def run(self) -> None:
        failures = 0
        if not self._create_capture():
            self.opened = False
        while self.running:
            if self.cap is None or not self.opened:
                self._backoff(failures + 1)
                failures += 1
                if not self.running:
                    break
                self._create_capture()
                continue

            try:
                ok, img = self.cap.read()
            except Exception as exc:
                logger.warning("%s: cap.read() raised: %s", self.url, exc)
                ok, img = False, None

            if not ok or img is None:
                failures += 1
                if not self.is_live:
                    # end of a file: rewind instead of tearing the capture down
                    if self.loop_files:
                        try:
                            self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                            time.sleep(0.05)
                            continue
                        except Exception:
                            pass
                    self.opened = False
                    self._backoff(min(failures, 3))
                    continue
                logger.warning("%s: lost frame (consecutive=%s), reconnecting…", self.url, failures)
                self.opened = False
                try:
                    self.cap.release()
                except Exception:
                    pass
                self._backoff(failures)
                if not self.running:
                    break
                self._create_capture()
                continue

            failures = 0
            self.total_frames += 1
            if self._native_fps:
                # pace playback so a test video behaves like a real camera
                delay = 1.0 / self._native_fps
                elapsed = time.time() - getattr(self, "_last_read", 0.0)
                if elapsed < delay:
                    time.sleep(delay - elapsed)
                self._last_read = time.time()
            with self.cond:
                self.frame = img
                self.latestnum += 1
                self.cond.notify_all()

    def _backoff(self, failures: int) -> None:
        delay = min(self.RECONNECT_INITIAL_DELAY * (2 ** max(0, failures - 1)), self.RECONNECT_MAX_DELAY)
        slept = 0.0
        while slept < delay and self.running:
            time.sleep(min(0.25, delay - slept))
            slept += 0.25

    # ------------------------------------------------------------------- reads
    def snapshot(self, wait: bool = True, timeout: Optional[float] = 1.0) -> Tuple[int, Optional[np.ndarray]]:
        """Newest frame + its sequence number (never blocks forever)."""
        with self.cond:
            if wait and self.frame is None:
                self.cond.wait_for(lambda: self.frame is not None, timeout=timeout)
            return self.latestnum, self.frame

    def read(self, wait=True, seqnumber=None, timeout=None):
        """Upstream-compatible read(): waits for a frame newer than `seqnumber`."""
        with self.cond:
            if wait:
                target = self.latestnum + 1 if seqnumber is None else max(1, seqnumber)
                got = self.cond.wait_for(lambda: self.latestnum >= target, timeout=timeout)
                if not got:
                    return self.latestnum, self.frame
            return self.latestnum, self.frame

    def release(self, timeout: Optional[float] = None) -> None:
        self.running = False
        with self.cond:
            self.cond.notify_all()
        self.join(timeout=timeout if timeout is not None else self.RELEASE_TIMEOUT)
        try:
            if self.cap is not None:
                self.cap.release()
        except Exception:
            pass

    def status(self) -> dict:
        return {
            "opened": self.opened,
            "live": self.is_live,
            "frames": self.total_frames,
            "error": self.last_error,
            "reconnect_delay": self.RECONNECT_INITIAL_DELAY,
        }
