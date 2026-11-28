"""Segmentation-free CRNN + CTC Persian plate reader (ONNX).

Model I/O
---------
input : input  (1, 1, 32, 128) float32 grayscale /255
output: logits (1, T=31, C=33)  ->  CTC, blank = last index (C-1)
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import List, Tuple

import numpy as np
import onnxruntime as ort

from .enhance import reader_input

PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
LATIN_DIGITS = "0123456789"
DIGIT_MAP = {p: l for p, l in zip(PERSIAN_DIGITS, LATIN_DIGITS)}
DIGIT_MAP.update({l: l for l in LATIN_DIGITS})


@dataclass
class PlateRead:
    text: str          # normalised, e.g. "81و63813" pieces joined
    raw: str           # raw decoded string straight from the model
    confidence: float  # mean per-character probability


def _ctc_greedy(logits: np.ndarray, labels: List[str]) -> Tuple[str, float]:
    """logits: (T, C). Returns decoded text and mean char probability."""
    probs = logits.astype(np.float32)
    probs = probs - probs.max(axis=1, keepdims=True)
    probs = np.exp(probs)
    probs /= probs.sum(axis=1, keepdims=True)

    best = probs.argmax(axis=1)
    blank = len(labels)
    out: List[str] = []
    confs: List[float] = []
    prev = -1
    for t, idx in enumerate(best):
        if idx != prev and idx != blank and idx < len(labels):
            out.append(labels[idx])
            confs.append(float(probs[t, idx]))
        prev = idx
    text = "".join(out)
    conf = float(np.mean(confs)) if confs else 0.0
    return text, conf


class PlateReader:
    def __init__(self, model_path: str, labels_path: str, threads: int = 0):
        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        if threads:
            so.intra_op_num_threads = threads
        self.sess = ort.InferenceSession(model_path, so, providers=["CPUExecutionProvider"])
        self.in_name = self.sess.get_inputs()[0].name
        with open(labels_path, encoding="utf-8") as f:
            self.labels = json.load(f)

    def read(self, crop_bgr: np.ndarray, variant: int = 0) -> PlateRead:
        x = reader_input(crop_bgr, variant)
        logits = self.sess.run(None, {self.in_name: x})[0]
        raw, conf = _ctc_greedy(logits[0], self.labels)
        return PlateRead(text=normalise_plate(raw), raw=raw, confidence=conf)

    def read_best(self, crop_bgr: np.ndarray, min_conf: float = 0.45) -> PlateRead:
        """Default read; if the string is not a valid Iranian layout, try two
        cheap perturbations and keep the best valid decode (else the most
        confident one). Marginal plates sit on the CTC decision boundary, so a
        second opinion recovers letters/digits the first pass drops."""
        first = self.read(crop_bgr, 0)
        if parse_plate(first.text)["valid"] or first.confidence < min_conf:
            return first
        best = first
        for variant in (1, 2):
            alt = self.read(crop_bgr, variant)
            if parse_plate(alt.text)["valid"]:
                if not parse_plate(best.text)["valid"] or alt.confidence > best.confidence:
                    best = alt
                if parse_plate(best.text)["valid"] and best.confidence >= 0.8:
                    break
            elif alt.confidence > best.confidence + 0.05:
                best = alt
        if parse_plate(best.text)["valid"] is False and parse_plate(first.text)["valid"]:
            return first
        return best


# ---------------------------------------------------------------- normalisation
_NON_PLATE = re.compile(r"[^0-9۰-۹ابپتجچحخدذرزژسشصضطظعغفقکگلمنو هءآأئؤيةى]")


def to_latin_digits(s: str) -> str:
    return "".join(DIGIT_MAP.get(c, c) for c in s)


def to_persian_digits(s: str) -> str:
    return "".join(PERSIAN_DIGITS[int(c)] if c in LATIN_DIGITS else c for c in str(s))


def normalise_plate(raw: str) -> str:
    """Keep only plate-legal characters and collapse whitespace.

    Iranian layout is DD L DDD DD -> we return 7-8 compact characters,
    e.g. "81و63813".
    """
    s = raw.replace(" ", "").replace("\u200c", "")
    s = _NON_PLATE.sub("", s)
    return s.strip()


def parse_plate(text: str) -> dict:
    """Split a compact plate string into the standard Iranian fields."""
    s = to_latin_digits(text)
    if len(s) < 6:
        return {"valid": False, "compact": s, "part1": "", "letter": "", "part2": "", "region": ""}

    # Layout: 2 digits | letter | 3 digits | 2-digit region
    letter_idx = next((i for i, c in enumerate(s) if not c.isdigit()), -1)
    if letter_idx < 0:
        return {"valid": False, "compact": s, "part1": s[:2], "letter": "", "part2": s[2:5], "region": s[5:7]}

    part1 = s[:letter_idx]
    letter = s[letter_idx]
    rest = s[letter_idx + 1 :]
    part2 = rest[:-2] if len(rest) > 2 else rest
    region = rest[-2:] if len(rest) >= 2 else ""
    valid = len(part1) == 2 and len(part2) == 3 and len(region) == 2 and region != "00"
    return {
        "valid": valid,
        "compact": s,
        "part1": part1,
        "letter": letter,
        "part2": part2,
        "region": region,
    }


def pretty(parsed: dict) -> str:
    """Human display: '81 و 638 - ایران 13'."""
    if not parsed.get("part1"):
        return parsed.get("compact", "")
    return f"{parsed['part1']} {parsed['letter']} {parsed['part2']} - ایران {parsed['region']}"
