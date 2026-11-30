"""Per-camera region of interest (ROI).

A camera may be given a polygon; only plates (and vehicles, when the gate runs)
whose box centre falls inside it are reported. Coordinates are **normalised**
0..1 so the region survives a resolution or sub-stream change.

The polygon is kept as JSON: ``[[0.1, 0.2], [0.6, 0.2], [0.6, 0.9]]``.
"""
from __future__ import annotations

import json
from typing import Any, Iterable, List, Optional, Sequence, Tuple

import cv2
import numpy as np

Point = Tuple[float, float]

MAX_POINTS = 64
MIN_POINTS = 3


def normalise(region: Any) -> Optional[List[Point]]:
    """Validate/normalise a region into a list of (x, y) in 0..1, or None.

    Accepts a JSON string, a list of pairs, or a flat list of numbers. Returns
    None for "no region" (empty, too few points, malformed).
    """
    if region is None:
        return None
    if isinstance(region, str):
        text = region.strip()
        if not text:
            return None
        try:
            region = json.loads(text)
        except ValueError:
            return None
    if isinstance(region, dict):  # tolerate {"points": [...]}
        region = region.get("points")
    if not isinstance(region, (list, tuple)):
        return None
    pts: List[Point] = []
    if region and all(isinstance(v, (int, float)) for v in region):
        if len(region) % 2:
            return None
        region = [(region[i], region[i + 1]) for i in range(0, len(region), 2)]
    for item in region:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            return None
        try:
            x, y = float(item[0]), float(item[1])
        except (TypeError, ValueError):
            return None
        pts.append((min(1.0, max(0.0, x)), min(1.0, max(0.0, y))))
        if len(pts) > MAX_POINTS:
            return None
    if len(pts) < MIN_POINTS:
        return None
    # A degenerate polygon (all points on one line) would reject every detection.
    area = polygon_area(pts)
    return pts if area > 1e-4 else None


def to_json(region: Optional[Sequence[Point]]) -> Optional[str]:
    pts = normalise(region)
    if not pts:
        return None
    return json.dumps([[round(x, 5), round(y, 5)] for x, y in pts])


def from_json(value: Any) -> Optional[List[Point]]:
    return normalise(value)


def polygon_area(pts: Sequence[Point]) -> float:
    """Shoelace area in normalised units."""
    if len(pts) < 3:
        return 0.0
    s = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def to_pixels(pts: Sequence[Point], width: int, height: int) -> np.ndarray:
    return np.array([[x * width, y * height] for x, y in pts], dtype=np.int32)


def point_inside(x: float, y: float, pts: Sequence[Point], width: int, height: int) -> bool:
    poly = to_pixels(pts, width, height)
    return cv2.pointPolygonTest(poly, (float(x), float(y)), False) >= 0


def box_inside(box: Any, pts: Sequence[Point], width: int, height: int,
               min_fraction: float = 0.5) -> bool:
    """True when enough of the box lies inside the region.

    The centre alone is too strict for plates straddling the line and too loose
    for a large box that only clips the region, so the box corners are sampled.
    """
    try:
        x1, y1, x2, y2 = float(box.x1), float(box.y1), float(box.x2), float(box.y2)
    except AttributeError:
        x1, y1, x2, y2 = (float(v) for v in box)
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    if point_inside(cx, cy, pts, width, height):
        return True
    samples = [(x1, y1), (x2, y1), (x1, y2), (x2, y2),
               ((x1 + x2) / 2, y1), ((x1 + x2) / 2, y2),
               (x1, (y1 + y2) / 2), (x2, (y1 + y2) / 2)]
    inside = sum(1 for px, py in samples if point_inside(px, py, pts, width, height))
    return inside / len(samples) >= min_fraction


def filter_boxes(boxes: Iterable[Any], pts: Optional[Sequence[Point]], width: int, height: int,
                 min_fraction: float = 0.5) -> List[Any]:
    """Keep the boxes that fall inside the region (all of them when pts is None)."""
    boxes = list(boxes)
    if not pts:
        return boxes
    return [b for b in boxes if box_inside(b, pts, width, height, min_fraction)]


def dim_outside(frame: np.ndarray, pts: Sequence[Point], factor: float = 0.35) -> np.ndarray:
    """Darken everything outside the polygon (preview feedback, not detection)."""
    h, w = frame.shape[:2]
    poly = to_pixels(pts, w, h)
    mask = np.zeros((h, w), dtype=np.uint8)
    cv2.fillPoly(mask, [poly], 255)
    out = frame.copy()
    out[mask == 0] = (out[mask == 0] * factor).astype(np.uint8)
    cv2.polylines(out, [poly], True, (60, 200, 220), 2)
    return out


def parse_cli(text: str) -> Optional[List[Point]]:
    """CLI form: either JSON or "0.1,0.2 0.6,0.2 0.6,0.9" (pixels allowed with --region-px)."""
    if not text:
        return None
    t = text.strip()
    if t.startswith("["):
        return normalise(t)
    pts: List[Point] = []
    for chunk in t.replace(";", " ").split():
        parts = chunk.split(",")
        if len(parts) != 2:
            return None
        try:
            pts.append((float(parts[0]), float(parts[1])))
        except ValueError:
            return None
    return normalise(pts)


def describe(pts: Optional[Sequence[Point]]) -> str:
    if not pts:
        return "full frame"
    return f"{len(pts)}-point region, {polygon_area(pts) * 100:.0f}% of frame"


__all__ = [
    "normalise", "to_json", "from_json", "polygon_area", "to_pixels", "point_inside",
    "box_inside", "filter_boxes", "dim_outside", "parse_cli", "describe",
]
