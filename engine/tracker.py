"""Plate tracking + multi-frame voting.

A plate is usually visible for several frames. Reading each frame independently
throws that away: one frame may drop a digit, the next frame gets it. This keeps
a short track per plate and votes on the decoded text, so a fast-moving or
blurred car gets the best read of its whole pass instead of a coin flip.

Tracking is deliberately dependency-free: greedy matching by IoU, falling back to
centre distance for fast vehicles that jump between frames at low FPS.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

Box = Tuple[int, int, int, int]


def _iou(a: Box, b: Box) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def _centre_gap(a: Box, b: Box) -> float:
    ax, ay = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
    bx, by = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    scale = max(1.0, ((a[2] - a[0]) + (a[3] - a[1])) / 2)
    return ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5 / scale


def _sharpness(det: Any) -> float:
    """Laplacian variance of the plate crop: how much detail this frame had."""
    try:
        crop = getattr(det, "crop", None)
        if crop is None or getattr(crop, "size", 0) == 0:
            return 0.0
        import cv2

        gray = crop if crop.ndim == 2 else cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        return float(cv2.Laplacian(gray, cv2.CV_64F).var())
    except Exception:
        return 0.0


def _similar_scale(a: Box, b: Box, lo: float = 0.6, hi: float = 1.7) -> bool:
    """Plates do not change size much between two frames of the same vehicle."""
    aw, ah = max(1, a[2] - a[0]), max(1, a[3] - a[1])
    bw, bh = max(1, b[2] - b[0]), max(1, b[3] - b[1])
    rw, rh = bw / aw, bh / ah
    return lo <= rw <= hi and lo <= rh <= hi


@dataclass
class Track:
    track_id: int
    box: Box
    age: int = 0            # frames since last seen
    hits: int = 1
    votes: Counter = field(default_factory=Counter)
    best_conf: Dict[str, float] = field(default_factory=dict)
    obs: List[Tuple[str, float, float]] = field(default_factory=list)  # (text, ocr_conf, sharpness)
    DECAY: float = 0.82  # per-frame weight loss when ranking reads

    def add(self, text: str, conf: float, sharpness: float = 0.0) -> None:
        if not text:
            return
        self.votes[text] += 1
        self.best_conf[text] = max(self.best_conf.get(text, 0.0), conf)
        self.obs.append((text, conf, max(0.0, float(sharpness))))
        self.hits += 1

    @property
    def winner(self) -> Optional[str]:
        """Best read of this pass: recent, sharp and confident.

        Three rules were measured on a 2-sharp/3-blurred pass:

        * counting votes - 4/10: once a car blurs, every later frame repeats the
          same wrong string, so the degraded read wins the majority;
        * best OCR confidence - 9/10: blur can make the reader *more* sure of a
          wrong glyph (`س` read as `ص` at 0.98 against the sharp frame's 0.91);
        * confidence x sharpness x recency - the rule below.

        Recency matters because a track can outlive its vehicle: when the next
        car appears where the last one vanished, its reads must be able to take
        over instead of being outvoted by the older vehicle (seen on a 10-pass
        video: 4/10 plates, one reported with the previous car's text).
        """
        if not self.obs:
            return None
        smax = max((o[2] for o in self.obs), default=0.0)
        score: Dict[str, float] = {}
        last = len(self.obs) - 1
        for i, (text, conf, sharp) in enumerate(self.obs):
            rel = (0.3 + 0.7 * sharp / smax) if smax > 0 else 1.0
            recency = self.DECAY ** (last - i)
            score[text] = max(score.get(text, 0.0), conf * rel * recency)
        return max(score, key=lambda t: (score[t], self.votes[t]))

    @property
    def votes_for_winner(self) -> int:
        w = self.winner
        return self.votes.get(w, 0) if w else 0


class PlateTracker:
    """Greedy IoU tracker for plate boxes; keeps a vote per track.

    ``min_votes`` is what the caller can use to hold a detection back until the
    same plate has been read twice (fewer wrong rows on a fast gate).
    """

    def __init__(self, iou_thr: float = 0.30, max_gap: float = 1.2, max_age: int = 12, vote_window: int = 8):
        self.iou_thr = iou_thr
        self.max_gap = max_gap
        self.max_age = max_age
        self.vote_window = vote_window
        self.tracks: List[Track] = []
        self._next_id = 1

    # ------------------------------------------------------------------ update
    def update(self, detections: List[Any]) -> List[Any]:
        """Match detections to tracks, vote, and annotate them in place.

        Each detection gets ``track_id`` (int), ``votes`` (int) and, when a track
        has an established winner, ``plate``/``text`` replaced by that winner.
        Returns the same list.
        """
        # expire stale tracks first
        for t in self.tracks:
            t.age += 1
        self.tracks = [t for t in self.tracks if t.age <= self.max_age]

        pairs: List[Tuple[float, int, int]] = []
        for di, d in enumerate(detections):
            box = tuple(int(v) for v in getattr(d, "bbox", (0, 0, 0, 0)))
            for ti, t in enumerate(self.tracks):
                iou = _iou(box, t.box)
                if iou >= self.iou_thr:
                    pairs.append((1.0 + iou, di, ti))
                elif _centre_gap(box, t.box) <= self.max_gap:
                    pairs.append((iou, di, ti))
        pairs.sort(reverse=True)

        used_d: set[int] = set()
        used_t: set[int] = set()
        for _score, di, ti in pairs:
            if di in used_d or ti in used_t:
                continue
            used_d.add(di)
            used_t.add(ti)
            d, t = detections[di], self.tracks[ti]
            t.box = tuple(int(v) for v in getattr(d, "bbox", t.box))
            t.age = 0
            t.add(getattr(d, "plate", ""), float(getattr(d, "ocr_conf", 0.0)), _sharpness(d))
            self._apply(d, t)

        for di, d in enumerate(detections):
            if di in used_d:
                continue
            t = Track(track_id=self._next_id, box=tuple(int(v) for v in getattr(d, "bbox", (0, 0, 0, 0))))
            self._next_id += 1
            t.add(getattr(d, "plate", ""), float(getattr(d, "ocr_conf", 0.0)), _sharpness(d))
            self.tracks.append(t)
            self._apply(d, t)

        # keep the vote history bounded
        for t in self.tracks:
            if sum(t.votes.values()) > self.vote_window:
                t.votes = Counter(dict(t.votes.most_common(3)))
                keep = set(t.votes)
                t.best_conf = {k: v for k, v in t.best_conf.items() if k in keep}
        return detections

    def _apply(self, det: Any, track: Track) -> None:
        try:
            det.track_id = track.track_id
            det.votes = track.votes_for_winner
        except Exception:
            return
        winner = track.winner
        current = getattr(det, "plate", "")
        if winner and winner != current:
            # keep the raw read available, replace the reported one with the vote
            try:
                det.raw_plate = current
                det.plate = winner
                det.text = winner
            except Exception:
                return

    # ------------------------------------------------------------------ helpers
    def summary(self) -> List[Dict[str, Any]]:
        return [
            {
                "id": t.track_id,
                "box": list(t.box),
                "hits": t.hits,
                "age": t.age,
                "votes": dict(t.votes),
                "winner": t.winner,
            }
            for t in self.tracks
        ]

    def reset(self) -> None:
        self.tracks = []
        self._next_id = 1


__all__ = ["PlateTracker", "Track"]
