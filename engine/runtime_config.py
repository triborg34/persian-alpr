"""Runtime options shared by the launcher window and the dashboard settings.

Two knobs decide where the models run:

    ort_provider   auto | cpu | cuda | openvino   ONNX Runtime EP  (ONNX models)
    torch_device   auto | cuda | cpu              device for PyTorch (.pt) models

They can be set from two places, and both write ``data/runtime.json`` so the
launcher and the dashboard always show the same thing. Precedence, highest first:

    1. the dashboard setting, when it is not "auto"  (SQLite, applied live)
    2. ALPR_PROVIDER / ALPR_TORCH_DEVICE              (server --provider, launcher env)
    3. data/runtime.json                              (launcher window, dashboard)
    4. "auto"
"""
from __future__ import annotations

import json
import os

ORT_PROVIDERS = ("auto", "cpu", "cuda", "openvino")
TORCH_DEVICES = ("auto", "cuda", "cpu")


def data_dir() -> str:
    """The data folder next to the program (same one the database lives in)."""
    db = os.environ.get("ALPR_DB", "").strip()
    if db:
        return os.path.dirname(os.path.abspath(db))
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "data"))


def runtime_file() -> str:
    return os.path.join(data_dir(), "runtime.json")


def read_runtime_file() -> dict:
    try:
        with open(runtime_file(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


SETTING_KEYS = ("ort_provider", "torch_device", "det_model", "ocr_model")


def write_runtime_file(provider: str | None = None, torch_device: str | None = None,
                       det_model: str | None = None, ocr_model: str | None = None) -> None:
    """Persist the launcher/dashboard choice so both windows show the same state."""
    current = read_runtime_file()
    if provider is not None:
        current["ort_provider"] = provider if provider in ORT_PROVIDERS else "auto"
    if torch_device is not None:
        current["torch_device"] = torch_device if torch_device in TORCH_DEVICES else "auto"
    if det_model is not None:
        current["det_model"] = det_model
    if ocr_model is not None:
        current["ocr_model"] = ocr_model
    try:
        os.makedirs(os.path.dirname(runtime_file()), exist_ok=True)
        with open(runtime_file(), "w", encoding="utf-8") as f:
            json.dump(current, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def apply_launcher_settings(store) -> dict:
    """Copy the launcher's last choice (data/runtime.json) into the settings store.

    Called once at server start: the launcher wrote the models/runtime it was
    started with, so the dashboard shows (and keeps) exactly that.
    """
    pending = read_runtime_file()
    patch = {k: str(pending[k]) for k in SETTING_KEYS if str(pending.get(k) or "").strip()}
    if not patch:
        return {}
    current = store.get()
    changed = {k: v for k, v in patch.items() if str(current.get(k)) != v}
    if changed:
        store.update(changed)
        print(f"[alpr] settings taken from the launcher: {changed}")
    return changed


def _pick(setting: str | None, env_name: str, file_key: str, allowed: tuple) -> str:
    value = (setting or "auto").strip().lower()
    if value and value != "auto" and value in allowed:
        return value
    env = os.environ.get(env_name, "").strip().lower()
    if env and env != "auto":
        env = {"ov": "openvino", "intel": "openvino", "openvino-gpu": "openvino"}.get(env, env)
        if env in allowed:
            return env
    file_value = str(read_runtime_file().get(file_key) or "").strip().lower()
    if file_value and file_value != "auto" and file_value in allowed:
        return file_value
    return "auto"


def resolve_provider(setting: str | None) -> str:
    return _pick(setting, "ALPR_PROVIDER", "ort_provider", ORT_PROVIDERS)


def resolve_torch_device(setting: str | None) -> str:
    return _pick(setting, "ALPR_TORCH_DEVICE", "torch_device", TORCH_DEVICES)
