"""Reader (OCR) model catalog + factory so the dashboard can switch models.

Every reader exposes the same interface:

    read(crop, variant=0) -> PlateRead
    read_best(crop, min_conf) -> PlateRead
    providers -> list[str]

Switching is live: `ALPREngine.set_ocr_model(id)` swaps the reader in place and
keeps the previous one if the new model cannot be loaded (a missing dependency
must never break a running camera).
"""
from __future__ import annotations

import os
import threading
from typing import Any, Dict, List, Optional

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
HEZAR_DIR = os.path.join(ROOT, "models", "hezar")


def _models_dir() -> str:
    return os.environ.get("ALPR_MODELS", os.path.join(ROOT, "models"))


def offline_mode() -> bool:
    """ALPR_OFFLINE=1 (or HF_HUB_OFFLINE=1) forbids any network access."""
    return any(
        os.environ.get(k, "").strip().lower() in ("1", "true", "yes")
        for k in ("ALPR_OFFLINE", "HF_HUB_OFFLINE")
    )


def packed(model_id: str) -> Optional[str]:
    """Path of a model file shipped in ``models/`` (the user-supplied ONNX ones)."""
    m = _BY_ID.get(model_id) or {}
    fname = m.get("file")
    if not fname:
        return None
    p = os.path.join(os.path.abspath(_models_dir()), fname)
    if os.path.exists(p) and os.path.getsize(p) > 1024:
        return p
    return None


def local_path(model_id: str) -> Optional[str]:
    """Directory of a previously fetched model (scripts/fetch_hezar.py), if valid."""
    d = os.path.join(HEZAR_DIR, model_id)
    if not os.path.isdir(d):
        return None
    files = os.listdir(d)
    weights = any(f in files for f in ("model.pt", "model.safetensors", "pytorch_model.bin"))
    config = any(f in files for f in ("model_config.yaml", "config.yaml", "config.json"))
    return d if (weights and config) else None

CATALOG: List[Dict[str, Any]] = [
    {
        "id": "platrix",
        "label": "Platrix CRNN — ONNX (پیش‌فرض)",
        "kind": "onnx",
        "runtime": "onnxruntime",
        "repo": "Dibachain/Platrix",
        "size_mb": 9,
        "speed_ms": "30-60",
        "note": "سبک، بدون PyTorch. آموزش‌دیده روی فریم‌های واقعی گیت/جاده.",
        "recommended": True,
    },
    {
        "id": "chars_v26",
        "label": "CharsV26 — آشکارساز کاراکتر ONNX (پلاک + حروف)",
        "kind": "chars",
        "runtime": "onnxruntime",
        "repo": "chars_best_v26.onnx (محلی)",
        "file": "chars_best_v26.onnx",
        "size_mb": 38,
        "speed_ms": "40-90",
        "note": "کاراکتر به کاراکتر روی قاب کامل تشخیص می‌دهد؛ روی پلاک‌های بزرگ و واضح دقیق‌تر از CRNN است.",
        "recommended": False,
    },
    {
        "id": "chars_v26_pt",
        "label": "CharsV26 — آشکارساز کاراکتر، PyTorch (.pt)",
        "kind": "chars_pt",
        "runtime": "torch",
        "repo": "chars_best_v26.pt (محلی)",
        "file": "chars_best_v26.pt",
        "size_mb": 40,
        "speed_ms": "20-60 روی GPU",
        "note": "همان CharsV26 با وزن .pt؛ روی torch اجرا می‌شود (نیازمند ultralytics). دستگاه از «دستگاه مدل‌های PyTorch» انتخاب می‌شود.",
        "recommended": False,
    },
    {
        "id": "chars_v26_ov",
        "label": "CharsV26 — کاراکتر، OpenVINO IR (ultralytics)",
        "kind": "chars_ov",
        "runtime": "ultralytics + openvino",
        "repo": "chars_best_v26_openvino_model/ (محلی)",
        "dir": "chars_best_v26_openvino_model",
        "size_mb": 38,
        "speed_ms": "15-45 روی CPU اینتل",
        "note": "پوشه OpenVINO IR که ultralytics ساخته؛ روی CPU/GPU/NPU اینتل اجرا می‌شود (ALPR_OV_DEVICE).",
        "recommended": False,
    },
    {
        "id": "hezar_plate",
        "label": "Hezar CRNN پلاک فارسی v2 — PyTorch",
        "kind": "hezar",
        "runtime": "torch+hezar",
        "repo": "hezarai/crnn-fa-license-plate-recognition-v2",
        "size_mb": 45,
        "speed_ms": "25-55",
        "note": "دقت هم‌سطح Platrix و در نمونه جهش‌یافته بهتر؛ نیازمند torch (حدود ۱ گیگ).",
        "recommended": False,
    },
    {
        "id": "hezar_base",
        "label": "Hezar CRNN فارسی عمومی v2 — PyTorch",
        "kind": "hezar",
        "runtime": "torch+hezar",
        "repo": "hezarai/crnn-base-fa-v2",
        "size_mb": 45,
        "speed_ms": "20-40",
        "note": "متن چاپی فارسی، نه مخصوص پلاک: روی پلاک رقم اضافه/کم می‌کند. فقط برای آزمایش.",
        "recommended": False,
    },
]

