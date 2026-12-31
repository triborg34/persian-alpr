"""Vehicle gate — a YOLOv8 COCO detector used as a search prior for plates.

Purpose: on high-resolution cameras the plate detector sees the frame resampled
to its own input size, so a plate that is 400 px wide on the sensor reaches the
network as ~130 px. Detecting the vehicle first gives a native-resolution crop,
so the plate detector works on the pixels the camera actually captured. It also
removes plate-shaped false positives on things that are not vehicles (signs,
banners, rectangles).

Only three COCO classes are kept: car (2), bus (5), truck (7).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Sequence, Tuple

import cv2
import numpy as np

from .detector import nms
from .ort_providers import make_session

COCO_VEHICLES = {2: "car", 5: "bus", 7: "truck"}


@dataclass
class VehicleBox:
    x1: int
    y1: int
    x2: int
    y2: int
    conf: float
    label: str = "vehicle"

    @property
    def w(self) -> int:
        return self.x2 - self.x1

    @property
    def h(self) -> int:
        return self.y2 - self.y1


def _letterbox(img: np.ndarray, size: int) -> tuple[np.ndarray, float, int, int]:
    h, w = img.shape[:2]
    scale = min(size / max(1, w), size / max(1, h))
    nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
    resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
    canvas = np.full((size, size, 3), 114, dtype=np.uint8)
    dx, dy = (size - nw) // 2, (size - nh) // 2
    canvas[dy : dy + nh, dx : dx + nw] = resized
    return canvas, scale, dx, dy


class VehicleGate:
    """Detects cars/buses/trucks so the plate search can happen inside them."""

    def __init__(
        self,
        model_path: str,
        threads: int = 0,
        size: int = 640,
        classes: Sequence[int] = tuple(COCO_VEHICLES),
        provider: str | None = None,
    ):
        self.model_path = model_path
        self.size = size
        self.classes = tuple(classes)
        self.sess = make_session(model_path, threads, provider)
        self.in_name = self.sess.get_inputs()[0].name

    @property
    def providers(self) -> list:
        return list(self.sess.get_providers())

    def detect(self, frame: np.ndarray, conf: float = 0.35, max_vehicles: int = 6) -> List[VehicleBox]:
        if frame is None or frame.size == 0:
            return []
        padded, scale, dx, dy = _letterbox(frame, self.size)
        rgb = cv2.cvtColor(padded, cv2.COLOR_BGR2RGB)
        x = (rgb.astype(np.float32) / 255.0).transpose(2, 0, 1)[None]
        out = self.sess.run(None, {self.in_name: x})[0]
        pred = out[0] if out.ndim == 3 else out
        if pred.shape[0] < 5:
            return []
        if pred.shape[0] > pred.shape[1]:  # (N, 4+C) layout
            pred = pred.T
        boxes_xywh = pred[:4]
        scores_all = pred[4:]
        if scores_all.shape[0] < max(self.classes) + 1:
            return []

        H, W = frame.shape[:2]
        found: List[VehicleBox] = []
        for cls in self.classes:
            scores = scores_all[cls]
            keep = scores >= conf
            if not keep.any():
                continue
            cx, cy, bw, bh = (boxes_xywh[i][keep] for i in range(4))
            sc = scores[keep]
            xyxy = np.stack([cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2], axis=1).astype(np.float32)
            for i in nms(xyxy, sc.astype(np.float32), 0.45):
                b = xyxy[i]
                x1 = int(np.clip((b[0] - dx) / scale, 0, W - 1))
                y1 = int(np.clip((b[1] - dy) / scale, 0, H - 1))
                x2 = int(np.clip((b[2] - dx) / scale, 1, W))
                y2 = int(np.clip((b[3] - dy) / scale, 1, H))
                if x2 - x1 < 16 or y2 - y1 < 16:
                    continue
                found.append(VehicleBox(x1, y1, x2, y2, float(sc[i]), COCO_VEHICLES.get(cls, "vehicle")))

        found.sort(key=lambda v: v.w * v.h, reverse=True)
        return found[:max_vehicles]


def crop_pad(frame: np.ndarray, box: VehicleBox, pad: float = 0.04) -> Tuple[int, int, int, int]:
    """Vehicle box grown slightly, clipped to the frame (plates sit at its edge)."""
    px, py = int(box.w * pad), int(box.h * pad)
    x1 = max(0, box.x1 - px)
    y1 = max(0, box.y1 - py)
    x2 = min(frame.shape[1], box.x2 + px)
    y2 = min(frame.shape[0], box.y2 + py)
    return x1, y1, x2, y2


__all__ = ["VehicleGate", "VehicleBox", "COCO_VEHICLES", "crop_pad"]
