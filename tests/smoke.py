"""Smoke tests for the ALPR engine (no server needed).

    python tests/smoke.py
"""
from __future__ import annotations

import glob
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import cv2  # noqa: E402

from engine import ALPREngine, parse_plate, pretty  # noqa: E402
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
    check("usage lookup", d["usage"] in ("شخصی", "خودروهای شخصی"), d["usage"])

    # "الف" is a three-character letter: taken as a single character it landed in
    # the wrong place ("23الف23414" -> 23 | ا | لف234) and the plate was invalid.
    al = decode_full(parse_plate("23الف23414"))
    check("multi-char letter keeps its place", al["valid"] is True, str(al.get("compact")))
    check("multi-char letter parsed whole", al["letter"] == "الف", al.get("letter"))
    check("groups around multi-char letter", (al["part1"], al["part2"], al["region"]) == ("23", "234", "14"),
          f"{al.get('part1')}/{al.get('part2')}/{al.get('region')}")
    check("multi-char letter formatted in the middle", pretty(al).startswith("23 الف 234"),
          pretty(al))
    # «الف» now resolves through plate_data.json (خودروهای دولتی); the static
    # table says تشریفات / دولتی. Either label means a government plate.
    check("multi-char letter resolves its usage",
          al["usage"] in ("تشریفات / دولتی", "خودروهای دولتی"), al.get("usage"))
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
    import numpy as np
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
    check("catalog has 5 models", len(ids) == 5, str(ids))
    check("chars_v26 is catalogued", "chars_v26" in ids, str(ids))
    check("chars .pt reader is catalogued", "chars_v26_pt" in ids, str(ids))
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

    # ------------------------------------------------------------------ detectors
    det_ids = model_registry.detector_ids()
    check("three plate detectors", len(det_ids) == 3, str(det_ids))
    check("torch .pt detector is catalogued", "yolo11_plate_pt" in det_ids, str(det_ids))
    check("default detector is platrix yolo8", model_registry.DEFAULT_DETECTOR == "platrix_yolo8")
    check("detector catalog has entries", len(model_registry.detector_catalog()) == 3)
    check("detector catalog reports availability",
          all("available" in m for m in model_registry.detector_catalog()))
    p_prim, p_fb = model_registry.detector_paths("platrix_yolo8")
    check("platrix detector keeps its fallback", p_prim.endswith("plate_yolo.onnx") and p_fb is not None,
          f"{p_prim} / {p_fb}")
    y_prim, y_fb = model_registry.detector_paths("yolo11_plate")
    check("yolo11 detector has no fallback", y_prim.endswith("plate_det_model.onnx") and y_fb is None,
          f"{y_prim} / {y_fb}")

    # ------------------------------------------------------- user-supplied models
    if model_registry.packed("chars_v26"):
        ok_c, why_c = model_registry.available("chars_v26")
        check("chars_v26 available with labels", ok_c, why_c)
        import json as _json

        labels = _json.load(open(os.path.join(ROOT, "models", "chars_v26.labels.json"), encoding="utf-8"))
        check("chars_v26 has 39 classes", len(labels) == 39, str(len(labels)))
        check("chars_v26 digit classes", labels[:10] == list("0123456789"))
        check("chars_v26 yeh is last", labels[38] == "ی", labels[38])
        check("chars_v26 ZWNJ heh maps to heh", labels[31] == labels[32] == "ه")

        # The reader only works on letterboxed crops (stretching the crop or
        # feeding a whole frame are both wrong); this guards that regression.
        from engine.chars_reader import CharsPlateReader, letterbox
        from engine.detector import PlateDetector

        lb = letterbox(np.zeros((40, 200, 3), np.uint8), 416)
        check("letterbox keeps aspect (pad to square)", lb.shape == (416, 416, 3), str(lb.shape))
        check("letterbox pads, does not stretch",
              bool((lb[0, :, :] == 114).all() and (lb[415, :, :] == 114).all()))

        if os.path.exists(os.path.join(ROOT, "models", "plate_yolo.onnx")):
            reader = CharsPlateReader(os.path.join(ROOT, "models", "chars_best_v26.onnx"),
                                      os.path.join(ROOT, "models", "chars_v26.labels.json"))
            det = PlateDetector(os.path.join(ROOT, "models", "plate_yolo.onnx"),
                                os.path.join(ROOT, "models", "plate_yolo_fallback.onnx"))
            hits = 0
            names = []
            for p in sorted(glob.glob(os.path.join(ROOT, "samples", "img-test", "*.jpg")))[:10]:
                img = cv2.imread(p)
                boxes = det.detect(img, 0.35)
                if not boxes:
                    names.append(os.path.basename(p) + ":nobox")
                    continue
                read = reader.read_best(boxes[0].crop(img), 0.45)
                okp = parse_plate(read.text)["valid"]
                hits += bool(okp)
                names.append(f"{os.path.basename(p)}:{read.text}")
            check("chars_v26 reads >=90% of samples as valid plates", hits >= 9, f"{hits}/10 {' '.join(names)}")
    else:
        print("  (chars_best_v26.onnx not present, skipping)")


