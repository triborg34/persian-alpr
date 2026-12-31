"""ONNX Runtime execution-provider selection: CPU today, TensorRT/GPU when present.

The whole engine goes through `make_session()`, so moving to a GPU box is a
matter of setting one environment variable — no code changes, no re-export.

    ALPR_PROVIDER=auto       # default: TensorRT -> CUDA -> OpenVINO -> CPU
    ALPR_PROVIDER=tensorrt   # force TensorRT (falls back to CPU if missing)
    ALPR_PROVIDER=cuda       # force CUDA
    ALPR_PROVIDER=openvino   # force the OpenVINO EP (Intel CPU, iGPU or NPU)
    ALPR_PROVIDER=cpu        # force CPU

OpenVINO notes
--------------
* Needs `pip install onnxruntime-openvino` **instead of** `onnxruntime` (both ship
  the same `onnxruntime` module, so only one may be installed). It is a drop-in:
  no model conversion, no code change — the EP compiles the same ONNX graph for
  the Intel CPU and is typically 1.5-2.5x faster than the plain CPU EP here.
* `onnxruntime-gpu` does not contain it; on a CUDA box TensorRT/CUDA still win.
* ``ALPR_OV_DEVICE`` picks the device (``CPU`` by default, ``GPU`` for the Intel
  iGPU, ``NPU``, or ``AUTO:GPU,CPU``). The compiled graph is cached in
  ``ALPR_OV_CACHE`` so a restart does not pay the compile cost again.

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

try:                                    # the .pt / OpenVINO-IR models work without it
    import onnxruntime as ort
except ImportError:                    # reported where a session is built
    ort = None                         # type: ignore[assignment]

_cached: dict[str, Any] = {}

ONNXRUNTIME_HINT = (
    "onnxruntime نصب نیست — ONNX models need it: "
    "pip install -r requirements.txt  (or base windows: .venv\\Scripts\\python -m pip install -r requirements.txt)"
)


def onnxruntime_available() -> bool:
    return ort is not None


def _need_ort() -> None:
    if ort is None:
        raise RuntimeError(ONNXRUNTIME_HINT)


def _trt_cache_dir() -> str:
    path = os.environ.get(
        "ALPR_TRT_CACHE",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "trt-cache"),
    )
    os.makedirs(path, exist_ok=True)
    return path


OPENVINO = "OpenVINOExecutionProvider"


def _ov_cache_dir() -> str:
    path = os.environ.get(
        "ALPR_OV_CACHE",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "ov-cache"),
    )
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        pass  # read-only install: OpenVINO just recompiles on every start
    return path


def _flag(name: str, default: str = "0") -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


def _positive_int(name: str) -> str:
    """Provider options are strings; a blank/garbage env var means 'leave it to OpenVINO'."""
    raw = os.environ.get(name, "").strip()
    return str(int(raw)) if raw.isdigit() and int(raw) > 0 else ""


def openvino_options() -> dict:
    """Provider options for the OpenVINO EP, every one overridable from the environment.

    All OpenVINO devices (CPU, GPU, NPU) take the same option dict; only
    ``device_type`` differs, so a box can be switched between them without a code
    change. Numeric values are passed as strings, which is what ORT validates.
    """
    opts: dict = {
        "device_type": (os.environ.get("ALPR_OV_DEVICE", "CPU").strip() or "CPU"),
        "cache_dir": _ov_cache_dir(),
    }
    threads = _positive_int("ALPR_OV_THREADS")
    if threads:
        opts["num_of_threads"] = threads
    streams = _positive_int("ALPR_OV_STREAMS")
    if streams:
        opts["num_streams"] = streams
    precision = os.environ.get("ALPR_OV_PRECISION", "").strip().upper()
    if precision in ("FP32", "FP16", "ACCURACY"):
        opts["precision"] = precision
    if _flag("ALPR_OV_STATIC_SHAPES"):
        # the plates models are fixed-shape; turning the dynamic path off lets
        # OpenVINO compile one static graph instead of an upper-bound one
        opts["disable_dynamic_shapes"] = "true"
    extra = os.environ.get("ALPR_OV_CONFIG", "").strip()
    if extra:
        import json

        try:
            json.loads(extra)  # ORT wants a JSON *string* here: validate, then pass through
            opts["load_config"] = extra
        except ValueError:
            print(f"[alpr] ALPR_OV_CONFIG is not valid JSON, ignoring: {extra[:60]}")
    return opts


def provider_chain(want: str | None = None) -> List[Tuple[str, dict]]:
    """Return [(provider, options), ...] in preference order, CPU always last.

    ``want`` overrides the ``ALPR_PROVIDER`` environment variable: the dashboard
    setting (`ort_provider`) calls this per model family, so the ONNX models can
    run on CUDA while they were started with a different env value.
    """
    want = (want if want is not None else os.environ.get("ALPR_PROVIDER", "auto")).strip().lower()
    want = {"ov": "openvino", "intel": "openvino", "openvino-gpu": "openvino"}.get(want, want)
    want = {"ov": "openvino", "intel": "openvino", "openvino-gpu": "openvino"}.get(want, want)
    if want == "cpu":
        return [("CPUExecutionProvider", {})]

    avail = set(ort.get_available_providers()) if ort is not None else set()
    chain: List[Tuple[str, dict]] = []

    import platform

    # if want in ("auto", "tensorrt", "trt") and "TensorrtExecutionProvider" in avail:
    #     fp16 = os.environ.get("ALPR_TRT_FP16", "1") not in ("0", "false", "False")
    #     cache = _trt_cache_dir()
    #     chain.append(
    #         (
    #             "TensorrtExecutionProvider",
    #             {
    #                 "trt_fp16_enable": fp16,
    #                 "trt_engine_cache_enable": True,
    #                 "trt_engine_cache_path": cache,
    #                 "trt_timing_cache_enable": True,
    #                 "trt_builder_optimization_level": int(os.environ.get("ALPR_TRT_OPT_LEVEL", "3")),
    #                 "trt_max_workspace_size": int(
    #                     float(os.environ.get("ALPR_TRT_WORKSPACE_GB", "2")) * (1 << 30)
    #                 ),
    #                 "trt_dump_ep_context_model": False,
    #                 "device_id": 0,
    #                 "trt_cuda_graph_enable": os.environ.get("ALPR_TRT_CUDA_GRAPH", "0") == "1",
    #             },
    #         )
    #     )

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

    if want in ("auto", "openvino") and OPENVINO in avail:
        chain.append((OPENVINO, openvino_options()))

    chain.append(("CPUExecutionProvider", {}))
    _ = platform  # keep import cheap/quiet
    return chain


_dlls_loaded = False


def preload_gpu_dlls() -> None:
    """Windows: load the CUDA/cuDNN DLLs that came from the ``nvidia-*`` pip wheels.

    ``pip install "onnxruntime-gpu[cuda,cudnn]"`` puts cuBLAS/cuDNN inside
    site-packages instead of into PATH, and ORT >= 1.21 can load them for us -
    without it the CUDA EP is advertised but fails to initialise and the session
    silently lands on CPU. Linux finds the same libraries through
    LD_LIBRARY_PATH/RPATH, so this is a no-op there.
    """
    global _dlls_loaded
    if _dlls_loaded or os.name != "nt":
        return
    _dlls_loaded = True
    if not _flag("ALPR_PRELOAD_DLLS", "1"):
        return
    if ort is None:
        return
    fn = getattr(ort, "preload_dlls", None)
    if not callable(fn):
        return
    try:
        fn()
    except Exception as exc:  # no nvidia wheels installed / not a GPU build
        print(f"[alpr] preload_dlls skipped: {str(exc)[:160]}")


def make_session(model_path: str, threads: int = 0, provider: str | None = None):
    """Create an InferenceSession using the best available provider."""
    _need_ort()
    chain = provider_chain(provider)
    if chain and ("CUDA" in chain[0][0] or "Tensorrt" in chain[0][0]):
        preload_gpu_dlls()
    providers = [p for p, _ in chain]
    # One options dict per provider, in the same order: ORT rejects a list whose
    # length differs from `providers`. Dropping the empty CPU dict (as this code
    # used to) therefore made every TensorRT/CUDA build fall silently back to CPU.
    provider_options = [dict(o) for _, o in chain]

    key = f"{model_path}|{threads}|{','.join(providers)}|{','.join(sorted(k for p in provider_options for k in p))}"
    if key in _cached:
        return _cached[key]

    so = ort.SessionOptions()
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    if threads:
        so.intra_op_num_threads = threads
        so.inter_op_num_threads = max(1, threads // 2)
    if os.environ.get("ALPR_ORT_LOG", "0") == "1":
        so.log_severity_level = 1

    kwargs: dict = {"providers": providers}
    if any(provider_options):
        kwargs["provider_options"] = provider_options

    try:
        sess = ort.InferenceSession(model_path, so, **kwargs)
    except Exception as exc:
        # A broken TRT/CUDA/OpenVINO install must never take the service down,
        # but it must not be silent either — say which EP was dropped and why.
        print(
            f"[alpr] {os.path.basename(model_path)}: {providers[0]} failed "
            f"({str(exc)[:160]}) — falling back to CPU"
        )
        sess = ort.InferenceSession(model_path, so, providers=["CPUExecutionProvider"])

    _cached[key] = sess
    print(f"[alpr] {os.path.basename(model_path)} -> {sess.get_providers()[0]}")
    return sess


def active_providers(want: str | None = None) -> dict:
    """Small status blob for /api/health."""
    chain = provider_chain(want) if want is not None else provider_chain()
    sessions = {}
    for key, sess in _cached.items():
        sessions[os.path.basename(key.split("|")[0])] = sess.get_providers()
    return {
        "requested": want if want is not None else os.environ.get("ALPR_PROVIDER", "auto"),
        "onnxruntime": ort is not None,
        "available": ort.get_available_providers() if ort is not None else [],
        "chain": [p for p, _ in chain],
        "sessions": sessions,
        # gpu_chain is true as soon as the *chain* has a GPU EP, even before a
        # session exists; `gpu` only says what the sessions actually got.
        "gpu_chain": any("TensorRT" in name or "CUDA" in name for name, _ in chain),
        "gpu": any("TensorRT" in p or "CUDA" in p for ps in sessions.values() for p in ps),
        "openvino": any(OPENVINO in p for ps in sessions.values() for p in ps),
        "openvino_device": os.environ.get("ALPR_OV_DEVICE", "CPU"),
        "ort_version": getattr(ort, "__version__", "") if ort is not None else "",
    }


def warmup(model_path: str, shape: tuple, threads: int = 0) -> str:
    """Run one dummy inference so TensorRT engines are built/cached up front."""
    import numpy as np

    sess = make_session(model_path, threads)
    x = np.zeros(shape, dtype=np.float32)
    sess.run(None, {sess.get_inputs()[0].name: x})
    return sess.get_providers()[0]