_BY_ID = {m["id"]: m for m in CATALOG}
DEFAULT_MODEL = "platrix"

# Plate detector (box finder) models, selectable in the same Settings page.
DETECTOR_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "platrix_yolo8",
        "label": "Platrix YOLOv8 — ONNX (پیش‌فرض)",
        "kind": "onnx",
        "runtime": "onnxruntime",
        "repo": "Dibachain/Platrix",
        "file": "plate_yolo.onnx",
        "fallback_file": "plate_yolo_fallback.onnx",
        "size_mb": 13,
        "note": "سبک؛ در کنارش مدل پشتیبان برای شب/کامیون هست.",
        "recommended": True,
    },
    {
        "id": "yolo11_plate",
        "label": "YOLO11n — پلاک (plate_det_model)",
        "kind": "onnx",
        "runtime": "onnxruntime",
        "repo": "plate_det_model.onnx (محلی)",
        "file": "plate_det_model.onnx",
        "size_mb": 11,
        "note": "YOLO11n تک‌کلاسه؛ جعبه‌های دقیق‌تر روی پلاک‌های کوچک. مدل پشتیبان ندارد.",
        "recommended": False,
    },
    {
        "id": "yolo11_plate_pt",
        "label": "YOLO11n — پلاک، PyTorch (.pt)",
        "kind": "torch",
        "runtime": "torch",
        "repo": "plate_det_model.pt (محلی)",
        "file": "plate_det_model.pt",
        "size_mb": 11,
        "note": "همان detector با وزن .pt؛ روی torch و CUDA/CPU اجرا می‌شود (نیازمند ultralytics).",
        "recommended": False,
    },
    {
        "id": "yolo11_plate_ov",
        "label": "YOLO11n — پلاک، OpenVINO IR (ultralytics)",
        "kind": "ov",
        "runtime": "ultralytics + openvino",
        "repo": "plate_det_model_openvino_model/ (محلی)",
        "dir": "plate_det_model_openvino_model",
        "size_mb": 11,
        "note": "پوشه OpenVINO IR؛ روی CPU/GPU/NPU اینتل اجرا می‌شود (ALPR_OV_DEVICE).",
        "recommended": False,
    },
]
_DET_BY_ID = {m["id"]: m for m in DETECTOR_CATALOG}
DEFAULT_DETECTOR = "platrix_yolo8"

# Vehicle gate: a COCO detector used to find cars first, so the plate search runs
# on native-resolution crops. Optional — the pipeline works without it.
VEHICLE_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "yolov8n_vehicles",
        "label": "YOLOv8n COCO — خودرو/اتوبوس/کامیون",
        "kind": "onnx",
        "runtime": "onnxruntime",
        "repo": "yolov8n_vehicles.onnx (محلی)",
        "file": "yolov8n_vehicles.onnx",
        "classes": [2, 5, 7],
        "size_mb": 13,
        "note": "اول خودرو را پیدا می‌کند، بعد پلاک را داخل کادر خودرو و با رزولوشن کامل می‌خواند.",
    },
]
DEFAULT_VEHICLE = "yolov8n_vehicles"
_CACHE: Dict[str, Any] = {}
_LOCK = threading.Lock()