def test_plate_data() -> None:
    print("plate_data.json reference data")
    from engine import province_data

    d = province_data.data()
    if not d.ok:
        print("  (models/plate_data.json not present, skipping)")
        return
    check("31 provinces", len(d.provinces) == 31, str(len(d.provinces)))
    check("region codes indexed", len(d.by_code) >= 90, str(len(d.by_code)))
    check("tehran 44 resolves", (d.lookup("44") or {}).get("province") == "تهران", str(d.lookup("44")))
    check("isphahan 13 resolves", (d.lookup("13") or {}).get("province") == "اصفهان", str(d.lookup("13")))
    hit = d.lookup("43", "د") or {}
    check("letter filtering picks a sub-region", bool(hit.get("area")), str(hit))
    check("plate types loaded", len(d.type_list) >= 5, str(len(d.type_list)))
    t = d.type_of("د") or {}
    check("private plate type found", t.get("id") == "shakhsi", str(t.get("id")))
    check("plate type carries colours", bool(t.get("bg") and t.get("color")), str(t))

    plain = parse_plate("84د95343")
    check("plain parse has no area", "area" not in plain, str(plain.keys()))
    full = decode_full(parse_plate("84د95343"))
    check("decode_full adds area", bool(full.get("area")), full.get("area"))
    check("decode_full adds usage", bool(full.get("usage")), full.get("usage"))
    check("decode_full adds plate colours", bool(full.get("plate_bg")), str(full.get("plate_bg")))

    # multi-character letter: rebuilding «الف» character by character produced
    # «الفلف» (its first character «ا» expands to «الف»), which made government
    # plates unknown to the letter table and to the picker labels.
    check("word letter stays whole", province_data.canonical_letter("الف") == "الف",
          province_data.canonical_letter("الف"))
    check("single alef still expands", province_data.canonical_letter("ا") == "الف",
          province_data.canonical_letter("ا"))
    check("government type resolves", (d.type_of("الف") or {}).get("label") == "خودروهای دولتی",
          str((d.type_of("الف") or {}).get("label")))

    # the plate picker feed: every plate letter with its vehicle class, and the
    # bare «ا» left out because «الف» covers it
    from engine.reader import PLATE_LETTERS as _LETTERS

    letters = ["الف"] + [ch for ch in _LETTERS if ch and ch != "ا"]
    check("picker has 31 letters", len(letters) == 31, str(len(letters)))
    check("picker has no duplicate alef", "ا" not in letters)
    labelled = [ch for ch in letters if (d.type_of(ch) or {}).get("label")]
    check("most letters carry a class label", len(labelled) >= 20, f"{len(labelled)} labelled")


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
    check("zone province", p["province"] == "خوزستان", p["province"])
    check("zone city", p.get("area") == "اهواز", p.get("area"))
    check("zone name kept", p.get("zone_name") == "منطقه آزاد اروند", p.get("zone_name"))
    check("usage from zone code", p["usage"] == "شخصی ۱", p["usage"])
    check("temporary transit code 37", decode_full(parse_plate("4567337", "arvand"), "arvand")["usage"] == "گذر موقت")
    check("pretty freezone", "اروند" in pretty(p), pretty(p))

    # a two-line crop is cut in half; the halves overlap so a glyph on the cut survives
    import numpy as np

    from engine.pipeline import split_plate_lines, TWO_LINE_MAX_ASPECT

    strip = np.zeros((40, 200, 3), dtype=np.uint8)
    strip[:20] = 255
    top, bottom = split_plate_lines(strip)
    check("two-line split halves", top.shape[1] == 200 and bottom.shape[1] == 200)
    check("two-line split sees both lines", int(top.mean()) > 200 > int(bottom.mean()))
    check("two-line split overlaps", top.shape[0] + bottom.shape[0] > strip.shape[0])
    check("single-line aspect not split", 4.5 > TWO_LINE_MAX_ASPECT)

    # without a zone selected a letter-less read must stay incomplete
    check("letterless rejected nationally", parse_plate("4567333", None)["valid"] is False)
    # national plates are unaffected by the zone setting
    n = decode_full(parse_plate("14ق34214", "arvand"), "arvand")
    check("national still national", n["plate_type"] == "national" and n["province"] == "خوزستان", n["province"])

    # A detected Arvand plate is always خوزستان / اهواز and tagged «اروند» in the
    # vehicle column (the operator files the zone, not car/bus/truck).
    for text, why in (("7759333", "letter-less"), ("77ع59333", "stray letter"),
                      ("4567399", "code outside the published table"), ("45673", "serial only")):
        z = decode_full(parse_plate(text, "arvand"), "arvand")
        check(f"arvand {why}: freezone", z.get("plate_type") == "freezone", z.get("plate_type"))
        check(f"arvand {why}: خوزستان/اهواز", z.get("province") == "خوزستان" and z.get("area") == "اهواز",
              f"{z.get('province')}/{z.get('area')}")
        check(f"arvand {why}: vehicle اروند", z.get("vehicle") == "اروند", z.get("vehicle"))
    k = decode_full(parse_plate("4567321", "kish"), "kish")
    check("kish tagged کیش", k.get("vehicle") == "کیش" and k.get("province") == "هرمزگان",
          f"{k.get('vehicle')}/{k.get('province')}")
    check("national plate gets no zone tag", n.get("vehicle") is None, n.get("vehicle"))

    # Automatic detection, with no zone selected: a letter-less read whose code a
    # free zone publishes (2316336 -> 36 = Arvand) is that zone's plate; a code no
    # zone claims stays incomplete.
    a = decode_full(parse_plate("2316336", None, True), None)
    check("auto zone: letterless code 36 is Arvand", a.get("plate_type") == "freezone", a.get("plate_type"))
    check("auto zone: filed خوزستان/اهواز", a.get("province") == "خوزستان" and a.get("area") == "اهواز",
          f"{a.get('province')}/{a.get('area')}")
    check("auto zone: tagged اروند", a.get("vehicle") == "اروند", a.get("vehicle"))
    check("auto zone off keeps it incomplete",
          parse_plate("2316336", None, False)["valid"] is False)
    check("auto zone leaves an unknown code incomplete",
          parse_plate("2316313", None, True)["valid"] is False)
    check("auto zone leaves a national plate national",
          decode_full(parse_plate("42د61613", None, True), None)["plate_type"] == "national")


