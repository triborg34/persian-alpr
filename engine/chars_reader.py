"""Character-detector plate reader (chars_best_v26.onnx).

This model is a **YOLO character detector**, not a CRNN: it takes a plate crop
and returns one box + class per character. Decoding is therefore "sort the boxes
by x and join the classes", exactly like the training pipeline did.

Preprocessing must match Ultralytics ``predict`` — a letterbox (aspect-preserving
resize + grey pad to a square). Two plausible alternatives were measured and are
wrong here:

* stretching the crop to a square destroys the plate's aspect and reads 3-4/10;
* feeding the whole frame instead of the crop reads 4/10 and costs 340 ms.

Correct letterboxed crops read 9/10 (10/10 when the plate box comes from the
Platrix detector) in 39-62 ms depending on input size.

Model I/O
---------
input : images  (1, 3, H, W) float32 /255, H and W divisible by 32
output: output0 (1, 300, 6)  ->  x1, y1, x2, y2, score, class_id

Class ids come from ``models/chars_v26.labels.json`` (39 entries): 0-9 digits,
then ``D``, ``S``, ``الف``, ``ب``, ... ``ی``. Index 32 is the same ``ه`` written
with a ZWNJ, so both ids decode to one letter.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import List, Sequence, Tuple

import cv2
import numpy as np

from .ort_providers import make_session
from .reader import PlateRead, canonical, parse_plate

# Below this score a query is noise on every reference frame measured.
SCORE_FLOOR = 0.25
# Input sizes tried in order. 416 is the default (best accuracy/latency), 320 is
# the cheap second opinion, 640 recovers the odd plate that needs more pixels.
SIZES: Tuple[int, ...] = (416, 320, 640)
PAD_VALUE = 114  # Ultralytics letterbox grey


@dataclass
class _Char:
    x1: float
    score: float
    cls: int


def letterbox(img: np.ndarray, size: int) -> np.ndarray:
    """Aspect-preserving resize onto a grey square (Ultralytics convention)."""
    h, w = img.shape[:2]
    if h == 0 or w == 0:
        return np.full((size, size, 3), PAD_VALUE, np.uint8)
    scale = min(size / w, size / h)
    nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
    resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
    if resized.ndim == 2:
        resized = cv2.cvtColor(resized, cv2.COLOR_GRAY2BGR)
    canvas = np.full((size, size, 3), PAD_VALUE, dtype=np.uint8)
    dx, dy = (size - nw) // 2, (size - nh) // 2
    canvas[dy : dy + nh, dx : dx + nw] = resized
    return canvas


class CharsPlateReader:
    """Reads one plate crop by detecting its characters."""

    kind = "chars"

    def __init__(self, model_path: str, labels_path: str, threads: int = 0, size: int = 0,
                 provider: str | None = None):
        self.model_path = model_path
        self.size = int(size) if size else SIZES[0]
        self.sess = make_session(model_path, threads, provider)
        self.in_name = self.sess.get_inputs()[0].name
        with open(labels_path, encoding="utf-8") as f:
            self.labels: List[str] = json.load(f)

    @property
    def providers(self) -> list:
        return list(self.sess.get_providers())

    # ------------------------------------------------------------------ internals
    def _label(self, cls: int) -> str:
        return self.labels[cls] if 0 <= cls < len(self.labels) else ""

    def _chars(self, crop_bgr: np.ndarray, size: int, thr: float = SCORE_FLOOR) -> List[_Char]:
        x = letterbox(crop_bgr, size).astype(np.float32) / 255.0
        out = self.sess.run(None, {self.in_name: x.transpose(2, 0, 1)[None]})[0]
        rows = out[0] if out.ndim == 3 else out
        chars: List[_Char] = []
        for r in rows:
            if r.shape[0] < 6:
                continue
            x1, _y1, x2, _y2, sc, cls = (float(v) for v in r[:6])
            if sc < thr or x2 <= x1:
                continue
            chars.append(_Char(x1=x1, score=sc, cls=int(cls)))
        # Left-to-right is the order the characters are printed in.
        chars.sort(key=lambda c: c.x1)
        return chars

    def _decode(self, chars: Sequence[_Char]) -> PlateRead:
        raw = "".join(self._label(c.cls) for c in chars)
        conf = float(np.mean([c.score for c in chars])) if chars else 0.0
        return PlateRead(text=canonical(raw), raw=raw, confidence=conf)

    # ------------------------------------------------------------------ reading
    def read(self, crop_bgr: np.ndarray, variant: int = 0) -> PlateRead:
        if crop_bgr is None or crop_bgr.size == 0:
            return PlateRead(text="", raw="", confidence=0.0)
        return self._decode(self._chars(crop_bgr, self.size))

    def read_best(self, crop_bgr: np.ndarray, min_conf: float = 0.45) -> PlateRead:
        """Read a plate crop, retrying other input sizes until the layout parses.

        A crop that decodes to an illegal Iranian layout gets a second and third
        opinion at a different input size; the first *valid* decode wins, else the
        longest / most confident one.
        """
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


__all__ = ["CharsPlateReader", "letterbox", "SCORE_FLOOR", "SIZES"]
