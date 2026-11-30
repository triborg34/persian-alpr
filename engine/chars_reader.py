"""Character-detector plate reader (chars_best_v26.onnx).

Unlike the CRNN readers this model does not read a crop: it **detects** the
characters of a plate and classifies each one. It was trained on whole camera
frames, so it needs a frame (scene context) and a large input — measured on the
10 reference frames, character recovery by input size:

    640 -> 4/10 plates   768 -> 5/10   960 -> 8/10   1024 -> 8/10   1280 -> 2/10

Hence 960 as the working size with a 1024 retry. Two preprocessing details are
load-bearing and were verified by experiment, not assumed:

* the frame is **stretched** to a square (the boxes come back in that square's
  pixel space; letterboxing puts every character ~80 px off),
* channels are fed as **BGR** (the conversion to RGB loses the middle letter).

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
from typing import Any, Dict, List, Sequence, Tuple

import cv2
import numpy as np

from .enhance import to_gray
from .ort_providers import make_session
from .reader import PlateRead, canonical, parse_plate

# Queries below this score are noise in every frame measured.
SCORE_FLOOR = 0.15
# Input sizes tried in order; the first that yields a legal plate wins.
SIZES: Tuple[int, ...] = (960, 1024)


@dataclass
class _Char:
    x: float
    y: float
    x1: float
    y1: float
    x2: float
    y2: float
    score: float
    cls: int

    @property
    def h(self) -> float:
        return self.y2 - self.y1


@dataclass
class _Box:
    x1: float
    y1: float
    x2: float
    y2: float


def _iou(a: _Char, b: _Char) -> float:
    ix1, iy1 = max(a.x1, b.x1), max(a.y1, b.y1)
    ix2, iy2 = min(a.x2, b.x2), min(a.y2, b.y2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    union = (a.x2 - a.x1) * (a.y2 - a.y1) + (b.x2 - b.x1) * (b.y2 - b.y1) - inter
    return inter / union if union > 0 else 0.0


class CharsPlateReader:
    """Reads plates by detecting their characters on the full frame."""

    kind = "chars"

    def __init__(self, model_path: str, labels_path: str, threads: int = 0, size: int = 0):
        self.model_path = model_path
        self.size = int(size) if size else SIZES[0]
        self.sess = make_session(model_path, threads)
        self.in_name = self.sess.get_inputs()[0].name
        with open(labels_path, encoding="utf-8") as f:
            self.labels: List[str] = json.load(f)

    @property
    def providers(self) -> list:
        return list(self.sess.get_providers())

    # ------------------------------------------------------------------ internals
    def _label(self, cls: int) -> str:
        return self.labels[cls] if 0 <= cls < len(self.labels) else ""

    def _queries(self, img: np.ndarray, size: int) -> List[_Char]:
        """Detect characters; coordinates are returned in *image* pixels."""
        h, w = img.shape[:2]
        x = cv2.resize(img, (size, size), interpolation=cv2.INTER_LINEAR)
        x = x.astype(np.float32) / 255.0  # BGR on purpose, see module docstring
        out = self.sess.run(None, {self.in_name: x.transpose(2, 0, 1)[None]})[0]
        rows = out[0] if out.ndim == 3 else out
        sx, sy = size / max(1, w), size / max(1, h)
        chars: List[_Char] = []
        for r in rows:
            if r.shape[0] < 6:
                continue
            x1, y1, x2, y2, sc, cls = (float(v) for v in r[:6])
            if sc < SCORE_FLOOR or x2 <= x1 or y2 <= y1:
                continue
            chars.append(
                _Char(
                    x=(x1 + x2) / 2 / sx,
                    y=(y1 + y2) / 2 / sy,
                    x1=x1 / sx,
                    y1=y1 / sy,
                    x2=x2 / sx,
                    y2=y2 / sy,
                    score=sc,
                    cls=int(cls),
                )
            )
        # Drop duplicate predictions of one glyph (the head can fire twice).
        chars.sort(key=lambda c: -c.score)
        kept: List[_Char] = []
        for c in chars:
            if any(_iou(c, k) > 0.5 for k in kept):
                continue
            kept.append(c)
        return kept

    def _line(self, chars: Sequence[_Char], box: _Box) -> List[_Char]:
        """Characters of the plate line inside (or just around) ``box``."""
        padx = max(12.0, 0.10 * (box.x2 - box.x1))
        pady = max(10.0, 0.30 * (box.y2 - box.y1))
        inside = [
            c
            for c in chars
            if c.x >= box.x1 - padx
            and c.x <= box.x2 + padx
            and c.y >= box.y1 - pady
            and c.y <= box.y2 + pady
        ]
        if not inside:
            return []
        inside.sort(key=lambda c: c.y)
        rows: List[List[_Char]] = []
        for c in inside:
            for row in rows:
                tol = max(5.0, 0.45 * max(c.h, 1.0))
                if abs(c.y - float(np.mean([r.y for r in row]))) < tol:
                    row.append(c)
                    break
            else:
                rows.append([c])
        line = max(rows, key=len) if rows else []
        line.sort(key=lambda c: c.x)
        return line

    def _read(self, chars: Sequence[_Char], box: _Box) -> PlateRead:
        line = self._line(chars, box)
        if not line:
            return PlateRead(text="", raw="", confidence=0.0)
        raw = "".join(self._label(c.cls) for c in line)
        conf = float(np.mean([c.score for c in line]))
        return PlateRead(text=canonical(raw), raw=raw, confidence=conf)

    # ------------------------------------------------------------------ reading
    def read_in_box(self, frame: np.ndarray, box, min_conf: float = 0.45) -> PlateRead:
        """Read the plate inside ``box`` from a full frame.

        Tries each input size and keeps the first decode that parses as a legal
        Iranian plate; otherwise returns the most complete / most confident one.
        """
        area = _Box(box.x1, box.y1, box.x2, box.y2)
        best: PlateRead | None = None
        sizes = [self.size] + [s for s in SIZES if s != self.size]
        for size in sizes:
            read = self._read(self._queries(frame, size), area)
            if read.text and parse_plate(read.text)["valid"]:
                if read.confidence >= min_conf or best is None:
                    return read
                best = best or read
            if best is None or (len(read.text) > len(best.text)) or (
                len(read.text) == len(best.text) and read.confidence > best.confidence
            ):
                best = read
        return best or PlateRead(text="", raw="", confidence=0.0)

    def read_many(self, frame: np.ndarray, boxes: Sequence[Any], min_conf: float = 0.45) -> List[PlateRead]:
        """Read several plates on one frame with a single pass per input size."""
        if not boxes:
            return []
        best: List[PlateRead] = [PlateRead(text="", raw="", confidence=0.0) for _ in boxes]
        pending = list(range(len(boxes)))
        for size in [self.size] + [s for s in SIZES if s != self.size]:
            if not pending:
                break
            chars = self._queries(frame, size)
            still: List[int] = []
            for i in pending:
                b = boxes[i]
                read = self._read(chars, _Box(b.x1, b.y1, b.x2, b.y2))
                prev = best[i]
                if read.text and (len(read.text) > len(prev.text) or (
                    len(read.text) == len(prev.text) and read.confidence > prev.confidence
                )):
                    best[i] = read
                if best[i].text and parse_plate(best[i].text)["valid"]:
                    continue
                still.append(i)
            pending = still
        return best

    def read(self, crop_bgr: np.ndarray, variant: int = 0) -> PlateRead:
        """Crop-only path (no frame context). Kept so the reader interface holds.

        The crop is padded into a wider canvas so the detector still sees some
        surroundings; accuracy is lower than the frame path by design.
        """
        if crop_bgr is None or crop_bgr.size == 0:
            return PlateRead(text="", raw="", confidence=0.0)
        gray = cv2.cvtColor(to_gray(crop_bgr), cv2.COLOR_GRAY2BGR)
        h, w = gray.shape[:2]
        canvas = np.zeros((max(int(h * 2.6), 64), max(int(w * 1.6), 64), 3), dtype=np.uint8)
        y0, x0 = (canvas.shape[0] - h) // 2, (canvas.shape[1] - w) // 2
        canvas[y0 : y0 + h, x0 : x0 + w] = gray
        return self.read_in_box(canvas, _Box(0, 0, canvas.shape[1], canvas.shape[0]), 0.0)

    def read_best(self, crop_bgr: np.ndarray, min_conf: float = 0.45) -> PlateRead:
        """Crop-only fallback used when no frame is available."""
        best = self.read(crop_bgr)
        if best.text and (parse_plate(best.text)["valid"] or best.confidence >= min_conf):
            return best
        h, w = crop_bgr.shape[:2]
        for scale in (1.6, 2.4):
            up = cv2.resize(crop_bgr, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_CUBIC)
            alt = self.read(up)
            if alt.text and parse_plate(alt.text)["valid"] and alt.confidence >= best.confidence:
                best = alt
        return best


def assemble(chars: Sequence[_Char], box: _Box) -> Dict[str, Any]:  # pragma: no cover - debug helper
    """Debug helper: character rows and class ids for one box."""
    return {"n": len(chars), "box": (box.x1, box.y1, box.x2, box.y2)}


__all__ = ["CharsPlateReader", "SCORE_FLOOR", "SIZES"]