def test_freezone_image() -> None:
    """The two-line Arvand sample reads its serial, whichever detector crops it.

    plate_det_model kept one pixel of the plate's black frame that plate_yolo
    dropped, the CRNN read that edge as a letter/digit and the whole-crop read
    came out 77ع59333 / 77593331. Both detectors must give 7759333 now.
    """
    print("free zone image (two-line crop)")
    path = os.path.join(ROOT, "samples", "freezone", "arvand-sample.jpg")
    if not os.path.exists(path) or not os.path.exists(os.path.join(ROOT, "models", "chars_best_v26.onnx")):
        print("  (sample or chars_v26 model missing, skipping)")
        return
    from engine import model_registry

    img = cv2.imread(path)
    for det in (model_registry.DEFAULT_DETECTOR, "yolo11_plate"):
        if not model_registry.detector_available(det)[0]:
            print(f"  ({det} not present, skipping)")
            continue
        eng = ALPREngine(os.path.join(ROOT, "models"), det_model=det)
        if not eng.set_ocr_model("chars_v26"):
            print("  (chars_v26 not loadable, skipping)")
            return
        dets, ms = eng.process_frame(img, freezone="arvand")
        text = dets[0].plate if dets else ""
        check(f"{det}: two-line arvand reads 7759333", text == "7759333", text or "no detection")
        if dets:
            d = dets[0]
            check(f"{det}: arvand classified", d.parsed.get("plate_type") == "freezone", d.parsed.get("plate_type"))
            check(f"{det}: arvand in خوزستان/اهواز", d.parsed.get("province") == "خوزستان" and d.parsed.get("area") == "اهواز",
                  f"{d.parsed.get('province')}/{d.parsed.get('area')}")
        check(f"{det}: two-line read stays fast", ms < 1500, f"{ms} ms")

    # A national plate must not be rewritten while a zone is selected: its strip is
    # ~4.5:1, so it is never cut in half and never loses its letter.
    nat = os.path.join(ROOT, "samples", "img-test", "sample-01.jpg")
    if os.path.exists(nat):
        eng = ALPREngine(os.path.join(ROOT, "models"))
        eng.set_ocr_model("chars_v26")
        dets, _ = eng.process_frame(cv2.imread(nat), freezone="arvand")
        text = dets[0].plate if dets else ""
        check("national plate untouched in zone mode", text == "42د61613", text or "no detection")
        if dets:
            check("national type kept in zone mode", dets[0].parsed.get("plate_type") == "national",
                  dets[0].parsed.get("plate_type"))


def test_tracker() -> None:
    print("tracker + multi-frame voting")
    from engine.tracker import PlateTracker, Track

    # A blur-biased pass: two sharp reads, then the same wrong read three times.
    # Sharpness is the crop's Laplacian variance, which is what the pipeline
    # supplies; blur drops it by roughly 6x on the reference frames.
    t = Track(track_id=1, box=(0, 0, 10, 10))
    t.add("42د61613", 0.99, 5322.0)
    t.add("42د61613", 0.98, 5300.0)
    for _ in range(3):
        t.add("42د24936", 0.62, 907.0)
    check("confidence beats majority (blur bias)", t.winner == "42د61613", str(t.winner))
    check("votes count the winning text only", t.votes_for_winner == 2, str(t.votes_for_winner))

    from types import SimpleNamespace as NS

    tracker = PlateTracker()
    a = NS(bbox=(100, 100, 200, 140), plate="11ب11111", ocr_conf=0.8, text="11ب11111")
    tracker.update([a])
    b = NS(bbox=(104, 102, 204, 142), plate="11ب11111", ocr_conf=0.9, text="11ب11111")
    tracker.update([b])
    check("track id is stable across frames", a.track_id == b.track_id == 1, f"{a.track_id}/{b.track_id}")
    check("votes accumulate", b.votes == 2, str(b.votes))

    c = NS(bbox=(600, 400, 700, 440), plate="22ج22222", ocr_conf=0.7, text="22ج22222")
    tracker.update([c])
    check("a distant plate gets its own track", c.track_id == 2, str(c.track_id))

    # A better read on a later frame must replace the reported plate.
    d = NS(bbox=(104, 102, 204, 142), plate="11ب11111", ocr_conf=0.32, text="11ب11111", raw_plate="11ب11111")
    tracker.update([d])
    check("winner survives a worse frame", d.plate == "11ب11111", str(d.plate))
    tracker.reset()
    check("reset clears tracks", tracker.tracks == [])


def test_vehicle_gate() -> None:
    print("vehicle gate")
    from engine import model_registry

    path = model_registry.vehicle_path()
    if not path:
        print("  (yolov8n_vehicles.onnx not present, skipping)")
        return
    check("vehicle model catalogued", len(model_registry.vehicle_catalog()) == 1)
    check("vehicle model available", model_registry.vehicle_catalog()[0]["available"] is True)
    from engine.vehicle_gate import COCO_VEHICLES, VehicleGate

    check("only car/bus/truck are kept", sorted(COCO_VEHICLES) == [2, 5, 7], str(COCO_VEHICLES))
    gate = VehicleGate(path)
    found = 0
    for p in sorted(glob.glob(os.path.join(ROOT, "samples", "img-test", "*.jpg"))):
        veh = gate.detect(cv2.imread(p), 0.35)
        found += bool(veh)
        for v in veh:
            check(f"vehicle label from {os.path.basename(p)}", v.label in COCO_VEHICLES.values(), v.label)
    check("gate finds vehicles in some frames", found >= 3, f"{found}/10")


def test_settings() -> None:
    print("settings")
    from backend.settings import SPEC, SettingsStore

    s = SettingsStore()
    # only numbers are bounded: text settings (relay address, alarm path) have a
    # length cap instead, and bools are 0/1
    numeric = {k: v for k, v in s.defaults().items() if SPEC[k]["type"] in ("int", "float")}
    check("defaults are in range", all(SPEC[k]["min"] <= v <= SPEC[k]["max"] for k, v in numeric.items()))
    bool_keys = [k for k in SPEC if SPEC[k]["type"] == "bool"]
    check("bool defaults are 0 or 1", all(s.defaults()[k] in (0, 1) for k in bool_keys), str(bool_keys))
    text_keys = [k for k in SPEC if SPEC[k]["type"] == "str"]
    check("text defaults are strings", all(isinstance(s.defaults()[k], str) for k in text_keys), str(text_keys))
    check("text is trimmed", s.coerce({"relay_ip": " 10.0.0.5 "})["relay_ip"] == "10.0.0.5")
    check("long text is capped",
          len(s.coerce({"relay_user": "x" * 500})["relay_user"]) <= SPEC["relay_user"]["maxlen"])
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


