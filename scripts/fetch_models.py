"""Download the ONNX models used by the engine (idempotent)."""
from __future__ import annotations

import os
import sys

FILES = [
    "plate_yolo.onnx",
    "plate_yolo_fallback.onnx",
    "ocr_crnn.onnx",
    "ocr_crnn.labels.json",
    "ocr_cnn.onnx",
    "ocr_cnn.labels.json",
]
REPO = os.environ.get("ALPR_MODEL_REPO", "Dibachain/Platrix")


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description="download the models the engine needs")
    ap.add_argument("--with-hezar", action="store_true", help="also fetch the PyTorch/Hezar OCR models")
    ap.add_argument("--verify", action="store_true", help="load Hezar models with the network off")
    args, _ = ap.parse_known_args()

    if args.with_hezar:
        import subprocess

        cmd = [sys.executable, os.path.join(os.path.dirname(__file__), "fetch_hezar.py")]
        if args.verify:
            cmd.append("--verify")
        rc = subprocess.call(cmd)
        if rc != 0:
            return rc

    dest = os.environ.get("ALPR_MODELS", os.path.join(os.path.dirname(__file__), "..", "models"))
    dest = os.path.abspath(dest)
    os.makedirs(dest, exist_ok=True)
    missing = [f for f in FILES if not os.path.exists(os.path.join(dest, f))]
    if not missing:
        print(f"models already present in {dest}")
        return 0 if not args.with_hezar else 0
    try:
        from huggingface_hub import hf_hub_download
    except ImportError:
        print("pip install huggingface_hub first", file=sys.stderr)
        return 1
    for f in missing:
        print(f"downloading {f} from {REPO} …")
        hf_hub_download(REPO, f, local_dir=dest)
    print(f"ready: {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