OV_DETECTOR = "yolo11_plate_ov"
OV_READER = "chars_v26_ov"


def prefer_ov_models(det_model: str | None, ocr_model: str | None) -> tuple[str | None, str | None]:
    """When the runtime is OpenVINO, use the *_openvino_model exports if they are installed.

    Called when the provider is ``openvino`` (launcher ONNX list or the dashboard
    setting): an ONNX model chosen in Settings is swapped for its OpenVINO-IR
    twin, so selecting OpenVINO in the launcher really runs the OpenVINO files.
    If the folders or ultralytics/openvino are missing nothing changes.
    """
    det, ocr = det_model, ocr_model
    onnx_detectors = {"platrix_yolo8", "yolo11_plate", DEFAULT_DETECTOR}
    onnx_readers = {"platrix", "chars_v26", DEFAULT_MODEL}
    if (det_model in onnx_detectors or not det_model) and detector_available(OV_DETECTOR)[0]:
        det = OV_DETECTOR
    if (ocr_model in onnx_readers or not ocr_model) and available(OV_READER)[0]:
        ocr = OV_READER
    return det, ocr


def model_ids() -> List[str]:
    return [m["id"] for m in CATALOG]


def spec(model_id: str) -> Optional[Dict[str, Any]]:
    return _BY_ID.get(model_id)


def available(model_id: str) -> tuple[bool, str]:
    """(is it usable right now?, reason when it is not)."""
    m = _BY_ID.get(model_id)
    if not m:
        return False, "مدل ناشناخته"
    if m["kind"] in ("onnx", "chars"):
        from .ort_providers import onnxruntime_available

        if not onnxruntime_available():
            return False, "onnxruntime نصب نیست — pip install -r requirements.txt"
    if m["kind"] == "onnx":
        return True, ""
    if m["kind"] == "chars":
        if not packed(model_id):
            return False, f"فایل {m.get('file')} در models/ نیست"
        labels = os.path.join(os.path.dirname(packed(model_id) or ""), "chars_v26.labels.json")
        if not os.path.exists(labels):
            return False, "chars_v26.labels.json در models/ نیست"
        return True, ""
    if m["kind"] == "chars_pt":
        from .torch_models import ultralytics_available

        if not ultralytics_available():
            return False, "ultralytics/torch نصب نیست (pip install -r requirements-torch.txt)"
        path = os.path.join(os.path.abspath(_models_dir()), m.get("file") or "")
        if not (os.path.exists(path) and os.path.getsize(path) > 1024):
            return False, f"فایل {m.get('file')} در models/ نیست"
        labels = os.path.join(os.path.dirname(path), "chars_v26.labels.json")
        if not os.path.exists(labels):
            return False, "chars_v26.labels.json در models/ نیست"
        return True, ""
    if m["kind"] == "chars_ov":
        from .torch_models import openvino_available, ultralytics_available

        if not ultralytics_available():
            return False, "ultralytics/torch نصب نیست (pip install -r requirements-torch.txt)"
        if not openvino_available():
            return False, "بسته openvino نصب نیست (pip install openvino)"
        folder = os.path.join(os.path.abspath(_models_dir()), m.get("dir") or "")
        if not os.path.isdir(folder) or not any(f.endswith(".xml") for f in os.listdir(folder)):
            return False, f"پوشه {m.get('dir')} در models/ نیست"
        labels = os.path.join(os.path.abspath(_models_dir()), "chars_v26.labels.json")
        if not os.path.exists(labels):
            return False, "chars_v26.labels.json در models/ نیست"
        return True, ""

    from .hezar_reader import hezar_available

    if not hezar_available():
        return False, "torch/hezar نصب نیست (requirements-hezar.txt)"
    if local_path(model_id):
        return True, ""
    if offline_mode():
        return False, "حالت آفلاین روشن است و این مدل دانلود نشده (scripts/fetch_hezar.py)"
    return True, ""


