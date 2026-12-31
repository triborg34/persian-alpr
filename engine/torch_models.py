"""PyTorch (.pt) YOLO models - same interface as the ONNX detector / char reader.

The ONNX path runs on ONNX Runtime (CPU, CUDA or the OpenVINO EP). This module
runs **Ultralytics YOLO checkpoints** (`plate_det_model.pt`, `chars_best_v26.pt`)
on torch, so the dashboard can offer both formats and a device per family::

    .pt   + cuda      -> torch on the GPU        (TorchPlateDetector / TorchCharsReader)
    .pt   + cpu       -> torch on the CPU
    .onnx + auto      -> onnxruntime, CUDA when available, else CPU
    .onnx + openvino  -> onnxruntime OpenVINO EP

`ultralytics` is imported lazily: when it is not installed the ONNX path is
untouched and the catalog simply marks the .pt models as unavailable.

Files go into `models/` next to the ONNX weights:

    plate_det_model.pt    the plate detector (YOLO11n, 1 class)
    chars_best_v26.pt     the character detector (same labels as chars_v26.labels.json)
"""
from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass
from typing import List

import numpy as np

from .chars_reader import SCORE_FLOOR, SIZES
from .detector import PlateBox
from .reader import PlateRead, canonical, parse_plate

_LOCK = threading.Lock()


# ------------------------------------------------------------------ probing
def torch_available() -> bool:
    import importlib.util

    return importlib.util.find_spec("torch") is not None


def ultralytics_available() -> bool:
    """ultralytics + torch importable (the .pt path needs both)."""
    import importlib.util

    return (
        importlib.util.find_spec("ultralytics") is not None
        and importlib.util.find_spec("torch") is not None
    )


def openvino_available() -> bool:
    """The openvino runtime package (ultralytics needs it for *_openvino_model folders)."""
    import importlib.util

    return importlib.util.find_spec("openvino") is not None


def is_openvino_dir(path: str) -> bool:
    """An Ultralytics OpenVINO export: a folder with a .xml graph inside."""
    if os.path.isdir(path):
        try:
            return any(name.endswith(".xml") for name in os.listdir(path))
        except OSError:
            return False
    return path.replace("\\", "/").rstrip("/").endswith("_openvino_model")


def ov_device() -> str:
    """Ultralytics device string for an OpenVINO IR folder: cpu / gpu / npu.

    Honours ALPR_OV_DEVICE (CPU | GPU | GPU.0 | NPU), the same variable the
    OpenVINO ONNX EP uses. Ultralytics >= 8.3 wants the plain device name - the
    old ``intel:cpu`` form logs a deprecation warning.
    """
    want = os.environ.get("ALPR_OV_DEVICE", "CPU").strip().upper()
    base = want.split(".")[0].split(":")[0]
    if base not in ("CPU", "GPU", "NPU"):
        base = "CPU"
    return base.lower()


def resolve_device(device: str = "auto") -> str:
    """'auto' -> 'cuda:0' when torch sees a CUDA device, else 'cpu'."""
    want = (device or "auto").strip().lower()
    if want in ("cpu", "cpu:0"):
        return "cpu"
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda:0"
        if want == "cuda":
            print("[alpr] torch: cuda requested but torch.cuda.is_available() is False - using cpu")
    except Exception as exc:  # noqa: BLE001 - torch missing/broken must not crash the engine
        print(f"[alpr] torch unavailable ({str(exc)[:120]}) - using cpu")
    return "cpu"


def _yolo(model_path: str):
    from ultralytics import YOLO

    return YOLO(model_path)


# ---------------------------------------------------------------- detector
class TorchPlateDetector:
    """YOLO .pt plate detector; same API as ``detector.PlateDetector``."""

    kind = "torch"

    def __init__(self, model_path: str, device: str = "auto", size: int = 640, threads: int = 0):
        if not ultralytics_available():
            raise RuntimeError("ultralytics/torch نصب نیست — pip install -r requirements-torch.txt")
        self.model_path = model_path
        self.size = size
        # a *_openvino_model folder is run by ultralytics through the OpenVINO runtime
        self.openvino = is_openvino_dir(model_path)
        self.device = ov_device() if self.openvino else resolve_device(device)
        self._lock = threading.Lock()
        self.model = _yolo(model_path)
        print(f"[alpr] detector {os.path.basename(model_path.rstrip('/'))} on {self.device}"
              f" ({'openvino IR' if self.openvino else 'torch'})")

    @property
    def providers(self) -> list:
        if self.openvino:
            return ["openvino:" + self.device.split(":")[-1]]
        return [f"torch:{self.device}"]

    def detect(
        self,
        frame: np.ndarray,
        conf: float = 0.25,
        use_fallback: bool = True,
        min_px: int = 0,
    ) -> List[PlateBox]:
        if frame is None or frame.size == 0:
            return []
        with self._lock:
            result = self.model.predict(
                source=frame, imgsz=self.size, conf=conf, device=self.device, verbose=False
            )[0]
        boxes = getattr(result, "boxes", None)
        if boxes is None or len(boxes) == 0:
            return []
        xyxy = boxes.xyxy.cpu().numpy()
        scores = boxes.conf.cpu().numpy()
        height, width = frame.shape[:2]
        out: List[PlateBox] = []
        for (x1, y1, x2, y2), score in zip(xyxy, scores):
            ix1 = int(np.clip(x1, 0, width - 1))
            iy1 = int(np.clip(y1, 0, height - 1))
            ix2 = int(np.clip(x2, 1, width))
            iy2 = int(np.clip(y2, 1, height))
            if ix2 - ix1 < 8 or iy2 - iy1 < 4:
                continue
            out.append(PlateBox(ix1, iy1, ix2, iy2, float(score)))
        if min_px > 0:
            out = [b for b in out if b.w >= min_px]
        out.sort(key=lambda b: b.w * b.h, reverse=True)
        return out


