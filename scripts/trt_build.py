"""Build/benchmark TensorRT engines for the ALPR models (or verify CPU speed).

On a GPU box with `onnxruntime-gpu` + CUDA/cuDNN/TensorRT installed:

    python scripts/trt_build.py                # builds + caches engines, prints latency
    python scripts/trt_build.py --bench 50     # 50 timed runs per model

Engines are cached in ALPR_TRT_CACHE (default data/trt-cache), keyed by model +
shape + precision, so the slow first build happens once. The service then starts
fast and the setting that activates the GPU is simply:

    ALPR_PROVIDER=tensorrt   (or `auto`)
"""
from __future__ import annotations

import argparse
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import numpy as np  # noqa: E402

from engine.ort_providers import active_providers, make_session  # noqa: E402

MODELS = {
    # name: (relative path, input shape (N,C,H,W))
    "plate_detector": ("plate_yolo.onnx", (1, 3, 640, 640)),
    "plate_detector_fallback": ("plate_yolo_fallback.onnx", (1, 3, 640, 640)),
    "crnn_reader": ("ocr_crnn.onnx", (1, 1, 32, 128)),
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default=os.environ.get("ALPR_MODELS", "models"))
    ap.add_argument("--bench", type=int, default=20, help="timed runs per model")
    ap.add_argument("--threads", type=int, default=0)
    args = ap.parse_args()

    info = active_providers()
    print(f"onnxruntime {info['ort_version']}")
    print(f"available EPs : {info['available']}")
    print(f"requested     : {info['requested']}  -> chain {info['chain']}")
    if not info.get("gpu_chain"):
        # No GPU EP in the chain at all: the wheel is the CPU build. (Before this
        # check looked at *sessions*, which are empty until one is created, so a
        # perfectly healthy GPU box was told it was "running on CPU".)
        print("\n! No TensorRT/CUDA provider in the chain: this is a CPU build.")
        print("  pip uninstall -y onnxruntime onnxruntime-gpu   # only one wheel may exist")
        print('  pip install "onnxruntime-gpu[cuda,cudnn]"       # CUDA 13 runtime + cuDNN 9')
        print("  ...or install CUDA/cuDNN by hand and put their bin dirs on PATH.\n")
    elif not info["gpu"]:
        print("\n  GPU EPs are in the chain; the table below shows what each session really got.")
        print("  If it says CPUExecutionProvider, the CUDA/cuDNN libraries could not be loaded -")
        print("  the reason is printed above by make_session().\n")

    print(f"\n{'model':<26}{'provider':<32}{'first':>9}{'mean ms':>10}{'p95 ms':>9}")
    print("-" * 86)
    missing = 0
    for label, (fname, shape) in MODELS.items():
        path = os.path.join(args.models, fname)
        if not os.path.exists(path):
            print(f"{label:<26}missing: {path}")
            missing += 1
            continue
        t0 = time.perf_counter()
        sess = make_session(path, args.threads)
        x = np.zeros(shape, dtype=np.float32)
        name = sess.get_inputs()[0].name
        sess.run(None, {name: x})  # TensorRT builds + caches the engine here
        first = (time.perf_counter() - t0) * 1000
        times = []
        for _ in range(max(1, args.bench)):
            t = time.perf_counter()
            sess.run(None, {name: x})
            times.append((time.perf_counter() - t) * 1000)
        times.sort()
        p95 = times[int(len(times) * 0.95) - 1]
        print(
            f"{label:<26}{sess.get_providers()[0]:<32}{first:>8.0f}ms"
            f"{statistics.mean(times):>9.1f}{p95:>8.1f}"
        )

    cache = os.environ.get(
        "ALPR_TRT_CACHE",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "trt-cache"),
    )
    if os.path.isdir(cache):
        files = [f for f in os.listdir(cache) if f.endswith((".engine", ".plan"))]
        if files:
            print(f"\ncached engines in {os.path.abspath(cache)}: {len(files)}")
    if missing:
        print(f"\n! {missing} model(s) not found in {os.path.abspath(args.models)}")
        print("  Fetch them first:  python scripts/fetch_models.py")
        return 1
    print("\nSet ALPR_PROVIDER=tensorrt (or auto) and restart the service to use the GPU.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
