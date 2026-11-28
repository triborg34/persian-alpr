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


def offline_mode() -> bool:
    """ALPR_OFFLINE=1 (or HF_HUB_OFFLINE=1) forbids any network access."""
    return any(
        os.environ.get(k, "").strip().lower() in ("1", "true", "yes")
        for k in ("ALPR_OFFLINE", "HF_HUB_OFFLINE")
    )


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
_CACHE: Dict[str, Any] = {}
_LOCK = threading.Lock()


def model_ids() -> List[str]:
    return [m["id"] for m in CATALOG]


def spec(model_id: str) -> Optional[Dict[str, Any]]:
    return _BY_ID.get(model_id)


def available(model_id: str) -> tuple[bool, str]:
    """(is it usable right now?, reason when it is not)."""
    m = _BY_ID.get(model_id)
    if not m:
        return False, "مدل ناشناخته"
    if m["kind"] == "onnx":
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
    if m.get("kind") != "hezar":
        return "bundled"
    return "local" if local_path(model_id) else "hub"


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


def build(model_id: str, model_dir: str, threads: int = 0):
    """Return a cached reader instance for `model_id`."""
    model_id = model_id if model_id in _BY_ID else DEFAULT_MODEL
    with _LOCK:
        if model_id in _CACHE:
            return _CACHE[model_id]

        m = _BY_ID[model_id]
        if m["kind"] == "onnx":
            from .reader import PlateReader

            reader = PlateReader(f"{model_dir}/ocr_crnn.onnx", f"{model_dir}/ocr_crnn.labels.json", threads)
        else:
            from .hezar_reader import HezarPlateReader

            local = local_path(model_id)
            reader = HezarPlateReader(m["repo"], local_dir=local)
        _CACHE[model_id] = reader
        print(f"[alpr] ocr model = {model_id} ({m['repo']})")
        return reader


def preload(model_id: str, model_dir: str, threads: int = 0) -> bool:
    """Try to build a reader without raising (used when settings change)."""
    try:
        build(model_id, model_dir, threads)
        return True
    except Exception as exc:  # pragma: no cover - depends on local install
        print(f"[alpr] cannot load ocr model {model_id}: {exc}")
        return False
