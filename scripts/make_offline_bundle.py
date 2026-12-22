"""Prepare everything an air-gapped machine needs, on a machine with internet.

Run this ONCE on a PC that is online; then copy the whole project folder to the
offline machine and start it with ``RUN.bat``.

What it produces:

    models/*.onnx            the ONNX weights the engine loads at runtime
    frontend/dist/           the built dashboard (no Node.js needed offline)
    wheels/*.whl             every Python package as a wheel, so nothing is
                             downloaded at install time (pip --no-index)

Usage
-----
    python scripts/make_offline_bundle.py                     # win_amd64, py 3.11+3.12+3.13
    python scripts/make_offline_bundle.py --python-versions 3.12
    python scripts/make_offline_bundle.py --platform win_amd64 --python-versions 3.12 --skip-dist
    python scripts/make_offline_bundle.py --platform manylinux2014_x86_64 --python-versions 3.12

``pip download`` cannot evaluate ``sys_platform`` markers for the *target*
platform (it uses the host's), so ``uvicorn[standard]`` is expanded by hand:
on Windows the extra is httptools + websockets + python-dotenv + pyyaml +
watchfiles (uvloop is Linux-only and must stay out).
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MODELS = os.path.join(ROOT, "models")
DIST = os.path.join(ROOT, "frontend", "dist")
WHEELS = os.path.join(ROOT, "wheels")

# top-level requirements, with the uvicorn extra written out (see module docstring)
PACKAGES = [
    "fastapi==0.115.6",
    "uvicorn==0.34.0",
    "python-multipart==0.0.20",
    "opencv-python-headless==4.10.0.84",
    "huggingface_hub==0.26.5",
    "psutil==7.2.2",
    "nrcpy>=1.2.3",
    # uvicorn[standard], minus uvloop
    "httptools",
    "websockets",
    "python-dotenv",
    "pyyaml",
    "watchfiles",
]

# Python 3.14 needs onnxruntime>=1.24.1 / numpy>=2.3.2 (see requirements.txt markers)
# the GUI launcher's own helpers (Persian shaping), installed separately so a
# missing wheel can never break the app install
LAUNCHER_PACKAGES = ["arabic-reshaper==3.1.0", "python-bidi==0.6.12"]

PACKAGES_314 = [
    "onnxruntime>=1.24.1,<2",
    "numpy>=2.3.2,<3",
    "pillow>=11.3.0",
]
PACKAGES_OLD = ["onnxruntime==1.20.1", "numpy==2.1.3", "pillow==11.0.0"]

WEIGHT_FILES = [
    "plate_yolo.onnx",
    "plate_yolo_fallback.onnx",
    "ocr_crnn.onnx",
    "ocr_crnn.labels.json",
    "ocr_cnn.onnx",
    "ocr_cnn.labels.json",
    "plate_data.json",
]


def run(cmd: list[str], cwd: str | None = None) -> int:
    print("  $ " + " ".join(cmd), flush=True)
    return subprocess.call(cmd, cwd=cwd)


def ensure_models(with_hezar: bool) -> bool:
    """Download the ONNX weights if they are not here yet."""
    missing = [f for f in WEIGHT_FILES if not os.path.exists(os.path.join(MODELS, f))]
    if with_hezar and not os.path.isdir(os.path.join(MODELS, "hezar")):
        missing.append("hezar/")
    if not missing:
        print("==> models: already present in models/")
        return True
    print(f"==> models: fetching ({', '.join(missing[:4])}{'…' if len(missing) > 4 else ''})")
    cmd = [sys.executable, os.path.join(ROOT, "scripts", "fetch_models.py")]
    if with_hezar:
        cmd.append("--with-hezar")
    if run(cmd) != 0:
        print("  !! could not fetch the models — copy models/ by hand", file=sys.stderr)
        return False
    return True


def build_dist() -> bool:
    if os.path.isfile(os.path.join(DIST, "index.html")):
        print("==> dashboard: frontend/dist already built")
        return True
    npm = shutil.which("npm")
    if not npm:
        print("  !! npm not found: build the UI elsewhere and copy frontend/dist", file=sys.stderr)
        return False
    print("==> dashboard: building frontend/dist")
    fe = os.path.join(ROOT, "frontend")
    if run([npm, "install", "--no-audit", "--no-fund"], cwd=fe) != 0:
        return False
    return run([npm, "run", "build"], cwd=fe) == 0


def download_wheels(platform: str, pyver: str, dest: str) -> bool:
    pkgs = PACKAGES + (PACKAGES_314 if pyver.replace(".", "") >= "314" else PACKAGES_OLD)
    cmd = [
        sys.executable, "-m", "pip", "download",
        "-d", dest,
        "--only-binary=:all:",
        "--platform", platform,
        "--python-version", pyver,
        "--implementation", "cp",
        *pkgs,
    ]
    print(f"==> wheels: cp{pyver.replace('.', '')} {platform}")
    ok = run(cmd) == 0
    lcmd = [sys.executable, "-m", "pip", "download", "-d", dest, "--only-binary=:all:",
            "--platform", platform, "--python-version", pyver, "--implementation", "cp",
            *LAUNCHER_PACKAGES]
    if run(lcmd) != 0:
        print("  !! the launcher's RTL helpers could not be fetched (GUI still runs unshaped)",
              file=sys.stderr)
    return ok


def main() -> int:
    ap = argparse.ArgumentParser(description="build a fully offline bundle")
    ap.add_argument("--platform", default="win_amd64",
                    help="pip platform tag (win_amd64, win_arm64, manylinux2014_x86_64, macosx_11_0_arm64)")
    ap.add_argument("--python-versions", default="3.11,3.12,3.13",
                    help="comma separated interpreter versions to fetch wheels for")
    ap.add_argument("--skip-dist", action="store_true", help="do not build frontend/dist")
    ap.add_argument("--skip-models", action="store_true", help="do not fetch the ONNX weights")
    ap.add_argument("--with-hezar", action="store_true",
                    help="also require the optional PyTorch/Hezar checkpoints (+1 GB, needs torch)")
    args = ap.parse_args()

    ok = True
    if not args.skip_models:
        ok = ensure_models(args.with_hezar) and ok
    if not args.skip_dist:
        ok = build_dist() and ok

    os.makedirs(WHEELS, exist_ok=True)
    for ver in [v.strip() for v in args.python_versions.split(",") if v.strip()]:
        if not download_wheels(args.platform, ver, WHEELS):
            print(f"  !! wheels failed for Python {ver} on {args.platform}", file=sys.stderr)
            ok = False

    print()
    total = sum(
        os.path.getsize(os.path.join(WHEELS, f)) for f in os.listdir(WHEELS) if f.endswith(".whl")
    ) if os.path.isdir(WHEELS) else 0
    print(f"wheels/   {len(os.listdir(WHEELS)) if os.path.isdir(WHEELS) else 0} files, {total / 1e6:.0f} MB")
    print(f"models/   {'ok' if os.listdir(MODELS) else 'EMPTY'}")
    print(f"frontend/dist  {'ok' if os.path.isfile(os.path.join(DIST, 'index.html')) else 'MISSING'}")
    print()
    print("now copy the whole project folder to the offline machine and run RUN.bat")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
