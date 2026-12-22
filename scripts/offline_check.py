"""Is this install able to run with the network unplugged? Print a checklist.

    python scripts/offline_check.py            # human readable
    python scripts/offline_check.py --json     # machine readable (used by the GUI)

It looks at the three things that can still send an air-gapped box back to the
internet at start-up, and says which one is missing:

  1. the Python packages — installed? if not, is ``wheels/`` enough to install
     them with no index at all?
  2. the model weights in ``models/`` — the engine refuses to start a camera
     without them, and the old launchers fetched them from the Hub.
  3. ``frontend/dist`` — the dashboard. Without it the API answers but the UI is
     a "UI not built, run npm" message, and npm needs the internet.

Nothing here touches the network: that is the point.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import platform
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MODELS = os.environ.get("ALPR_MODELS", os.path.join(ROOT, "models"))
DIST = os.path.join(ROOT, "frontend", "dist")
WHEELS = os.path.join(ROOT, "wheels")

# module name -> pip name
MODULES = {
    "fastapi": "fastapi",
    "uvicorn": "uvicorn",
    "multipart": "python-multipart",
    "cv2": "opencv-python-headless",
    "numpy": "numpy",
    "onnxruntime": "onnxruntime",
    "PIL": "pillow",
    "psutil": "psutil",
    "huggingface_hub": "huggingface_hub",
}

# file -> minimum size that means "a real weight file, not a stub"
WEIGHTS = {
    "plate_yolo.onnx": 1_000_000,
    "ocr_crnn.onnx": 500_000,
    "ocr_crnn.labels.json": 1,
    "plate_data.json": 1,
    "chars_v26.labels.json": 1,
}
OPTIONAL_WEIGHTS = {
    "plate_yolo_fallback.onnx": 1_000_000,
    "ocr_cnn.onnx": 100_000,
    "plate_det_model.onnx": 1_000_000,
    "chars_best_v26.onnx": 1_000_000,
    "yolov8n_vehicles.onnx": 1_000_000,
}


def tag_compatible(filename: str) -> bool:
    """Could this wheel be installed by the *running* interpreter?"""
    name = filename[:-4] if filename.endswith(".whl") else filename
    parts = name.split("-")
    if len(parts) < 5:
        return False
    pytag, abitag, plattag = parts[-3], parts[-2], parts[-1]
    py_tags = pytag.split(".")
    abi_tags = abitag.split(".")
    plat_tags = plattag.split(".")
    if platform.machine().lower() in ("arm64", "aarch64"):
        want_plat = "win_arm64" if os.name == "nt" else "aarch64"
    else:
        want_plat = "win_amd64" if os.name == "nt" else "x86_64"
    if not any(want_plat in p or p == "any" for p in plat_tags):
        return False
    ver = f"cp{sys.version_info.major}{sys.version_info.minor}"
    if any(t in (f"{ver}", f"py{sys.version_info.major}{sys.version_info.minor}", "py3") for t in py_tags):
        return True
    # cp37-abi3 wheels run on every later CPython
    return any(t.startswith("cp") and t.endswith(str(sys.version_info.major)) for t in py_tags) and "abi3" in abi_tags


def wheel_for(pip_name: str) -> str | None:
    if not os.path.isdir(WHEELS):
        return None
    want = pip_name.lower().replace("-", "_")
    for f in os.listdir(WHEELS):
        if not f.endswith(".whl"):
            continue
        dist = f.split("-")[0].lower().replace("-", "_")
        if dist == want and tag_compatible(f):
            return f
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="check that the install can run offline")
    ap.add_argument("--json", action="store_true", help="print JSON instead of a table")
    args = ap.parse_args()

    rows: list[dict] = []

    def add(ok: bool, area: str, what: str, detail: str = "") -> None:
        rows.append({"ok": ok, "area": area, "what": what, "detail": detail})

    # ------------------------------------------------------------ interpreter
    v = sys.version_info
    add(v >= (3, 10) and v < (3, 14), "python", f"Python {v.major}.{v.minor}.{v.micro}",
        "3.10-3.13 is what the wheels were built for" if not (v >= (3, 10) and v < (3, 14)) else "")
    add(sys.maxsize > 2**32, "python", "64-bit interpreter", "" if sys.maxsize > 2**32 else "32-bit Python cannot load the ONNX wheels")

    # --------------------------------------------------------------- packages
    missing = []
    for mod, pip_name in MODULES.items():
        if importlib.util.find_spec(mod) is not None:
            add(True, "packages", pip_name, "installed")
        else:
            missing.append(pip_name)
            whl = wheel_for(pip_name)
            add(False, "packages", pip_name,
                f"not installed — offline wheel ready: {whl}" if whl else "not installed and no matching wheel in wheels/")

    if missing:
        have = sum(1 for p in MODULES.values() if wheel_for(p))
        add(have == len(MODULES), "packages", "wheels/ covers every package",
            f"{have}/{len(MODULES)} wheels usable here" + ("" if os.path.isdir(WHEELS) else " (no wheels/ folder)"))

    if importlib.util.find_spec("onnxruntime") is not None:
        import onnxruntime as ort
        providers = ort.get_available_providers()
        add("CPUExecutionProvider" in providers, "compute", "onnxruntime providers", ", ".join(providers))

    # ----------------------------------------------------------------- models
    for name, min_size in WEIGHTS.items():
        p = os.path.join(MODELS, name)
        size = os.path.getsize(p) if os.path.exists(p) else 0
        add(size >= min_size, "models", name, f"{size / 1e6:.1f} MB" if size else "missing — copy it into models/")
    optional = [n for n in OPTIONAL_WEIGHTS if os.path.exists(os.path.join(MODELS, n))]
    add(True, "models", "optional weights", ", ".join(optional) if optional else "none (fine — models marked unavailable in the UI)")
    add(not os.path.isdir(os.path.join(MODELS, "hezar")) or True, "models", "hezar checkpoints",
        "present" if os.path.isdir(os.path.join(MODELS, "hezar")) else "absent (needs torch; Platrix reader is used instead)")

    # -------------------------------------------------------------------- ui
    add(os.path.isfile(os.path.join(DIST, "index.html")), "ui", "frontend/dist", "" if os.path.isfile(os.path.join(DIST, "index.html")) else "missing — copy a built dist, npm needs the internet")

    # ------------------------------------------------------- runtime switches
    off = os.environ.get("ALPR_OFFLINE", "")
    add(True, "runtime", "ALPR_OFFLINE", f"{off or '0'} — set to 1 to make any hub access a hard error")
    add(True, "runtime", "models dir", MODELS)
    add(True, "runtime", "data dir", os.environ.get("ALPR_DB", os.path.join(ROOT, "data", "alpr.db")))

    failed = [r for r in rows if not r["ok"]]
    if args.json:
        print(json.dumps({"ok": not failed, "rows": rows}, ensure_ascii=False, indent=2))
    else:
        width = max(len(r["what"]) for r in rows) + 2
        for r in rows:
            mark = "OK  " if r["ok"] else "FAIL"
            print(f"[{mark}] {r['what']:<{width}} {r['detail']}")
        print()
        if failed:
            print(f"{len(failed)} item(s) need attention — see FAIL above.")
        else:
            print("offline ready: nothing here needs the network.")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
