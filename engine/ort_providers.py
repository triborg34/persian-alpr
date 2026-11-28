"""ONNX Runtime execution-provider selection: CPU today, TensorRT/GPU when present.

The whole engine goes through `make_session()`, so moving to a GPU box is a
matter of setting one environment variable — no code changes, no re-export.

    ALPR_PROVIDER=auto       # default: TensorRT -> CUDA -> CPU, first available
    ALPR_PROVIDER=tensorrt   # force TensorRT (falls back to CPU if missing)
    ALPR_PROVIDER=cuda       # force CUDA
    ALPR_PROVIDER=cpu        # force CPU

TensorRT notes
--------------
* Requires an ONNX Runtime build with the TensorRT EP, i.e.
  `pip install onnxruntime-gpu` (or the TensorRT drop from NVIDIA) together with
  CUDA + cuDNN + TensorRT libs on the box. `pip install onnxruntime` has no TRT EP.
* Engines are compiled on first load per (model, shape, precision) and cached in
  `ALPR_TRT_CACHE` (default `data/trt-cache`). The first run of a model is slow
  (seconds to a minute); later runs load the cached plan instantly.
* FP16 is enabled by default when the GPU supports it; set `ALPR_TRT_FP16=0` to
  force FP32 (needed for a few older cards).
"""
from __future__ import annotations

import os
from typing import Any, List, Tuple

import onnxruntime as ort

_cached: dict[str, Any] = {}


def _trt_cache_dir() -> str:
    path = os.environ.get(
        "ALPR_TRT_CACHE",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "trt-cache"),
    )
    os.makedirs(path, exist_ok=True)
    return path


def provider_chain() -> List[Tuple[str, dict]]:
    """Return [(provider, options), ...] in preference order, CPU always last."""
    want = os.environ.get("ALPR_PROVIDER", "auto").strip().lower()
    if want == "cpu":
        return [("CPUExecutionProvider", {})]

    avail = set(ort.get_available_providers())
    chain: List[Tuple[str, dict]] = []

    import platform

    if want in ("auto", "tensorrt", "trt") and "TensorrtExecutionProvider" in avail:
        fp16 = os.environ.get("ALPR_TRT_FP16", "1") not in ("0", "false", "False")
        cache = _trt_cache_dir()
        chain.append(
            (
                "TensorrtExecutionProvider",
                {
                    "trt_fp16_enable": fp16,
                    "trt_engine_cache_enable": True,
                    "trt_engine_cache_path": cache,
                    "trt_timing_cache_enable": True,
                    "trt_builder_optimization_level": int(os.environ.get("ALPR_TRT_OPT_LEVEL", "3")),
                    "trt_max_workspace_size": int(
                        float(os.environ.get("ALPR_TRT_WORKSPACE_GB", "2")) * (1 << 30)
                    ),
                    "trt_dump_ep_context_model": False,
                    "device_id": 0,
                    "trt_cuda_graph_enable": os.environ.get("ALPR_TRT_CUDA_GRAPH", "0") == "1",
                },
            )
        )

    if want in ("auto", "cuda", "gpu") and "CUDAExecutionProvider" in avail:
        chain.append(
            (
                "CUDAExecutionProvider",
                {
                    "device_id": 0,
                    "cudnn_conv_algo_search": os.environ.get("ALPR_CUDNN_SEARCH", "EXHAUSTIVE"),
                    "arena_extend_strategy": "kSameAsRequested",
                },
            )
        )

    chain.append(("CPUExecutionProvider", {}))
    _ = platform  # keep import cheap/quiet
    return chain


def make_session(model_path: str, threads: int = 0) -> ort.InferenceSession:
    """Create an InferenceSession using the best available provider."""
    key = f"{model_path}|{threads}"
    if key in _cached:
        return _cached[key]

    so = ort.SessionOptions()
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    if threads:
        so.intra_op_num_threads = threads
        so.inter_op_num_threads = max(1, threads // 2)
    if os.environ.get("ALPR_ORT_LOG", "0") == "1":
        so.log_severity_level = 1

    chain = provider_chain()
    providers = [p for p, _ in chain]
    provider_options = [o for _, o in chain if o] or None

    try:
        sess = ort.InferenceSession(
            model_path, so, providers=providers, provider_options=provider_options
        )
    except Exception:
        # A broken TRT/CUDA install must never take the service down.
        sess = ort.InferenceSession(model_path, so, providers=["CPUExecutionProvider"])

    _cached[key] = sess
    print(f"[alpr] {os.path.basename(model_path)} -> {sess.get_providers()[0]}")
    return sess


def active_providers() -> dict:
    """Small status blob for /api/health."""
    chain = provider_chain()
    sessions = {}
    for key, sess in _cached.items():
        sessions[os.path.basename(key.split("|")[0])] = sess.get_providers()
    return {
        "requested": os.environ.get("ALPR_PROVIDER", "auto"),
        "available": ort.get_available_providers(),
        "chain": [p for p, _ in chain],
        "sessions": sessions,
        "gpu": any("TensorRT" in p or "CUDA" in p for ps in sessions.values() for p in ps),
        "ort_version": ort.__version__,
    }


def warmup(model_path: str, shape: tuple, threads: int = 0) -> str:
    """Run one dummy inference so TensorRT engines are built/cached up front."""
    import numpy as np

    sess = make_session(model_path, threads)
    x = np.zeros(shape, dtype=np.float32)
    sess.run(None, {sess.get_inputs()[0].name: x})
    return sess.get_providers()[0]
