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


def openvino_info() -> dict:
    """What the OpenVINO runtime (the engine under the ORT EP) can see."""
    info: dict = {"version": None, "devices": [], "error": None}
    try:
        import openvino as ov  # bundled with onnxruntime-openvino

        info["version"] = getattr(ov, "__version__", "?")
        info["devices"] = list(ov.Core().available_devices)
    except Exception as exc:
        info["error"] = str(exc)[:160]
    return info


def main() -> int:
    try:
        import onnxruntime as ort
    except ImportError:
        hr("system")
        print(f"python     : {sys.version.split()[0]}  ({sys.executable})")
        print("onnxruntime: NOT INSTALLED in this Python")
        print()
        print("Install it and run again:")
        print("  .venv\\Scripts\\python -m pip install -r requirements.txt   (Windows venv)")
        print("  python -m pip install -r requirements.txt                   (this Python)")
        print("If you uninstalled onnxruntime for OpenVINO: "
              "pip uninstall -y onnxruntime && pip install -r requirements-openvino.txt")
        return 2

    hr("system")
    print(f"OS        : {platform.system()} {platform.release()} ({platform.machine()})")
    print(f"python    : {sys.version.split()[0]}  ({sys.executable})")
    try:
        build = ort.get_build_info()
        build = build.get("build_type", "?") if isinstance(build, dict) else str(build)[:40]
    except Exception:
        build = "?"
    print(f"onnxruntime: {ort.__version__}  (build: {build})")
    pyver = tuple(sys.version_info[:2])
    print(f"wheels     : python {pyver[0]}.{pyver[1]} — "
          + ("ONNX Runtime only, the OpenVINO EP has no cp314+ build"
             if pyver >= (3, 14) else
             "ONNX Runtime and the OpenVINO EP (cp310-cp313) both available"))

    hr("GPU")
    gpus = nvidia_smi()
    if gpus:
        for g in gpus:
            print(f"  {g}")
    else:
        print("  no NVIDIA GPU visible (nvidia-smi missing) — CPU only")

    hr("execution providers")
    avail = ort.get_available_providers()
    for p in (
        "TensorrtExecutionProvider",
        "CUDAExecutionProvider",
        "OpenVINOExecutionProvider",
        "CPUExecutionProvider",
    ):
        print(f"  {p:<28}{'available' if p in avail else 'NOT available'}")
    print(f"  all: {avail}")

    hr("OpenVINO")
    ov_avail = "OpenVINOExecutionProvider" in avail
    info = openvino_info()
    if not ov_avail:
        print("  ONNX Runtime has no OpenVINO EP (this is the plain `onnxruntime` or -gpu wheel)")
    else:
        print("  OpenVINO EP : available")
        if info["version"]:
            print(f"  openvino    : {info['version']}")
            print(f"  devices     : {', '.join(info['devices']) or '(none reported)'}")
        else:
            print("  openvino    : runtime is bundled with the EP (pip install openvino to list devices)")
        print(f"  device used : ALPR_OV_DEVICE={os.environ.get('ALPR_OV_DEVICE', 'CPU')}")
        print(f"  graph cache : {os.environ.get('ALPR_OV_CACHE', 'data/ov-cache')}")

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
    elif ov_avail:
        version = info["version"] or "bundled runtime"
        print(f"  ALPR_PROVIDER=openvino  -> ready (CPU via OpenVINO EP, {version})")
    else:
        print("  CPU only (plain ONNX Runtime). Either:")
        print("    GPU   : pip uninstall -y onnxruntime && pip install onnxruntime-gpu")
        if platform.system() == "Windows":
            print("            install CUDA 12.x + cuDNN 9 (add their bin dirs to PATH), restart the shell")
        print("    Intel CPU/iGPU (faster, no GPU needed):")
        print("            pip uninstall -y onnxruntime && pip install -r requirements-openvino.txt")
        print("  Then re-run this script; `python scripts/bench_providers.py` measures the gain.")

    hr("active ALPR config")
    print(f"  ALPR_PROVIDER = {os.environ.get('ALPR_PROVIDER', '(unset -> auto)')}")
    print(f"  ALPR_TRT_CACHE = {os.environ.get('ALPR_TRT_CACHE', 'data/trt-cache')}")
    print(f"  ALPR_OV_DEVICE = {os.environ.get('ALPR_OV_DEVICE', 'CPU')}")
    print(f"  ALPR_OV_CACHE  = {os.environ.get('ALPR_OV_CACHE', 'data/ov-cache')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
