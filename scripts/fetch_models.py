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
    dest = os.environ.get("ALPR_MODELS", os.path.join(os.path.dirname(__file__), "..", "models"))
    dest = os.path.abspath(dest)
    os.makedirs(dest, exist_ok=True)
    missing = [f for f in FILES if not os.path.exists(os.path.join(dest, f))]
    if not missing:
        print(f"models already present in {dest}")
        return 0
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