def test_auth() -> None:
    print("users + login tokens")
    import tempfile

    from backend import db as _db

    saved_path = _db.DB_PATH
    _db.use_path(tempfile.mktemp(suffix=".db"))
    try:
        from backend import auth

        check("no users on a fresh install", auth.user_count() == 0)
        admin = auth.create_user("admin", "admin12345", "admin", "مدیر")
        check("admin created", admin["role"] == "admin" and auth.user_count() == 1)
        check("password is not stored in clear",
              "admin12345" not in str(_db.one("SELECT pass_hash FROM users")), "hash only")
        check("login ok", bool(auth.authenticate("admin", "admin12345")))
        check("wrong password rejected", auth.authenticate("admin", "nope") is None)
        check("unknown user rejected", auth.authenticate("ghost", "admin12345") is None)
        check("case-insensitive username", bool(auth.authenticate("ADMIN", "admin12345")))

        # token round trip, tamper and expiry
        token = auth.make_token(admin)
        check("token decodes", (auth.decode_token(token) or {}).get("sub") == "admin")
        check("token maps to the user", (auth.user_from_token(token) or {}).get("username") == "admin")
        head, body, sig = token.split(".")
        check("tampered token rejected", auth.decode_token(f"{head}.{body}.{sig[:-2]}xx") is None)
        check("expired token rejected", auth.decode_token(auth.make_token(admin, ttl=-10)) is None)
        short = auth.make_token(admin, ttl=-1)
        check("expired token does not resolve", auth.user_from_token(short) is None)

        # a password change voids every token handed out before it
        auth.set_password(admin["id"], "n3wPassword!")
        check("old token dead after password change", auth.user_from_token(token) is None)
        check("old password no longer works", auth.authenticate("admin", "admin12345") is None)
        check("new password works", bool(auth.authenticate("admin", "n3wPassword!")))

        # roles and deactivation
        op = auth.create_user("reza", "rezapass123", "operator", "رضا")
        check("operator role stored", op["role"] == "operator")
        op_token = auth.make_token(op)
        check("operator token works", auth.user_from_token(op_token) is not None)
        auth.update_user(op["id"], active=False)
        check("deactivated user cannot log in", auth.authenticate("reza", "rezapass123") is None)
        check("deactivated user token is dead", auth.user_from_token(op_token) is None)
        auth.update_user(op["id"], active=True)

        # the last admin cannot lock the system out
        for fn, why in (
            (lambda: auth.update_user(admin["id"], role="operator"), "demote the only admin"),
            (lambda: auth.delete_user(admin["id"]), "delete the only admin"),
        ):
            try:
                fn()
                check(f"refuses to {why}", False, "it went through")
            except ValueError:
                check(f"refuses to {why}", True)
        auth.create_user("second", "second12345", "admin", "مدیر دوم")
        check("two admins can exist", auth._admin_count() == 2)

        # validation
        for bad, why in (
            (lambda: auth.create_user("x", "longpassword"), "short username"),
            (lambda: auth.create_user("ok_name", "short"), "short password"),
            (lambda: auth.create_user("admin", "admin12345"), "duplicate username"),
            (lambda: auth.create_user("bad name!", "longpassword"), "username with a space"),
        ):
            try:
                bad()
                check(f"rejects {why}", False, "it went through")
            except ValueError:
                check(f"rejects {why}", True)
        check("role labels in Persian", auth.ROLE_LABELS["admin"] == "مدیر")
        check("hash format carries its cost", _db.one("SELECT pass_hash AS h FROM users")["h"].startswith("scrypt$"))
    finally:
        _db.use_path(saved_path)


def test_roles_and_remember() -> None:
    print("roles: what an operator may reach")
    from backend import auth
    from backend.main import _needs_admin

    class Req:
        def __init__(self, path, method="GET"):
            self.url = type("U", (), {"path": path})()
            self.method = method

    # an operator is a viewer: dashboard, live, gallery, history
    for path in ("/api/stats", "/api/detections", "/api/frames", "/api/plate_data",
                 "/api/detections/pdf", "/api/preview/1", "/api/cameras"):
        check(f"operator may read {path}", not _needs_admin(Req(path)), path)
    # ... and nothing that configures the site
    for path in ("/api/settings", "/api/users", "/api/watchlist", "/api/backup",
                 "/api/recognize", "/api/recognize/annotated"):
        check(f"operator blocked on {path}", _needs_admin(Req(path)), path)
    check("operator may not start a camera", _needs_admin(Req("/api/cameras/1/start", "POST")))
    check("operator may not stop a camera", _needs_admin(Req("/api/cameras/1/stop", "POST")))
    check("operator may not reset settings", _needs_admin(Req("/api/settings/reset", "POST")))

    # «مرا به خاطر بسپار» is a longer token, nothing else
    check("remember lasts longer than a normal session", auth.REMEMBER_TTL > auth.TOKEN_TTL)
    long = auth.make_token({"id": 1, "username": "u", "role": "operator"}, auth.REMEMBER_TTL)
    short = auth.make_token({"id": 1, "username": "u", "role": "operator"}, auth.TOKEN_TTL)
    check("remember token lives ~30 days",
          (auth.decode_token(long)["exp"] - auth.decode_token(long)["iat"]) >= 20 * 24 * 3600)
    check("normal token stays short",
          (auth.decode_token(short)["exp"] - auth.decode_token(short)["iat"]) <= 12 * 3600)


