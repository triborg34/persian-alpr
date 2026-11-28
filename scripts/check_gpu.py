"""Report which ONNX Runtime execution providers this machine can actually use.

Run it before switching ALPR_PROVIDER — it tells you the missing piece instead of
failing at the first frame:

    python scripts/check_gpu.py
"""
from __future__ import annotations

import glob
import os
import platform
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


def hr(title: str) -> None:
    print(f"\n{title}\n" + "-" * len(title))


def nvidia_smi() -> list[str]:
    if not shutil.which("nvidia-smi"):
        return []
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return [l.strip() for l in out.stdout.strip().splitlines() if l.strip()]
    except Exception:
        return []


def find_trt_libs() -> list[str]:
    """TensorRT libraries ORT's TRT provider dlopens at runtime (bounded search)."""
    hits: list[str] = []
    if platform.system() == "Windows":
        roots = [os.environ.get("TRT_ROOT"), r"C:\TensorRT", r"C:\Program Files\TensorRT"]
        for base in filter(None, roots):
            hits += glob.glob(os.path.join(base, "**", "nvinfer_10*.dll"), recursive=True)
        for d in os.environ.get("PATH", "").split(";"):
            if d and os.path.isdir(d):
                hits += glob.glob(os.path.join(d, "nvinfer*.dll"))
    else:
        for d in (
            "/usr/lib/x86_64-linux-gnu",
            "/usr/lib64",
            "/usr/local/lib",
            "/usr/local/cuda/lib64",
            "/opt/tensorrt/lib",
        ):
            if os.path.isdir(d):
                hits += glob.glob(os.path.join(d, "libnvinfer.so*"))
    return sorted(set(hits))[:6]


def main() -> int:
    import onnxruntime as ort

    hr("system")
    print(f"OS        : {platform.system()} {platform.release()} ({platform.machine()})")
    print(f"python    : {sys.version.split()[0]}  ({sys.executable})")
    try:
        build = ort.get_build_info()
        build = build.get("build_type", "?") if isinstance(build, dict) else str(build)[:40]
    except Exception:
        build = "?"
    print(f"onnxruntime: {ort.__version__}  (build: {build})")

    hr("GPU")
    gpus = nvidia_smi()
    if gpus:
        for g in gpus:
            print(f"  {g}")
    else:
        print("  no NVIDIA GPU visible (nvidia-smi missing) — CPU only")

    hr("execution providers")
    avail = ort.get_available_providers()
    for p in ("TensorrtExecutionProvider", "CUDAExecutionProvider", "CPUExecutionProvider"):
        print(f"  {p:<28}{'available' if p in avail else 'NOT available'}")
    print(f"  all: {avail}")

    hr("TensorRT libraries")
    libs = find_trt_libs()
    if libs:
        for l in libs:
            print(f"  {l}")
    else:
        print("  none found (set TRT_ROOT or add TensorRT\\lib to PATH)")

    hr("verdict")
    if "TensorrtExecutionProvider" in avail and gpus:
        print("  ALPR_PROVIDER=tensorrt  -> ready")
    elif "CUDAExecutionProvider" in avail and gpus:
        print("  ALPR_PROVIDER=cuda      -> ready (TensorRT not available)")
    else:
        print("  CPU only. To enable the GPU:")
        if platform.system() == "Windows":
            print("    pip uninstall -y onnxruntime && pip install onnxruntime-gpu")
            print("    install CUDA 12.x + cuDNN 9 (add their bin dirs to PATH), restart the shell")
        else:
            print("    pip uninstall -y onnxruntime && pip install onnxruntime-gpu")
        print("  Then re-run this script; `python scripts/trt_build.py` after that.")

    hr("active ALPR config")
    print(f"  ALPR_PROVIDER = {os.environ.get('ALPR_PROVIDER', '(unset -> auto)')}")
    print(f"  ALPR_TRT_CACHE = {os.environ.get('ALPR_TRT_CACHE', 'data/trt-cache')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
