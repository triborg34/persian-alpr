"""YOLOv8 ONNX plate detector (single class: plate).

Model I/O
---------
input : images  (1, 3, 640, 640) float32 RGB /255, letterboxed
output: output0 (1, 5, N)  ->  cx, cy, w, h, conf   (already decoded, no objectness)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List

import cv2
import numpy as np

from .ort_providers import make_session


@dataclass
class PlateBox:
    x1: int
    y1: int
    x2: int
    y2: int
    conf: float

    @property
    def w(self) -> int:
        return self.x2 - self.x1

    @property
    def h(self) -> int:
        return self.y2 - self.y1

    def crop(self, frame: np.ndarray, pad: float = 0.06) -> np.ndarray:
        px, py = int(self.w * pad), int(self.h * pad)
        y1 = max(0, self.y1 - py)
        y2 = min(frame.shape[0], self.y2 + py)
        x1 = max(0, self.x1 - px)
        x2 = min(frame.shape[1], self.x2 + px)
        return frame[y1:y2, x1:x2].copy()


def letterbox(img: np.ndarray, size: int = 640) -> tuple[np.ndarray, float, tuple[int, int]]:
    h, w = img.shape[:2]
    scale = min(size / w, size / h)
    nw, nh = int(round(w * scale)), int(round(h * scale))
    resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
    canvas = np.full((size, size, 3), 114, dtype=np.uint8)
    dx, dy = (size - nw) // 2, (size - nh) // 2
    canvas[dy : dy + nh, dx : dx + nw] = resized
    return canvas, scale, (dx, dy)


def nms(boxes: np.ndarray, scores: np.ndarray, iou_thr: float = 0.45) -> List[int]:
    if len(boxes) == 0:
        return []
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    areas = np.maximum(0, x2 - x1) * np.maximum(0, y2 - y1)
    order = scores.argsort()[::-1]
    keep: List[int] = []
    while order.size > 0:
        i = order[0]
        keep.append(int(i))
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        inter = np.maximum(0, xx2 - xx1) * np.maximum(0, yy2 - yy1)
        iou = inter / (areas[i] + areas[order[1:]] - inter + 1e-9)
        order = order[1:][iou <= iou_thr]
    return keep


class PlateDetector:
    """Primary detector, plus an optional low-confidence fallback detector."""

    def __init__(
        self,
        model_path: str,
        fallback_path: str | None = None,
        size: int = 640,
        threads: int = 0,
        provider: str | None = None,
    ):
        self.size = size
        self.primary_path = model_path
        self.fallback_path = fallback_path
        self.sess = make_session(model_path, threads, provider)
        self.in_name = self.sess.get_inputs()[0].name
        self.fallback = None
        if fallback_path:
            try:
                self.fallback = make_session(fallback_path, threads, provider)
                self.fb_name = self.fallback.get_inputs()[0].name
            except Exception:
                self.fallback = None

    @property
    def providers(self) -> list:
        return list(self.sess.get_providers())

    def _run(self, sess, in_name: str, frame: np.ndarray, conf: float) -> List[PlateBox]:
        padded, scale, (dx, dy) = letterbox(frame, self.size)
        rgb = cv2.cvtColor(padded, cv2.COLOR_BGR2RGB)
        x = (rgb.astype(np.float32) / 255.0).transpose(2, 0, 1)[None]
        out = sess.run(None, {in_name: x})[0]
        pred = out[0] if out.ndim == 3 else out
        if pred.shape[0] != 5 and pred.shape[1] == 5:
            pred = pred.T
        if pred.shape[0] != 5:
            return []
        cx, cy, w, h, sc = pred
        m = sc >= conf
        if not m.any():
            return []
        cx, cy, w, h, sc = cx[m], cy[m], w[m], h[m], sc[m]
        boxes = np.stack(
            [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], axis=1
        ).astype(np.float32)
        keep = nms(boxes, sc.astype(np.float32))
        H, W = frame.shape[:2]
        res: List[PlateBox] = []
        for i in keep:
            b = boxes[i]
            x1 = int(np.clip((b[0] - dx) / scale, 0, W - 1))
            y1 = int(np.clip((b[1] - dy) / scale, 0, H - 1))
            x2 = int(np.clip((b[2] - dx) / scale, 1, W))
            y2 = int(np.clip((b[3] - dy) / scale, 1, H))
            if x2 - x1 < 8 or y2 - y1 < 4:
                continue
            res.append(PlateBox(x1, y1, x2, y2, float(sc[i])))
        return res

    def detect(
        self,
        frame: np.ndarray,
        conf: float = 0.25,
        use_fallback: bool = True,
        min_px: int = 0,
    ) -> List[PlateBox]:
        boxes = self._run(self.sess, self.in_name, frame, conf)
        if not boxes and use_fallback and self.fallback is not None:
            boxes = self._run(self.fallback, self.fb_name, frame, min(conf, 0.20))
        if min_px > 0:
            boxes = [b for b in boxes if b.w >= min_px]
        # Biggest plate first (closest vehicle reads most reliably).
        boxes.sort(key=lambda b: b.w * b.h, reverse=True)
        return boxes
