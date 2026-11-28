"""Encoding-safe image/file helpers.

Why this exists: OpenCV's `cv2.imwrite()` opens the destination with a narrow
(non-UTF-8) C path on Windows, so writing `..._42د61613_1.jpg` silently fails and
the dashboard then shows a 404 for the snapshot. We therefore (1) never put
non-ASCII characters in a filename and (2) always write through
`cv2.imencode()` + a binary file handle, which is safe on every platform.
"""
from __future__ import annotations

import os
import re
import unicodedata

import cv2
import numpy as np

# Persian plate letters -> short ASCII codes used in filenames.
LETTER_ASCII = {
    "ا": "A", "ب": "B", "پ": "P", "ت": "T", "ث": "S", "ج": "J", "چ": "CH",
    "ح": "HA", "خ": "KH", "د": "D", "ذ": "Z", "ر": "R", "ز": "Z", "ژ": "ZHE",
    "س": "S", "ش": "SH", "ص": "SAD", "ض": "ZAD", "ط": "TA", "ظ": "ZA",
    "ع": "EIN", "غ": "GHN", "ف": "F", "ق": "GH", "ک": "K", "گ": "G",
    "ل": "L", "م": "M", "ن": "N", "و": "V", "ه": "H", "ی": "Y", "ء": "HAMZA",
}
_PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
_LATIN_DIGITS = "0123456789"


def ascii_slug(text: str, maxlen: int = 32) -> str:
    """Turn a plate string into an ASCII-only filename fragment."""
    s = str(text or "")
    out = []
    for ch in s:
        if ch in _PERSIAN_DIGITS:
            out.append(_LATIN_DIGITS[_PERSIAN_DIGITS.index(ch)])
        elif ch.isascii() and (ch.isalnum() or ch in "-_"):
            out.append(ch)
        elif ch in LETTER_ASCII:
            out.append(LETTER_ASCII[ch])
    slug = re.sub(r"[^A-Za-z0-9_-]+", "", "".join(out)) or "plate"
    return slug[:maxlen]


def safe_filename(*parts: str, ext: str = ".jpg") -> str:
    """Build a guaranteed-ASCII, filesystem-safe filename from arbitrary parts."""
    frags = [ascii_slug(p) for p in parts if p is not None and str(p) != ""]
    name = "_".join(frags) or "frame"
    # strip any residual non-ASCII just in case (defence in depth)
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    return name + ext


def imwrite_safe(path: str, img: np.ndarray, quality: int = 85) -> bool:
    """Write a JPEG regardless of platform/path encoding. Returns success."""
    if img is None or getattr(img, "size", 0) == 0:
        return False
    try:
        ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
        if not ok:
            return False
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "wb") as f:
            f.write(buf.tobytes())
        return True
    except Exception:
        return False


def resolve_snapshot(dir_path: str, name: str) -> str | None:
    """Resolve a stored snapshot name to an existing file, tolerating legacy
    Persian-named files created before the ASCII change."""
    safe = os.path.basename(name)
    if not safe:
        return None
    direct = os.path.join(dir_path, safe)
    if os.path.isfile(direct):
        return direct
    # legacy lookup: compare ascii slugs so old rows keep working
    try:
        target = ascii_slug(os.path.splitext(safe)[0])
        for f in os.listdir(dir_path):
            if ascii_slug(os.path.splitext(f)[0]) == target:
                return os.path.join(dir_path, f)
    except Exception:
        pass
    return None