def test_rich_detection_columns() -> None:
    print("rich detection columns (area / vehicle / votes)")
    import tempfile
    import numpy as np

    from backend import db as _db

    saved_path = _db.DB_PATH
    _db.use_path(tempfile.mktemp(suffix=".db"))
    try:
        from backend import cameras

        cols = [r[1] for r in _db.connect().execute("PRAGMA table_info(detections)")]
        for col in ("area", "vehicle", "votes", "track_id", "plate_color"):
            check(f"detections has {col}", col in cols, str(cols))

        from engine.pipeline import PlateDetection
        from engine.plate_format import decode_full
        from engine.reader import parse_plate

        parsed = decode_full(parse_plate("84د95343"))
        det = PlateDetection(
            plate="84د95343", display="84 د 953 - 43", parsed=parsed, det_conf=0.9, ocr_conf=0.95,
            bbox=(10, 10, 200, 60), crop=np.full((50, 190, 3), 200, np.uint8),
            text="84د95343", vehicle="truck", votes=3, track_id=11,
        )
        shim = type("S", (), {"sid": 1, "cam": {"name": "gate-1", "direction": "entry"}})()
        cameras.CameraWorker._store(shim, det, 123.4, np.full((120, 320, 3), 180, np.uint8), {"save_frames": 0})
        row = _db.one("SELECT * FROM detections ORDER BY id DESC LIMIT 1")
        check("stored area", row["area"] == parsed["area"], str(row["area"]))
        check("stored usage", bool(row["usage"]), str(row["usage"]))
        check("stored vehicle", row["vehicle"] == "truck", str(row["vehicle"]))
        check("stored votes", row["votes"] == 3, str(row["votes"]))
        check("stored track id", row["track_id"] == 11, str(row["track_id"]))
        check("stored plate colour", row["plate_color"] == parsed["plate_bg"], str(row["plate_color"]))
    finally:
        _db.use_path(saved_path)


def test_region() -> None:
    print("per-camera region of interest")
    from engine import region as R

    tri = R.normalise([[0.1, 0.1], [0.9, 0.1], [0.9, 0.9]])
    check("polygon accepted", tri is not None and len(tri) == 3, str(tri))
    check("two points rejected", R.normalise([[0.1, 0.1], [0.9, 0.9]]) is None)
    check("degenerate line rejected", R.normalise([[0.1, 0.1], [0.2, 0.2], [0.3, 0.3]]) is None)
    check("coords clamped to 0..1", R.normalise([[-3, 0.5], [2, 0.5], [0.5, 5]])[0][0] == 0.0)
    check("json round-trip", R.from_json(R.to_json(tri)) == tri, str(R.to_json(tri)))
    check("empty means whole frame", R.normalise([]) is None and R.normalise(None) is None)

    left = [[0.0, 0.0], [0.5, 0.0], [0.5, 1.0], [0.0, 1.0]]
    right = [[0.75, 0.0], [1.0, 0.0], [1.0, 1.0], [0.75, 1.0]]

    class Box:
        def __init__(self, x1, y1, x2, y2):
            self.x1, self.y1, self.x2, self.y2 = x1, y1, x2, y2

    plate = Box(150, 153, 442, 216)
    check("box inside region kept", len(R.filter_boxes([plate], left, 640, 480)) == 1)
    check("box outside region dropped", R.filter_boxes([plate], right, 640, 480) == [])
    check("no region keeps everything", len(R.filter_boxes([plate], None, 640, 480)) == 1)

    cli_pts = [[0.1, 0.2], [0.6, 0.2], [0.6, 0.9]]
    check("cli form parses", R.parse_cli("0.1,0.2 0.6,0.2 0.6,0.9") == R.normalise(cli_pts),
          str(R.parse_cli("0.1,0.2 0.6,0.2 0.6,0.9")))
    check("cli json form parses", R.parse_cli("[[0.1,0.2],[0.6,0.2],[0.6,0.9]]") == R.normalise(cli_pts))
    check("bad cli form rejected", R.parse_cli("0.1,0.2 0.6") is None)
    check("area reported", abs(R.polygon_area(tri) - 0.32) < 1e-6, str(R.polygon_area(tri)))

    # endpoint behaviour: a frame whose only plate is outside the region reports nothing
    import glob

    engine = ALPREngine(os.path.join(ROOT, "models"))
    samples = sorted(glob.glob(os.path.join(ROOT, "samples", "img-test", "*.jpg")))
    if samples:
        img = cv2.imread(samples[6])
        full, _ = engine.process_frame(img, det_conf=0.30, ocr_conf=0.45, min_plate_px=0)
        empty, _ = engine.process_frame(img, det_conf=0.30, ocr_conf=0.45, min_plate_px=0, region=right)
        if full:
            check("region can suppress a real plate", len(empty) == 0, f"{len(empty)} kept")


def test_report_filters() -> None:
    print("report filters (area + date/time window)")
    import tempfile

    from backend import db as _db

    saved_path = _db.DB_PATH
    _db.use_path(tempfile.mktemp(suffix=".db"))
    try:
        _db.connect()
        for ts, plate, prov, area in [
            ("2026-01-30T08:15:00", "81ی32244", "تهران", "تهران"),
            ("2026-01-30T19:45:00", "23الف23414", "خوزستان", "اهواز"),
            ("2026-01-31T09:10:00", "39س28113", "خوزستان", "آبادان"),
            ("2026-01-31T22:05:00", "52ه44713", "اصفهان", "اصفهان"),
        ]:
            _db.add_detection({"ts": ts, "plate": plate, "plate_display": plate,
                               "province": prov, "area": area, "det_conf": 0.9, "ocr_conf": 0.9})

        def n(**kw):
            return len(_db.query_detections(**kw))

        check("all rows", n() == 4, str(n()))
        check("province filter", n(province="خوزستان") == 2, str(n(province="خوزستان")))
        check("city filter", n(area="اهواز") == 1, str(n(area="اهواز")))
        check("province + city", n(province="خوزستان", area="آبادان") == 1)
        check("day-only from/to", n(date_from="2026-01-30", date_to="2026-01-30") == 2,
              str(n(date_from="2026-01-30", date_to="2026-01-30")))
        check("time window narrows it", n(date_from="2026-01-30T19:00", date_to="2026-01-30T20:00") == 1,
              str(n(date_from="2026-01-30T19:00", date_to="2026-01-30T20:00")))
        check("time window excludes", n(date_from="2026-01-30T21:00", date_to="2026-01-30T23:00") == 0)
        check("province + time", n(province="خوزستان", date_from="2026-01-31T00:00",
                                   date_to="2026-01-31T23:59") == 1)
    finally:
        _db.use_path(saved_path)


