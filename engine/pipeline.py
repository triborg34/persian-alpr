"""End-to-end ALPR pipeline: detect plates -> enhance -> read -> decode."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import List

import cv2
import numpy as np

from .detector import PlateDetector
from . import model_registry
from .ort_providers import active_providers
from .plate_format import decode_full
from .reader import parse_plate, pretty, to_persian_digits


@dataclass
class PlateDetection:
    plate: str            # compact normalised text, e.g. "81و63813"
    display: str          # human readable "81 و 638 - ایران 13"
    parsed: dict          # part1/letter/part2/region/province/usage
    det_conf: float
    ocr_conf: float
    bbox: tuple[int, int, int, int]
    crop: np.ndarray = field(repr=False)
    text: str = ""        # convenience = plate

    @property
    def score(self) -> float:
        return round(0.5 * self.det_conf + 0.5 * self.ocr_conf, 4)


class ALPREngine:
    """Reusable engine (one per process); thread-safe for concurrent reads."""

    def __init__(
        self,
        model_dir: str,
        det_conf: float = 0.35,
        ocr_conf: float = 0.45,
        threads: int = 0,
        ocr_model: str = model_registry.DEFAULT_MODEL,
        det_model: str = model_registry.DEFAULT_DETECTOR,
    ):
        self.model_dir = model_dir
        self.threads = threads
        self.det_model = det_model if model_registry.detector_available(det_model)[0] else model_registry.DEFAULT_DETECTOR
        primary, fallback = model_registry.detector_paths(self.det_model)
        self.detector = PlateDetector(primary, fallback_path=fallback, threads=threads)
        self.ocr_model = ocr_model if model_registry.preload(ocr_model, model_dir, threads) else model_registry.DEFAULT_MODEL
        self.reader = model_registry.build(self.ocr_model, model_dir, threads)
        self._reader_lock = __import__("threading").Lock()
        self.det_conf = det_conf
        self.ocr_conf = ocr_conf
        self._warmup()

    # ----------------------------------------------------------- model switch
    def set_det_model(self, model_id: str) -> bool:
        """Switch the plate detector live; keeps the working one on failure."""
        if not model_id or model_id == self.det_model:
            return True
        ok, why = model_registry.detector_available(model_id)
        if not ok:
            print(f"[alpr] keeping detector {self.det_model}: {why}")
            return False
        try:
            primary, fallback = model_registry.detector_paths(model_id)
            detector = PlateDetector(primary, fallback_path=fallback, threads=self.threads)
            detector.detect(np.zeros((480, 640, 3), dtype=np.uint8), self.det_conf)
        except Exception as exc:
            print(f"[alpr] keeping detector {self.det_model}: {exc}")
            return False
        self.detector = detector
        self.det_model = model_id
        return True

    def set_ocr_model(self, model_id: str) -> bool:
        """Switch the OCR model live; keeps the working one on failure."""
        if not model_id or model_id == self.ocr_model:
            return True
        with self._reader_lock:
            try:
                reader = model_registry.build(model_id, self.model_dir, self.threads)
            except Exception as exc:
                print(f"[alpr] keeping {self.ocr_model}: {exc}")
                return False
            self.reader = reader
            self.ocr_model = model_id
            return True

    def _warmup(self) -> None:
        """Build TensorRT engines / CUDA kernels once at startup instead of on
        the first real vehicle."""
        import os as _os

        if _os.environ.get("ALPR_WARMUP", "1") in ("0", "false", "False"):
            return
        try:
            dummy = np.zeros((480, 640, 3), dtype=np.uint8)
            self.detector.detect(dummy, self.det_conf)
            self.reader.read(dummy[100:140, 100:300])
        except Exception:
            pass

    def providers(self) -> dict:
        info = active_providers()
        info["detector"] = self.detector.providers
        info["reader"] = self.reader.providers
        info["det_model"] = self.det_model
        info["ocr_model"] = self.ocr_model
        return info


    def process_frame(
        self,
        frame: np.ndarray,
        max_plates: int = 8,
        det_conf: float | None = None,
        ocr_conf: float | None = None,
        min_plate_px: int = 0,
        use_fallback: bool = True,
        freezone: str | None = None,
        ocr_model: str | None = None,
        det_model: str | None = None,
    ) -> tuple[List[PlateDetection], float]:
        """Read every plate in one frame.

        Thresholds default to the values the engine was created with, but can be
        overridden per call so the dashboard can change them at runtime.
        """
        if ocr_model and ocr_model != self.ocr_model:
            self.set_ocr_model(ocr_model)
        if det_model and det_model != self.det_model:
            self.set_det_model(det_model)
        det_conf = self.det_conf if det_conf is None else float(det_conf)
        ocr_conf = self.ocr_conf if ocr_conf is None else float(ocr_conf)
        t0 = time.perf_counter()
        out: List[PlateDetection] = []
        boxes = self.detector.detect(frame, det_conf, use_fallback, min_plate_px)[:max_plates]
        # Character-detector readers need the full frame (not the crop) and can
        # read every plate of the frame in one pass.
        ready = None
        read_many = getattr(self.reader, "read_many", None)
        if read_many is not None and boxes:
            try:
                ready = list(read_many(frame, boxes, ocr_conf))
            except Exception as exc:
                print(f"[alpr] frame reader failed, falling back to crops: {exc}")
                ready = None
        for idx, box in enumerate(boxes):
            crop = box.crop(frame)
            if crop.size == 0:
                continue
            rd = ready[idx] if ready is not None and idx < len(ready) else None
            if rd is None or not rd.text or rd.confidence < ocr_conf:
                alt = self.reader.read_best(crop, ocr_conf)
                if rd is None or not rd.text or alt.confidence > rd.confidence:
                    rd = alt
            if not rd.text or rd.confidence < ocr_conf:
                continue
            parsed = decode_full(parse_plate(rd.text, freezone), freezone)
            out.append(
                PlateDetection(
                    plate=rd.text,
                    display=pretty(parsed),
                    parsed=parsed,
                    det_conf=round(box.conf, 4),
                    ocr_conf=round(rd.confidence, 4),
                    bbox=(box.x1, box.y1, box.x2, box.y2),
                    crop=crop,
                    text=rd.text,
                )
            )
        return out, round((time.perf_counter() - t0) * 1000, 1)

    def process_image(self, bgr: np.ndarray) -> tuple[List[PlateDetection], float]:
        return self.process_frame(bgr)


def _persian_label(frame: np.ndarray, text: str, x: int, y: int, ok: bool) -> np.ndarray:
    """Draw a Persian-capable label with PIL (OpenCV's fonts cannot shape Persian).

    Falls back to OpenCV text when Pillow or the font is unavailable.
    """
    import os

    font_path = os.environ.get(
        "ALPR_LABEL_FONT", os.path.join(os.path.dirname(__file__), "..", "fonts", "Vazirmatn-Bold.ttf")
    )
    try:
        from PIL import Image, ImageDraw, ImageFont

        if not os.path.exists(font_path):
            raise FileNotFoundError(font_path)
        size = max(14, int(frame.shape[0] / 42))
        font = ImageFont.truetype(font_path, size)
        pad = max(4, size // 4)
        probe = Image.new("RGB", (10, 10))
        tw, th = ImageDraw.Draw(probe).textbbox((0, 0), text, font=font)[2:]
        tw, th = int(tw), int(th or size)

        # Build a plate-style white badge with black Persian text.
        badge = Image.new("RGB", (tw + pad * 2, th + pad * 2), (245, 247, 250))
        d = ImageDraw.Draw(badge)
        d.rectangle([0, 0, badge.width - 1, badge.height - 1], outline=(20, 26, 34), width=2)
        d.text((pad, pad - th * 0.15), text, font=font, fill=(16, 20, 26))
        badge = np.array(badge)

        bx = max(0, min(x, frame.shape[1] - badge.shape[1]))
        by = max(0, y - badge.shape[0])
        if by + badge.shape[0] <= frame.shape[0] and badge.shape[1] <= frame.shape[1]:
            frame[by : by + badge.shape[0], bx : bx + badge.shape[1]] = cv2.cvtColor(
                badge, cv2.COLOR_RGB2BGR
            )
        return frame
    except Exception:
        (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 2)
        cv2.rectangle(frame, (x, y - th - 8), (x + tw + 8, y), (80, 200, 90), -1)
        cv2.putText(frame, text, (x + 4, y - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (10, 20, 10), 2)
        return frame


def annotate(frame: np.ndarray, dets: List[PlateDetection]) -> np.ndarray:
    vis = frame.copy()
    for d in dets:
        x1, y1, x2, y2 = d.bbox
        ok = d.parsed.get("valid")
        color = (80, 200, 90) if ok else (60, 170, 240)
        cv2.rectangle(vis, (x1, y1), (x2, y2), color, 2)
        p = d.parsed
        label = " ".join(str(x) for x in [p.get("part1", ""), p.get("letter", ""), p.get("part2", "")]).strip()
        if p.get("region"):
            label = f"{label} - {p['region']}"
        vis = _persian_label(vis, to_persian_digits(label or d.plate), x1, y1 - 3, ok)
    return vis
