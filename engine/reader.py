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

from .enhance import reader_input
from .ort_providers import make_session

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
    def __init__(self, model_path: str, labels_path: str, threads: int = 0,
                 provider: str | None = None):
        self.model_path = model_path
        self.sess = make_session(model_path, threads, provider)
        self.in_name = self.sess.get_inputs()[0].name
        with open(labels_path, encoding="utf-8") as f:
            self.labels = json.load(f)

    @property
    def providers(self) -> list:
        return list(self.sess.get_providers())

    def read(self, crop_bgr: np.ndarray, variant: int = 0) -> PlateRead:
        x = reader_input(crop_bgr, variant)
        logits = self.sess.run(None, {self.in_name: x})[0]
        raw, conf = _ctc_greedy(logits[0], self.labels)
        return PlateRead(text=canonical(raw), raw=raw, confidence=conf)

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
# Every character a plate may legally contain. Built from explicit code points
# instead of a hand-typed regex: an earlier version silently dropped the Persian
# yeh (U+06CC) because the typed range contained the Arabic yeh (U+064A) instead,
# which made every plate ending in ی unreadable.
PLATE_LETTERS = "ابپتجچحخدذرزژسشصضطظعغفقکگلمنوهی"
# Letters spelled with several characters, longest first so "الف" wins over "ا".
MULTI_CHAR_LETTERS = ("الف",)
LETTER_ALIASES = "يكى"          # Arabic yeh / kaf / alef-maksura written on some plates
EXTRA = "ءآأئؤ"

_ALLOWED = set(
    "0123456789"
    + PERSIAN_DIGITS
    + PLATE_LETTERS
    + LETTER_ALIASES
    + EXTRA
    + " "
)
_NON_PLATE = re.compile("[^" + re.escape("".join(sorted(_ALLOWED))) + "]")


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


def canonical(text: str) -> str:
    """Storage form of a plate: normalised, Latin digits.

    Models disagree on digit script (Platrix emits 0-9, Hezar emits ۰-۹), so the
    canonical form keeps the database, dedupe, search and watchlists consistent.
    Display always re-renders Persian digits.
    """
    return to_latin_digits(normalise_plate(text))


def parse_plate(text: str, freezone: str | None = None, auto_zone: bool = False) -> dict:
    """Split a compact plate string into Iranian plate fields.

    Two layouts are understood:

    * national   `DD L DDD RR`  -> "14ق34214"
    * free zone  `DDDDD RR`     -> "4567333"  (no letter; zone code decides,
      e.g. Arvand 33/34/35/36/37)

    A letter-less read is a free-zone plate when the operator selected that zone,
    and — with ``auto_zone`` — also when its two-digit code is one a free zone
    publishes, because a read with no letter can never be a national plate. Turn
    ``auto_zone`` off to require the zone to be selected by hand.
    """
    from .free_zones import zone_for_code, zone_of

    s = to_latin_digits(text)
    zone_mode = bool(freezone and freezone != "national")
    # A free-zone serial can be five digits with no zone code read at all; any
    # other layout needs at least the national six characters.
    min_len = 5 if zone_mode else 6
    if len(s) < min_len:
        return {"valid": False, "compact": s, "part1": "", "letter": "", "part2": "", "region": "",
                "plate_type": "unknown"}

    # Layout: 2 digits | letter | 3 digits | 2-digit region
    letter_idx = next((i for i, c in enumerate(s) if not c.isdigit()), -1)
    if letter_idx < 0:
        # No letter: a free-zone plate (5 digits + zone code) or a bad read.
        # With a zone selected, a letter-less serial of 5-7 characters is that
        # zone's plate even when its code is not in the published table (the
        # operators are in the zone, and an Arvand plate stays Arvand): the zone
        # decides the province/city and the «اروند» tag, not the code read.
        region = s[-2:] if len(s) >= 6 else ""
        if region == "00":
            region = ""
        zone = None
        if zone_mode and 5 <= len(s) <= 7:
            zone = zone_for_code(region, freezone) or zone_of(freezone)
        elif auto_zone and 5 <= len(s) <= 7:
            # Nothing was selected, but no national plate lacks its letter: a code
            # a free zone publishes (Arvand 33-37, Kish 21/71/72, …) makes this
            # that zone's plate. Codes no zone claims stay incomplete.
            zone = zone_for_code(region)
        if zone:
            return {
                "valid": True,
                "compact": s,
                "plate_type": "freezone",
                "zone_id": zone["id"],
                "zone_name": zone["name"],
                "part1": "",
                "letter": "",
                "part2": "",
                "serial": s[:5],
                "region": region,
            }
        return {"valid": False, "compact": s, "part1": s[:2], "letter": "", "part2": s[2:5],
                "region": region, "plate_type": "unknown"}

    part1 = s[:letter_idx]
    # Some letters are spelled with more than one character: "الف" (government /
    # protocol plates) is written ا ل ف. Taking a single character put the letter
    # in the wrong place - "23الف23414" parsed as 23 | ا | لف234, which is not a
    # valid plate and displayed the letter outside the number groups.
    letter = ""
    rest = ""
    for multi in MULTI_CHAR_LETTERS:
        if s.startswith(multi, letter_idx):
            letter = multi
            rest = s[letter_idx + len(multi) :]
            break
    if not letter:
        letter = s[letter_idx]
        rest = s[letter_idx + 1 :]
    part2 = rest[:-2] if len(rest) > 2 else rest
    region = rest[-2:] if len(rest) >= 2 else ""
    valid = len(part1) == 2 and len(part2) == 3 and len(region) == 2 and region != "00"
    return {
        "valid": valid,
        "compact": s,
        "plate_type": "national",
        "part1": part1,
        "letter": letter,
        "part2": part2,
        "region": region,
    }


def pretty(parsed: dict) -> str:
    """Human display: '81 و 638 - ایران 13' or '45673 - اروند 33'."""
    if parsed.get("plate_type") == "freezone":
        return f"{parsed.get('serial', '')} - {parsed.get('zone_name', 'منطقه آزاد')} {parsed.get('region', '')}"
    if not parsed.get("part1"):
        return parsed.get("compact", "")
    return f"{parsed['part1']} {parsed['letter']} {parsed['part2']} - ایران {parsed['region']}"