def test_people() -> None:
    print("watchlist people (name / family / vehicle / access)")
    import tempfile

    from backend import db as _db

    saved_path = _db.DB_PATH
    _db.use_path(tempfile.mktemp(suffix=".db"))
    try:
        _db.connect()
        cols = [r[1] for r in _db.connect().execute("PRAGMA table_info(watchlist)")]
        for col in ("first_name", "family", "vehicle"):
            check(f"watchlist has {col}", col in cols, str(cols))

        _db.add_watch("84د95343", list_type="whitelist", first_name="علی", family="رضایی",
                      vehicle="سواری", note="پرسنل")
        row = _db.watch_for("84د95343")
        check("person stored by plate", row is not None)
        check("first name kept", row["first_name"] == "علی", str(row["first_name"]))
        check("family kept", row["family"] == "رضایی", str(row["family"]))
        check("vehicle kept", row["vehicle"] == "سواری", str(row["vehicle"]))
        check("access stored", row["list_type"] == "whitelist", str(row["list_type"]))
        check("full name derived", row["name"] == "علی رضایی", str(row["name"]))
        check("watch_map keyed by plate", "84د95343" in _db.watch_map())

        from backend.main import _person_of

        person = _person_of(row)
        check("person payload has parts", person["first_name"] == "علی" and person["family"] == "رضایی")
        check("person payload has vehicle", person["vehicle"] == "سواری")
        check("person payload has access", person["list_type"] == "whitelist")
        check("unknown plate has no person", _person_of(None) is None)

        # a blacklisted plate must resolve the same way but flagged
        _db.add_watch("52ه44713", list_type="blacklist", first_name="رضا", family="کریمی")
        check("blacklist person resolved", _db.watch_for("52ه44713")["list_type"] == "blacklist")
        check("blacklist counted by match_watch", _db.match_watch("52ه44713") == "blacklist")
    finally:
        _db.use_path(saved_path)

def test_jalali() -> None:
    print("jalali dates (pdf header)")
    from datetime import date, datetime

    from engine import jalali as J

    anchors = [
        ((2024, 3, 20), (1403, 1, 1)),
        ((2025, 3, 21), (1404, 1, 1)),
        ((2026, 3, 21), (1405, 1, 1)),
        ((1979, 2, 11), (1357, 11, 22)),
        # 22 Bahman 1404 — the Dey/Bahman branch that used to read the leap flag
        # of the previous year and came out a day late.
        ((2026, 2, 11), (1404, 11, 22)),
    ]
    for g, j in anchors:
        check(f"to_jalali {g}", J.to_jalali(*g) == j, str(J.to_jalali(*g)))
        check(f"from_jalali {j}", J.from_jalali(*j) == g, str(J.from_jalali(*j)))

    bad = 0
    d = date(1990, 1, 1)
    while d < date(2030, 1, 1):
        jy, jm, jd = J.to_jalali(d.year, d.month, d.day)
        if J.from_jalali(jy, jm, jd) != (d.year, d.month, d.day) or not (1 <= jm <= 12 and 1 <= jd <= 31):
            bad += 1
        d = date.fromordinal(d.toordinal() + 1)
    check("jalali round-trips over 40 years", bad == 0, f"{bad} failures")
    check("persian date format", J.format_date(datetime(2026, 11, 30, 8, 5)) == "۱۴۰۵/۰۹/۰۹",
          J.format_date(datetime(2026, 11, 30, 8, 5)))
    check("persian weekday line", "آذر" in J.format_long(datetime(2026, 11, 30)),
          J.format_long(datetime(2026, 11, 30)))


def test_pdf_report() -> None:
    print("pdf report")
    import re

    from engine.pdf_report import COLUMNS, MARGIN, PAGE_W, build_pages, build_pdf

    width = sum(w for _, _, w in COLUMNS)
    check("pdf columns fit the page", width <= PAGE_W - 2 * MARGIN, f"{width} vs {PAGE_W - 2 * MARGIN}")

    def row(i: int) -> dict:
        return {
            "ts": "2026-11-30 08:%02d:00" % (i % 60), "camera_name": "دوربین ورودی",
            "plate": "84د95343", "part1": "84", "letter": "د", "part2": "953", "region": "43",
            "area": "منطقه ۲", "vehicle": "سواری", "ocr_conf": 0.91,
            "list_match": "whitelist" if i % 3 == 0 else None,
        }

    data = build_pdf([row(i) for i in range(3)], {}, {"subtitle": "تست"})
    check("pdf starts with %PDF", data[:5] == b"%PDF-", data[:8].decode("latin1"))
    check("pdf is not empty", len(data) > 5000, f"{len(data)} bytes")
    check("empty report still renders", build_pdf([], {}, {})[:5] == b"%PDF-")

    pages = build_pages([row(i) for i in range(75)], {}, {"subtitle": "تست"})
    check("75 rows paginate", len(pages) >= 3, f"{len(pages)} pages")
    check("pdf has every page", len(re.findall(rb"/Count\s+(\d+)", build_pdf([row(i) for i in range(75)], {}, {}))) == 1,
          "one page tree")

    # A Pillow built without libraqm used to 500 the export ("direction requires
    # libraqm"); the report must still come out, unshaped rather than missing.
    import engine.pdf_report as pdf_mod

    keep = (pdf_mod.RAQM, pdf_mod.SHAPER)
    try:
        pdf_mod.RAQM, pdf_mod.SHAPER = False, "none"
        check("pdf builds without libraqm", build_pdf([row(i) for i in range(3)], {}, {})[:5] == b"%PDF-")
    finally:
        pdf_mod.RAQM, pdf_mod.SHAPER = keep

    # the plate must be drawn as two digit groups with the letter between them:
    # measure the ink columns instead of trusting the string order.
    import numpy as np

    img = build_pages([row(0)], {}, {"subtitle": "t"})[0]
    x = PAGE_W - MARGIN
    left = width = 0
    for key, _, w in COLUMNS:
        if key == "plate":
            left, width = x - 6 - w, w - 12
        x -= w
    crop = np.array(img.crop((left, 178, left + width, 260)).convert("L")) < 120
    cols = crop.any(axis=0)
    runs, start, blank = [], None, 0
    for i, on in enumerate(cols):
        if on:
            if start is None:
                start = i
            blank = 0
        elif start is not None:
            blank += 1
            if blank >= 4:
                runs.append((start, i - blank))
                start = None
    if start is not None:
        runs.append((start, len(cols) - 1))
    widths = [b - a + 1 for a, b in runs]
    check("plate drawn as region + 2 digits + letter + 3 digits", len(runs) == 4, str(widths))
    if len(runs) == 4:
        check("letter sits between the number groups", widths[1] > widths[2] < widths[3], str(widths))
        check("three digits are wider than two", widths[3] > widths[1], str(widths))