def source_of(model_id: str) -> str:
    m = _BY_ID.get(model_id) or {}
    if m.get("kind") == "chars":
        return "local" if packed(model_id) else "missing"
    if m.get("kind") == "chars_pt":
        path = os.path.join(os.path.abspath(_models_dir()), m.get("file") or "")
        return "local" if (os.path.exists(path) and os.path.getsize(path) > 1024) else "missing"
    if m.get("kind") == "chars_ov":
        folder = os.path.join(os.path.abspath(_models_dir()), m.get("dir") or "")
        return "local" if os.path.isdir(folder) else "missing"
    if m.get("kind") != "hezar":
        return "bundled"
    return "local" if local_path(model_id) else "hub"


def detector_ids() -> List[str]:
    return [m["id"] for m in DETECTOR_CATALOG]


def detector_spec(model_id: str) -> Optional[Dict[str, Any]]:
    return _DET_BY_ID.get(model_id)


def detector_available(model_id: str) -> tuple[bool, str]:
    m = _DET_BY_ID.get(model_id)
    if not m:
        return False, "مدل تشخیص ناشناخته"
    if m.get("kind") in ("onnx", None):
        from .ort_providers import onnxruntime_available

        if not onnxruntime_available():
            return False, "onnxruntime نصب نیست — pip install -r requirements.txt"
    if m.get("kind") == "torch":
        from .torch_models import ultralytics_available

        if not ultralytics_available():
            return False, "ultralytics/torch نصب نیست (pip install -r requirements-torch.txt)"
    if m.get("kind") == "ov":
        from .torch_models import openvino_available, ultralytics_available

        if not ultralytics_available():
            return False, "ultralytics/torch نصب نیست (pip install -r requirements-torch.txt)"
        if not openvino_available():
            return False, "بسته openvino نصب نیست (pip install openvino)"
        folder = os.path.join(os.path.abspath(_models_dir()), m.get("dir") or "")
        if not os.path.isdir(folder) or not any(f.endswith(".xml") for f in os.listdir(folder)):
            return False, f"پوشه {m.get('dir')} در models/ نیست"
        return True, ""
    p = os.path.join(os.path.abspath(_models_dir()), m["file"])
    if not os.path.exists(p) or os.path.getsize(p) < 1024:
        return False, f"فایل {m['file']} در models/ نیست"
    return True, ""


def detector_catalog() -> List[Dict[str, Any]]:
    out = []
    for m in DETECTOR_CATALOG:
        ok, why = detector_available(m["id"])
        out.append({**m, "available": ok, "reason": why})
    return out


def vehicle_ids() -> List[str]:
    return [m["id"] for m in VEHICLE_CATALOG]


def vehicle_path(model_id: str = "") -> Optional[str]:
    """Path of the vehicle-gate ONNX, or None when it is not installed."""
    m = next((x for x in VEHICLE_CATALOG if x["id"] == (model_id or DEFAULT_VEHICLE)), None)
    if not m:
        return None
    p = os.path.join(os.path.abspath(_models_dir()), m["file"])
    if os.path.exists(p) and os.path.getsize(p) > 1024:
        return p
    return None


def vehicle_catalog() -> List[Dict[str, Any]]:
    return [
        {
            **m,
            "available": vehicle_path(m["id"]) is not None,
            "reason": "" if vehicle_path(m["id"]) else f"فایل {m['file']} در models/ نیست",
        }
        for m in VEHICLE_CATALOG
    ]


def detector_paths(model_id: str) -> tuple[str, Optional[str]]:
    """(primary, fallback) model paths for a detector id; falls back to the default."""
    m = _DET_BY_ID.get(model_id) or _DET_BY_ID[DEFAULT_DETECTOR]
    root = os.path.abspath(_models_dir())
    if m.get("kind") == "ov":                       # an OpenVINO IR folder, no fallback
        return os.path.join(root, m["dir"]), None
    primary = os.path.join(root, m["file"])
    fb_name = m.get("fallback_file")
    fb = os.path.join(root, fb_name) if fb_name else None
    if fb and not os.path.exists(fb):
        fb = None
    return primary, fb


