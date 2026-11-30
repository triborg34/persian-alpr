"""Iranian plate reference data loaded from ``models/plate_data.json``.

The file (shipped with the user's models) maps every province to its sub-regions
and region codes, lists the letters legal for each code, and describes the plate
types (private, taxi, government, …) with their badge colours.

Everything here is optional: when the file is missing or malformed the engine
falls back to the static tables in ``engine/plate_format.py``, so a missing data
file can never stop a camera.
"""
from __future__ import annotations

import json
import os
import threading
from typing import Any, Dict, List, Optional

from .reader import to_latin_digits

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

# Canonical spellings: the data file mixes ہ/ه and ا/الف spellings.
_LETTER_FIX = {
    "ھ": "ه", "ہ": "ه", "ة": "ه", "ۀ": "ه",
    "ي": "ی", "ى": "ی", "ئ": "ی",
    "ك": "ک",
    "ا": "الف", "آ": "الف", "أ": "الف", "إ": "الف",
    "ٱ": "الف",
}


# Single-character spellings that must not expand into a word.
_ONE_TO_ONE = {k: v for k, v in _LETTER_FIX.items() if len(v) == 1}
# Whole-letter spellings (and their variants) that stay as they are.
_WORD_LETTERS = {"الف": "الف", "ألف": "الف", "آلف": "الف", "الف ": "الف"}


def canonical_letter(ch: str) -> str:
    """Collapse a letter to one spelling.

    Multi-character letters must not be rebuilt character by character: "الف"
    used to come out as "الفلف" because its first character «ا» expands to
    «الف» and the rest (ل ف) were appended to it. That made government plates
    unknown to the letter table.
    """
    s = (ch or "").replace("\u200c", "").replace("\u200d", "").strip()
    if not s:
        return ""
    if s in _WORD_LETTERS:
        return _WORD_LETTERS[s]
    if s in _LETTER_FIX:
        return _LETTER_FIX[s]
    if len(s) == 1:
        return _LETTER_FIX.get(s, s)
    return "".join(_ONE_TO_ONE.get(c, c) for c in s)


def _data_path() -> str:
    return os.environ.get("ALPR_PLATE_DATA", os.path.join(ROOT, "models", "plate_data.json"))


class PlateData:
    """Indexed view of plate_data.json (built once, then read-only)."""

    def __init__(self, path: str | None = None):
        self.path = path or _data_path()
        self.ok = False
        self.provinces: List[str] = []
        # (region code) -> list of {province, area, letters}
        self.by_code: Dict[str, List[Dict[str, Any]]] = {}
        # letter -> {"id","label","bg","color"}
        self.types: Dict[str, Dict[str, Any]] = {}
        self.type_list: List[Dict[str, Any]] = []
        self._load()

    # ------------------------------------------------------------------ load
    def _load(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return

        self._walk(raw.get("carplates") or {})

        for t in raw.get("carplate_types") or []:
            if not isinstance(t, dict):
                continue
            entry = {
                "id": t.get("id", ""),
                "label": t.get("type", ""),
                "bg": t.get("bg", ""),
                "color": t.get("color", ""),
                "letters": [canonical_letter(x) for x in (t.get("letters") or [])],
            }
            self.type_list.append(entry)
            for letter in entry["letters"]:
                if letter and letter not in self.types:
                    self.types[letter] = entry
        self.ok = bool(self.by_code)

    def _walk(self, node: Dict[str, Any], province: str = "", area: str = "") -> None:
        """Walk ``province -> [group] -> area -> {code: [letters]}`` at any depth.

        The top-level key is the province, the deepest non-leaf key is the area
        (e.g. ``تهران - مناطق شمال``), and a node whose values are all lists is
        the code table.
        """
        for key, value in node.items():
            if not isinstance(value, dict):
                continue
            if value and all(isinstance(v, list) for v in value.values()):
                prov = province or key
                area_name = key if province else ""
                if prov not in self.provinces:
                    self.provinces.append(prov)
                for code, letters in value.items():
                    code = to_latin_digits(str(code)).zfill(2)
                    bucket = self.by_code.setdefault(code, [])
                    if any(e["province"] == prov and e["area"] == area_name for e in bucket):
                        continue
                    bucket.append(
                        {
                            "province": prov,
                            "area": area_name,
                            "letters": [canonical_letter(x) for x in (letters or [])],
                        }
                    )
            else:
                self._walk(value, province or key, key if province else area)

    # ----------------------------------------------------------------- query
    def lookup(self, region: str, letter: str = "") -> Optional[Dict[str, Any]]:
        """Best match for a region code (+ letter) -> province, area, letters."""
        code = to_latin_digits(str(region or "")).zfill(2) if region else ""
        entries = self.by_code.get(code)
        if not entries:
            return None
        if letter:
            pref = [e for e in entries if letter in e["letters"]]
            if pref:
                entries = pref
        # Prefer the most specific entry (one that lists explicit letters).
        entries = sorted(entries, key=lambda e: -len(e["letters"]))
        return entries[0] if entries else None

    def type_of(self, letter: str) -> Optional[Dict[str, Any]]:
        return self.types.get(letter or "")

    def info(self) -> Dict[str, Any]:
        return {
            "available": self.ok,
            "path": self.path,
            "provinces": len(self.provinces),
            "region_codes": len(self.by_code),
            "plate_types": [{"id": t["id"], "label": t["label"], "bg": t["bg"], "color": t["color"]} for t in self.type_list],
        }


_LOCK = threading.Lock()
_DATA: PlateData | None = None


def data() -> PlateData:
    """Process-wide lazy singleton."""
    global _DATA
    if _DATA is None:
        with _LOCK:
            if _DATA is None:
                _DATA = PlateData()
    return _DATA


def reload() -> PlateData:
    global _DATA
    with _LOCK:
        _DATA = PlateData()
    return _DATA