def test_backup() -> None:
    print("backup and restore")
    import tempfile

    from backend import backup as B
    from backend import db as _db

    saved_path = _db.DB_PATH
    _db.use_path(tempfile.mktemp(suffix=".db"))
    try:
        _db.add_camera("دوربین ورودی", "rtsp://host/1", "both", 4.0, 0.35)
        cam = _db.list_cameras()[0]
        _db.update_camera(cam["id"], region="[[0.1,0.2],[0.6,0.2],[0.6,0.9]]")
        _db.add_watch("84د95343", "", "whitelist", "کارمند", first_name="سارا", family="محمدی", vehicle="پژو")
        _db.add_watch("23الف23414", "", "blacklist", "", first_name="علی", family="رضایی")

        payload = B.build()
        check("backup has the format tag", payload["format"] == B.FORMAT, payload.get("format"))
        check("backup carries both lists", len(payload["watchlist"]) == 2, str(len(payload["watchlist"])))
        check("backup carries the camera region",
              payload["cameras"][0]["region"] == [[0.1, 0.2], [0.6, 0.2], [0.6, 0.9]],
              str(payload["cameras"][0]["region"]))
        check("detections are opt-in", "detections" not in payload)
        check("with_detections adds them", "detections" in B.build(with_detections=True))
        check("backup is valid JSON", b'"format"' in B.to_json(payload))

        # merge on top of the same data adds nothing
        merged = B.restore(payload, "merge")
        check("merge skips duplicates", merged["cameras"] == 0 and merged["watchlist"] == 0
              and merged["skipped"] >= 3, str(merged))

        # empty everything, then replace from the file
        _db.execute("DELETE FROM watchlist")
        for c in _db.list_cameras():
            _db.delete_camera(int(c["id"]))
        restored = B.restore(payload, "replace")
        check("replace restores the lists", restored["watchlist"] == 2, str(restored))
        check("replace restores the camera", restored["cameras"] == 1, str(restored))
        w = _db.watch_for("84د95343")
        check("person fields survive the round trip",
              (w["first_name"], w["family"], w["vehicle"]) == ("سارا", "محمدی", "پژو"),
              str(w and (w["first_name"], w["family"], w["vehicle"])))
        cams = _db.list_cameras()
        check("region polygon survives the round trip",
              "0.1" in str(cams[0].get("region")) and "0.9" in str(cams[0].get("region")),
              str(cams[0].get("region")))

        for bad, why in (({"x": 1}, "format"), ({"format": "other"}, "other app"),
                         ({"format": B.FORMAT, "version": 99}, "future version")):
            try:
                B.restore(bad, "merge")
                check(f"rejects {why}", False, "no error")
            except ValueError:
                check(f"rejects {why}", True)
    finally:
        _db.use_path(saved_path)


def test_date_filter_separators() -> None:
    print("date filters vs timestamp separators")
    import tempfile

    from backend import db as _db

    saved_path = _db.DB_PATH
    _db.use_path(tempfile.mktemp(suffix=".db"))
    try:
        base = {"plate": "84د95343", "plate_display": "84 د 953", "det_conf": 0.9, "ocr_conf": 0.9}
        # both spellings live in the same table: now_iso writes «T», imports and
        # backups write a space, and a text compare across them lost whole days
        _db.add_detection({**base, "ts": "2026-11-30 08:00:00"})
        _db.add_detection({**base, "ts": "2026-11-30T09:30:00"})
        _db.add_detection({**base, "ts": "2026-12-01 07:00:00"})
        day = _db.query_detections(date_from="2026-11-30", date_to="2026-11-30", limit=50)
        check("both separators belong to the same day", len(day) == 2, str(len(day)))
        check("the next day is excluded", len(_db.query_detections(date_from="2026-12-01", limit=50)) == 1)
        # a from-only window keeps everything after it, so the same-day 08:00
        # row drops out and the 09:30 row (and the next day) stay
        later = [r["ts"] for r in _db.query_detections(date_from="2026-11-30T09:00", limit=50)]
        check("time-of-day filter works",
              "2026-11-30 08:00:00" not in later and "2026-11-30T09:30:00" in later, str(later))
    finally:
        _db.use_path(saved_path)