def catalog() -> List[Dict[str, Any]]:
    out = []
    for m in CATALOG:
        ok, why = available(m["id"])
        out.append(
            {
                **m,
                "available": ok,
                "reason": why,
                "source": source_of(m["id"]),
                "offline_ready": bool(local_path(m["id"])) if m["kind"] == "hezar" else True,
            }
        )
    return out


def build(model_id: str, model_dir: str, threads: int = 0, device: str | None = None,
          provider: str | None = None):
    """Return a cached reader instance for `model_id`.

    device   : "auto" | "cuda" | "cpu" — torch models (.pt / hezar)
    provider : "auto" | "cpu" | "cuda" | "openvino" — onnxruntime models
    """
    model_id = model_id if model_id in _BY_ID else DEFAULT_MODEL
    key = (model_id, device or "auto", provider or "auto")
    with _LOCK:
        if key in _CACHE:
            return _CACHE[key]

        m = _BY_ID[model_id]
        if m["kind"] == "onnx":
            from .reader import PlateReader

            reader = PlateReader(f"{model_dir}/ocr_crnn.onnx", f"{model_dir}/ocr_crnn.labels.json",
                                 threads, provider=provider)
        elif m["kind"] == "chars":
            from .chars_reader import CharsPlateReader

            path = packed(model_id)
            if not path:
                raise FileNotFoundError(f"{m.get('file')} is missing from {model_dir}")
            labels = os.path.join(os.path.dirname(path), "chars_v26.labels.json")
            reader = CharsPlateReader(path, labels, threads, provider=provider)
        elif m["kind"] == "chars_pt":
            from .torch_models import TorchCharsReader

            path = os.path.join(os.path.abspath(_models_dir()), m.get("file") or "")
            if not (os.path.exists(path) and os.path.getsize(path) > 1024):
                raise FileNotFoundError(f"{m.get('file')} is missing from {_models_dir()}")
            labels = os.path.join(os.path.dirname(path), "chars_v26.labels.json")
            reader = TorchCharsReader(path, labels, device=device or "auto")
        elif m["kind"] == "chars_ov":
            from .torch_models import TorchCharsReader

            folder = os.path.join(os.path.abspath(_models_dir()), m.get("dir") or "")
            if not os.path.isdir(folder):
                raise FileNotFoundError(f"{m.get('dir')} is missing from {_models_dir()}")
            labels = os.path.join(os.path.abspath(_models_dir()), "chars_v26.labels.json")
            reader = TorchCharsReader(folder, labels, device=device or "auto")
        else:
            from .hezar_reader import HezarPlateReader

            local = local_path(model_id)
            reader = HezarPlateReader(m["repo"], local_dir=local)
        _CACHE[key] = reader
        print(f"[alpr] ocr model = {model_id} ({m['repo']}) on {getattr(reader, 'providers', ['?'])}")
        return reader


def preload(model_id: str, model_dir: str, threads: int = 0, device: str | None = None,
            provider: str | None = None) -> bool:
    """Try to build a reader without raising (used when settings change)."""
    try:
        build(model_id, model_dir, threads, device=device, provider=provider)
        return True
    except Exception as exc:  # pragma: no cover - depends on local install
        print(f"[alpr] cannot load ocr model {model_id}: {exc}")
        return False


def detector_build(model_id: str, threads: int = 0, device: str | None = None,
                   provider: str | None = None):
    """Build the plate detector for `model_id`: ONNX on onnxruntime or .pt on torch."""
    m = _DET_BY_ID.get(model_id) or _DET_BY_ID[DEFAULT_DETECTOR]
    primary, fallback = detector_paths(m["id"])
    if m.get("kind") in ("torch", "ov"):
        from .torch_models import TorchPlateDetector

        return TorchPlateDetector(primary, device=device or "auto", threads=threads)
    from .detector import PlateDetector

    return PlateDetector(primary, fallback_path=fallback, threads=threads, provider=provider)