# ------------------------------------------------------------- chars reader
@dataclass
class _Char:
    x1: float
    score: float
    cls: int


class TorchCharsReader:
    """Character detector on torch (.pt) - same interface as ``CharsPlateReader``."""

    kind = "chars"

    def __init__(
        self,
        model_path: str,
        labels_path: str,
        device: str = "auto",
        size: int = 0,
        threads: int = 0,
    ):
        if not ultralytics_available():
            raise RuntimeError("ultralytics/torch نصب نیست — pip install -r requirements-torch.txt")
        self.model_path = model_path
        self.size = int(size) if size else SIZES[0]
        self.openvino = is_openvino_dir(model_path)
        self.device = ov_device() if self.openvino else resolve_device(device)
        self._lock = threading.Lock()
        self.model = _yolo(model_path)
        with open(labels_path, encoding="utf-8") as f:
            self.labels: List[str] = json.load(f)
        print(f"[alpr] chars reader {os.path.basename(model_path.rstrip('/'))} on {self.device}"
              f" ({'openvino IR' if self.openvino else 'torch'})")

    @property
    def providers(self) -> list:
        if self.openvino:
            return ["openvino:" + self.device.split(":")[-1]]
        return [f"torch:{self.device}"]

    # ------------------------------------------------------------- internals
    def _label(self, cls: int) -> str:
        return self.labels[cls] if 0 <= cls < len(self.labels) else ""

    def _chars(self, crop_bgr: np.ndarray, size: int, thr: float = SCORE_FLOOR) -> List[_Char]:
        with self._lock:
            result = self.model.predict(
                source=crop_bgr, imgsz=size, conf=thr, device=self.device, verbose=False
            )[0]
        boxes = getattr(result, "boxes", None)
        chars: List[_Char] = []
        if boxes is not None and len(boxes):
            xyxy = boxes.xyxy.cpu().numpy()
            scores = boxes.conf.cpu().numpy()
            classes = boxes.cls.cpu().numpy().astype(int)
            for (x1, _y1, x2, _y2), score, cls in zip(xyxy, scores, classes):
                if score < thr or x2 <= x1:
                    continue
                chars.append(_Char(x1=float(x1), score=float(score), cls=int(cls)))
        chars.sort(key=lambda c: c.x1)          # left to right, as printed
        return chars

    def _decode(self, chars: List[_Char]) -> PlateRead:
        raw = "".join(self._label(c.cls) for c in chars)
        conf = float(np.mean([c.score for c in chars])) if chars else 0.0
        return PlateRead(text=canonical(raw), raw=raw, confidence=conf)

    # ------------------------------------------------------------------ api
    def read(self, crop_bgr: np.ndarray, variant: int = 0) -> PlateRead:
        if crop_bgr is None or crop_bgr.size == 0:
            return PlateRead(text="", raw="", confidence=0.0)
        return self._decode(self._chars(crop_bgr, self.size))

    def read_best(self, crop_bgr: np.ndarray, min_conf: float = 0.45) -> PlateRead:
        if crop_bgr is None or crop_bgr.size == 0:
            return PlateRead(text="", raw="", confidence=0.0)
        best: PlateRead | None = None
        for size in [self.size] + [s for s in SIZES if s != self.size]:
            read = self._decode(self._chars(crop_bgr, size))
            if read.text and parse_plate(read.text)["valid"]:
                if read.confidence >= min_conf or best is None:
                    return read
                best = best or read
            if best is None or len(read.text) > len(best.text) or (
                len(read.text) == len(best.text) and read.confidence > best.confidence
            ):
                best = read
        return best or PlateRead(text="", raw="", confidence=0.0)


__all__ = [
    "TorchPlateDetector",
    "TorchCharsReader",
    "resolve_device",
    "ov_device",
    "is_openvino_dir",
    "torch_available",
    "ultralytics_available",
    "openvino_available",
]