def test_providers() -> None:
    print("execution providers (cpu / openvino / auto)")
    import os

    from engine import ort_providers as P

    def chain_for(value: str) -> list:
        keep = os.environ.get("ALPR_PROVIDER")
        os.environ["ALPR_PROVIDER"] = value
        try:
            return P.provider_chain()
        finally:
            if keep is None:
                del os.environ["ALPR_PROVIDER"]
            else:
                os.environ["ALPR_PROVIDER"] = keep

    cpu_chain = chain_for("cpu")
    check("cpu forces exactly one provider", cpu_chain == [("CPUExecutionProvider", {})], str(cpu_chain))

    # regression: the options list used to be filtered, so it was shorter than the
    # provider list and ORT raised — every TRT/CUDA box silently ran on CPU.
    for value in ("auto", "openvino", "cuda", "tensorrt"):
        chain = chain_for(value)
        options = [o for _, o in chain]
        check(f"{value}: one option dict per provider", len(options) == len(chain), str(chain))
        check(f"{value}: CPU is always last", chain[-1][0] == "CPUExecutionProvider", str(chain))

    ov_chain = chain_for("openvino")
    avail = set(P.ort.get_available_providers())
    if P.OPENVINO in avail:
        check("openvino EP is first when requested", ov_chain[0][0] == P.OPENVINO, str(ov_chain))
        check("auto prefers the openvino EP over plain CPU",
              chain_for("auto")[0][0] == P.OPENVINO, str(chain_for("auto")))
        opts = ov_chain[0][1]
        check("openvino targets the CPU by default", opts.get("device_type") == "CPU", str(opts))
        check("openvino gets a cache dir", bool(opts.get("cache_dir")), str(opts))
        for alias in ("ov", "intel"):
            check(f"alias {alias} maps to openvino", chain_for(alias)[0][0] == P.OPENVINO, str(chain_for(alias)))
    else:
        print("  (onnxruntime without the OpenVINO EP: only the fallback path is checked)")
        check("openvino request degrades to CPU", ov_chain == [("CPUExecutionProvider", {})], str(ov_chain))

    # env-driven options, valid without the EP installed
    keep_env = {k: os.environ.get(k) for k in
                ("ALPR_OV_DEVICE", "ALPR_OV_THREADS", "ALPR_OV_STREAMS", "ALPR_OV_PRECISION", "ALPR_OV_CONFIG")}
    try:
        os.environ.update({"ALPR_OV_DEVICE": "GPU", "ALPR_OV_THREADS": "2",
                           "ALPR_OV_STREAMS": "4", "ALPR_OV_PRECISION": "fp16",
                           "ALPR_OV_CONFIG": '{"CPU":{"INFERENCE_NUM_THREADS":"3"}}'})
        o = P.openvino_options()
        check("device from env", o["device_type"] == "GPU", str(o))
        check("threads from env as string", o.get("num_of_threads") == "2", str(o))
        check("streams from env as string", o.get("num_streams") == "4", str(o))
        check("precision normalised to upper case", o.get("precision") == "FP16", str(o))
        check("load_config passed through as json text", "INFERENCE_NUM_THREADS" in o.get("load_config", ""), str(o))
        os.environ["ALPR_OV_THREADS"] = "0"
        os.environ["ALPR_OV_CONFIG"] = "not-json"
        o2 = P.openvino_options()
        check("zero threads dropped", "num_of_threads" not in o2, str(o2))
        check("invalid load_config dropped", "load_config" not in o2, str(o2))
    finally:
        for k, v in keep_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # a real session must still build and infer through whichever chain is active
    import numpy as np

    from engine.ort_providers import make_session

    weights = os.path.join(ROOT, "models", "plate_yolo.onnx")
    if os.path.exists(weights):
        sess = make_session(weights)
        name = sess.get_inputs()[0].name
        out = sess.run(None, {name: np.zeros((1, 3, 640, 640), np.float32)})[0]
        check("session builds and runs on the active chain", out is not None and out.shape[0] == 1,
              f"{sess.get_providers()[0]} {getattr(out, 'shape', '')}")
        status = P.active_providers()
        check("health blob reports the provider", bool(status.get("sessions")), str(status["chain"]))
        check("health blob carries the openvino flag", "openvino" in status, str(sorted(status)))
        check("health blob carries gpu_chain", "gpu_chain" in status, str(sorted(status)))
        check("no GPU EP in this chain", status["gpu_chain"] is False, str(status["chain"]))

        # trt_build.py used to decide "you are on CPU" from *sessions*, which are
        # empty until one is built, so a healthy GPU box was told to reinstall.
        import contextlib
        import io

        import scripts.trt_build as tb

        real_chain, real_argv = P.provider_chain, sys.argv
        P.provider_chain = lambda: [("CUDAExecutionProvider", {}), ("CPUExecutionProvider", {})]
        P._cached.clear()
        buf = io.StringIO()
        sys.argv = ["trt_build.py", "--models", os.path.join(ROOT, "no-such-models")]
        try:
            with contextlib.redirect_stdout(buf):
                tb.main()
        except SystemExit:
            pass
        finally:
            P.provider_chain, sys.argv = real_chain, real_argv
            P._cached.clear()
        out = buf.getvalue()
        P.provider_chain = lambda: [("CUDAExecutionProvider", {}), ("CPUExecutionProvider", {})]
        check("gpu_chain true with a CUDA EP in the chain", P.active_providers()["gpu_chain"] is True)
        P.provider_chain = real_chain
        check("trt_build does not cry CPU when a GPU EP is in the chain",
              "No TensorRT/CUDA provider in the chain" not in out, out[:120].replace("\n", " "))
        check("trt_build explains what each session got",
              "what each session really got" in out, out[:120].replace("\n", " "))
        check("trt_build points at fetch_models for missing weights",
              "fetch_models.py" in out, out[-120:].replace("\n", " "))
    else:
        print("  (models/plate_yolo.onnx not present, skipping session build)")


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
    test_freezone_image()
    test_auth()
    test_roles_and_remember()
    test_canonical_and_models()
    test_plate_data()
    test_tracker()
    test_vehicle_gate()
    test_rich_detection_columns()
    test_region()
    test_report_filters()
    test_people()
    test_jalali()
    test_pdf_report()
    test_backup()
    test_date_filter_separators()
    test_providers()
    test_engine()
    print()
    if FAILS:
        print(f"{len(FAILS)} check(s) failed: {FAILS}")
        raise SystemExit(1)
    print("all checks passed")
