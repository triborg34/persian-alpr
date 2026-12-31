#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Persian ALPR - headless server entry point.

This is the entry point of the packaged ``PersianALPR.exe`` (build_exe.spec) and
it is handy from the source folder too::

    python server_main.py --port 8088 --host 0.0.0.0 --provider auto
    python server_main.py --check          # quick self check, no server

Everything the server needs sits next to the program:

    models\\     the ONNX weights (plate detector + CRNN reader)
    _internal\\  python, fastapi, uvicorn, onnxruntime, opencv, the web UI
    data\\       the database + snapshots (created on the first start)

No internet is used at runtime: ``ALPR_OFFLINE=1`` makes any hub access a hard
error, and the weights are read from ``models\\``.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

PROVIDERS = ("auto", "cpu", "cuda", "tensorrt", "openvino")
TORCH_DEVICES = ("auto", "cuda", "cpu")


def runtime_root() -> Path:
    """Folder of the executable (frozen) or of this script (source)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def bundle_root() -> Path:
    """Folder holding the frozen resources (sys._MEIPASS) or the source tree."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", runtime_root()))
    return Path(__file__).resolve().parent


def prepare_environment(provider: str = "auto", torch_device: str = "auto") -> Path:
    """Point every writable path at <root>/data so nothing lands inside the bundle."""
    root = runtime_root()
    data = root / "data"
    (data / "snapshots").mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("ALPR_DB", str(data / "alpr.db"))
    os.environ.setdefault("ALPR_SNAPSHOTS", str(data / "snapshots"))
    os.environ.setdefault("ALPR_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    models = root / "models"
    if models.is_dir():
        os.environ.setdefault("ALPR_MODELS", str(models))
    if provider and provider.lower() != "auto":
        os.environ["ALPR_PROVIDER"] = provider.lower()
    if torch_device and torch_device.lower() != "auto":
        os.environ["ALPR_TORCH_DEVICE"] = torch_device.lower()
    os.chdir(root)
    return root


def _diagnose() -> int:
    """Print what this install has (used by the launcher's Offline check)."""
    root = runtime_root()
    ok = True

    print(f"python      {sys.version.split()[0]}  ({'64' if sys.maxsize > 2 ** 32 else '32'}-bit)")
    for module in ("fastapi", "uvicorn", "onnxruntime", "cv2", "numpy", "PIL", "psutil"):
        try:
            __import__(module)
            print(f"[OK  ] {module}")
        except Exception as exc:                      # noqa: BLE001 - report everything
            ok = False
            print(f"[FAIL] {module}: {exc}")

    try:
        import onnxruntime as ort

        print(f"[OK  ] onnxruntime {ort.__version__}: " + ", ".join(ort.get_available_providers()))
        if "CUDAExecutionProvider" not in ort.get_available_providers():
            print("[note] no CUDA EP in this build - the exe carries the onnxruntime wheel that")
            print("       was installed in .venv when build_windows.bat ran (onnxruntime-gpu needed)")
    except Exception:                                 # noqa: BLE001
        print("[hint] onnxruntime is not in this build - rebuild it after "
              "pip install -r requirements.txt in the build .venv")

    for module in ("torch", "ultralytics", "openvino"):
        try:
            __import__(module)
            print(f"[OK  ] {module} (optional - .pt / OpenVINO IR models)")
        except Exception:                             # noqa: BLE001
            print(f"[--  ] {module} not in this build (optional - .pt / OpenVINO IR models)")

    models = Path(os.environ.get("ALPR_MODELS") or (root / "models"))
    if not models.is_dir():
        models = bundle_root() / "models"
    weights = sorted(p.name for p in models.glob("*.onnx")) if models.is_dir() else []
    if weights:
        print(f"[OK  ] models: {models} ({len(weights)} onnx: {', '.join(weights)})")
    else:
        ok = False
        print(f"[FAIL] no ONNX weights in {models} - copy models\\ next to the program")
    for label in ("ocr_crnn.labels.json", "plate_data.json"):
        if (models / label).is_file():
            print(f"[OK  ] {label}")
        else:
            ok = False
            print(f"[FAIL] {label} missing in {models}")

    dist = bundle_root() / "frontend" / "dist"
    if not (dist / "index.html").is_file():
        dist = root / "frontend" / "dist"
    if (dist / "index.html").is_file():
        print(f"[OK  ] dashboard: {dist}")
    else:
        ok = False
        print(f"[FAIL] dashboard missing: {dist}")

    print(f"[OK  ] data: {root / 'data'}")
    print("ready: " + ("yes" if ok else "no - see the FAIL lines above"))
    return 0 if ok else 1


def _force_utf8_stdio() -> None:
    """A Windows console is cp1252 by default: Persian log lines would raise."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:                                 # noqa: BLE001
            pass


def main(argv: list[str] | None = None) -> int:
    _force_utf8_stdio()
    parser = argparse.ArgumentParser(
        prog="PersianALPR",
        description="Persian (Iranian) license plate reader - server + web dashboard",
    )
    parser.add_argument("--host", default=os.environ.get("ALPR_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("ALPR_PORT", "8088")))
    parser.add_argument("--provider", default=os.environ.get("ALPR_PROVIDER", "auto"),
                        choices=PROVIDERS, help="onnxruntime execution provider")
    parser.add_argument("--torch-device", default=os.environ.get("ALPR_TORCH_DEVICE", "auto"),
                        choices=TORCH_DEVICES, help="device for the .pt (PyTorch) models")
    parser.add_argument("--check", action="store_true", help="print a self check and exit")
    args = parser.parse_args(argv)

    root = prepare_environment(args.provider, args.torch_device)
    if args.check:
        return _diagnose()

    print("Persian ALPR server", flush=True)
    print(f"  dashboard : http://{'127.0.0.1' if args.host in ('0.0.0.0', '') else args.host}:{args.port}/",
          flush=True)
    print(f"  health    : http://{'127.0.0.1' if args.host in ('0.0.0.0', '') else args.host}:"
          f"{args.port}/api/health", flush=True)
    print(f"  data      : {root / 'data'}", flush=True)
    print(f"  provider  : {args.provider} | torch device: {args.torch_device}", flush=True)

    import uvicorn

    from backend.main import app

    uvicorn.run(app, host=args.host, port=args.port, log_level="info",
                timeout_graceful_shutdown=3, access_log=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
