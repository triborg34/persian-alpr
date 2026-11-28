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


def test_canonical_and_models() -> None:
    import os
    print("canonical digits + OCR model registry")
    from engine.reader import canonical, normalise_plate

    # regression: the Persian yeh (U+06CC) must survive normalisation. It used to
    # be stripped, which made every plate containing ی unreadable on every model.
    check("persian yeh kept", normalise_plate("۸۱ی۳۲۲۴۴") == "۸۱ی۳۲۲۴۴", normalise_plate("۸۱ی۳۲۲۴۴"))
    check("plate with yeh parses", parse_plate(canonical("۸۱ی۳۲۲۴۴"))["valid"] is True)
    check("hezar digits -> latin", canonical("۸۱ی۳۲۲۴۴") == "81ی32244", canonical("۸۱ی۳۲۲۴۴"))
    check("platrix digits unchanged", canonical("81ی32244") == "81ی32244")
    check("arabic yeh alias accepted", parse_plate(canonical("81ي32244"))["valid"] is True)

    from engine import model_registry

    ids = model_registry.model_ids()
    check("catalog has 3 models", len(ids) == 3, str(ids))
    check("default is platrix", model_registry.DEFAULT_MODEL == "platrix")
    ok, _ = model_registry.available("platrix")
    check("platrix always available", ok)
    ok_h, why_h = model_registry.available("hezar_plate")
    check("hezar availability reported", isinstance(ok_h, bool), f"{ok_h} {why_h[:40]}")
    catalog = model_registry.catalog()
    check("catalog carries availability", all("available" in m and "repo" in m for m in catalog))
    check("catalog reports source", all("source" in m for m in catalog))
    check("hezar source is local or hub",
          model_registry.source_of("hezar_plate") in ("local", "hub"),
          model_registry.source_of("hezar_plate"))
    os.environ["ALPR_OFFLINE"] = "1"
    saved = model_registry.local_path("hezar_plate")
    check("offline mode detected", model_registry.offline_mode() is True)
    if not saved:
        ok_off, why_off = model_registry.available("hezar_plate")
        check("offline blocks unfetched model", ok_off is False, why_off[:40])
    del os.environ["ALPR_OFFLINE"]


def test_freezones() -> None:
    print("free zones (Arvand)")
    from engine.free_zones import zone_for_code, zone_label
    from engine.reader import parse_plate, pretty
    from engine.plate_format import decode_full

    check("arvand codes known", zone_for_code("33", "arvand")["id"] == "arvand")
    check("kish code", zone_for_code("21", "kish")["name"] == "منطقه آزاد کیش")
    check("zone label", "اروند" in zone_label("arvand"))

    # 5-digit serial + zone code, no middle letter
    p = decode_full(parse_plate("4567333", "arvand"), "arvand")
    check("freezone detected", p["plate_type"] == "freezone", p["plate_type"])
    check("freezone valid", p["valid"] is True)
    check("serial split", p["serial"] == "45673", p.get("serial"))
    check("zone province", p["province"] == "منطقه آزاد اروند", p["province"])
    check("usage from zone code", p["usage"] == "شخصی ۱", p["usage"])
    check("temporary transit code 37", decode_full(parse_plate("4567337", "arvand"), "arvand")["usage"] == "گذر موقت")
    check("pretty freezone", "اروند" in pretty(p), pretty(p))

    # without a zone selected a letter-less read must stay incomplete
    check("letterless rejected nationally", parse_plate("4567333", None)["valid"] is False)
    # national plates are unaffected by the zone setting
    n = decode_full(parse_plate("14ق34214", "arvand"), "arvand")
    check("national still national", n["plate_type"] == "national" and n["province"] == "خوزستان", n["province"])


def test_settings() -> None:
    print("settings")
    from backend.settings import SPEC, SettingsStore

    s = SettingsStore()
    numeric = {k: v for k, v in s.defaults().items() if SPEC[k]["type"] != "enum"}
    check("defaults are in range", all(SPEC[k]["min"] <= v <= SPEC[k]["max"] for k, v in numeric.items()))
    enum_keys = [k for k in SPEC if SPEC[k]["type"] == "enum"]
    check("enum default is a valid option",
          all(s.defaults()[k] in SPEC[k]["options"] for k in enum_keys), str(enum_keys))
    check("bad enum falls back to default", s.coerce({"service_zone": "atlantis"})["service_zone"] == "national")
    clamped = s.coerce({"det_conf": 99, "ocr_conf": -5, "max_plates": "7", "use_fallback": "0"})
    check("high value clamped", clamped["det_conf"] == SPEC["det_conf"]["max"], clamped["det_conf"])
    check("low value clamped", clamped["ocr_conf"] == SPEC["ocr_conf"]["min"], clamped["ocr_conf"])
    check("string int coerced", clamped["max_plates"] == 7)
    check("bool coerced", clamped["use_fallback"] == 0)
    check("unknown spec key ignored", set(SPEC).issuperset(clamped))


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
    test_settings()
    test_freezones()
    test_canonical_and_models()
    test_engine()
    print()
    if FAILS:
        print(f"{len(FAILS)} check(s) failed: {FAILS}")
        raise SystemExit(1)
    print("all checks passed")
