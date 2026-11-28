"""Smoke tests for the ALPR engine (no server needed).

    python tests/smoke.py
"""
from __future__ import annotations

import glob
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import cv2  # noqa: E402

from engine import ALPREngine, parse_plate  # noqa: E402
from engine.plate_format import decode_full, province_of, usage_of  # noqa: E402
from engine.reader import normalise_plate, to_latin_digits, to_persian_digits  # noqa: E402
from engine.safe_io import ascii_slug, imwrite_safe, resolve_snapshot, safe_filename  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
FAILS: list[str] = []


def check(name: str, cond: bool, extra: str = "") -> None:
    print(f"  [{'ok' if cond else 'FAIL'}] {name} {extra}")
    if not cond:
        FAILS.append(name)


def test_parsing() -> None:
    print("parsing")
    p = parse_plate(normalise_plate("55د63213"))
    check("part1", p["part1"] == "55", p["part1"])
    check("letter", p["letter"] == "د")
    check("part2", p["part2"] == "632")
    check("region", p["region"] == "13")
    check("valid layout", p["valid"] is True)
    check("persian digits normalised", to_latin_digits("۰۱۲۳") == "0123")
    d = decode_full(p)
    check("province lookup", d["province"] == "اصفهان", d["province"])
    check("usage lookup", d["usage"] == "شخصی", d["usage"])
    check("unknown region", province_of("00") == "نامشخص")
    check("taxi usage", usage_of("ت") == "تاکسی")


def test_storage() -> None:
    print("storage / filenames")
    # regression: Persian plate characters in a filename break cv2.imwrite on Windows
    name = safe_filename("2026-01-01_10-00-00", "14ق34214", "cam1", "frame")
    check("filename is pure ASCII", name.isascii(), name)
    check("filename keeps the plate readable", "14GH34214" in name, name)
    check("ascii_slug digits", ascii_slug("81و63813") == "81V63813", ascii_slug("81و63813"))

    import tempfile

    import numpy as np

    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, name)
        check("imwrite_safe writes jpeg", imwrite_safe(p, np.full((40, 120, 3), 200, np.uint8)))
        check("file exists on disk", os.path.isfile(p))
        check("resolve_snapshot finds it", resolve_snapshot(tmp, name) == p)
        check("resolve_snapshot misses cleanly", resolve_snapshot(tmp, "nope.jpg") is None)

    check("persian digits round-trip", to_persian_digits("81V63813").startswith("۸۱"), to_persian_digits("81"))


def test_engine() -> None:
    print("engine")
    eng = ALPREngine(os.path.join(ROOT, "models"))
    paths = sorted(glob.glob(os.path.join(ROOT, "samples", "img-test", "*.jpg")))[:5]
    if not paths:
        print("  (no sample images, skipping inference)")
        return
    found = 0
    for p in paths:
        img = cv2.imread(p)
        dets, ms = eng.process_frame(img)
        for d in dets:
            if d.parsed.get("valid"):
                found += 1
        print(f"    {os.path.basename(p)}: {len(dets)} det, {ms} ms"
              + (f" -> {dets[0].display}" if dets else ""))
        check(f"latency {os.path.basename(p)} < 1000ms", ms < 1000, f"{ms} ms")
    check("at least 80% of samples read a valid plate", found >= 0.8 * len(paths), f"{found}/{len(paths)}")


if __name__ == "__main__":
    test_parsing()
    test_storage()
    test_engine()
    print()
    if FAILS:
        print(f"{len(FAILS)} check(s) failed: {FAILS}")
        raise SystemExit(1)
    print("all checks passed")
