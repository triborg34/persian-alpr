"""Runtime settings: persisted thresholds, hot-applied to running cameras.

Values live in the SQLite `settings` table so they survive restarts, and are
cached in memory so the per-frame hot path never touches the database.
"""
from __future__ import annotations

import threading
from typing import Any, Dict

from backend import db
from engine.free_zones import ZONE_CHOICES, zone_label
from engine.model_registry import (
    DEFAULT_DETECTOR as DEFAULT_DET_MODEL,
    DEFAULT_MODEL as DEFAULT_OCR_MODEL,
    catalog as ocr_catalog,
    detector_catalog,
    detector_ids,
    model_ids as ocr_model_ids,
    vehicle_catalog,
)

# key -> (default, min, max, label, group)
SPEC: Dict[str, Dict[str, Any]] = {
    "det_conf": {
        "default": 0.35, "min": 0.05, "max": 0.95, "type": "float",
        "label": "آستانه تشخیص پلاک", "group": "detection",
        "help": "حداقل اطمینان مدل برای اینکه یک کادر به‌عنوان پلاک پذیرفته شود.",
    },
    "ocr_conf": {
        "default": 0.45, "min": 0.05, "max": 0.99, "type": "float",
        "label": "آستانه خواندن حروف", "group": "detection",
        "help": "حداقل میانگین احتمال حروف خوانده‌شده؛ پایین‌تر = خواندن بیشتر اما خطای بیشتر.",
    },
    "min_plate_px": {
        "default": 40, "min": 0, "max": 400, "type": "int",
        "label": "حداقل عرض پلاک (پیکسل)", "group": "detection",
        "help": "پلاک‌های کوچک‌تر از این عرض نادیده گرفته می‌شوند (پلاک‌های دوردست).",
    },
    "max_plates": {
        "default": 6, "min": 1, "max": 20, "type": "int",
        "label": "حداکثر پلاک در هر فریم", "group": "detection",
        "help": "سقف تعداد پلاکی که در یک فریم پردازش می‌شود.",
    },
    "use_fallback": {
        "default": 1, "min": 0, "max": 1, "type": "bool",
        "label": "تشخیص کامیون/شب با مدل دوم", "group": "detection",
        "help": "اجرای مدل پشتیبان وقتی مدل اصلی پلاکی پیدا نکند (کمی کندتر).",
    },
    "vehicle_gate": {
        "default": 0, "min": 0, "max": 1, "type": "bool",
        "label": "اول خودرو، بعد پلاک (گیت خودرو)", "group": "detection",
        "help": "مدل خودرو ابتدا کادر خودرو را پیدا می‌کند و پلاک فقط داخل آن و با رزولوشن "
                "کامل دوربین جستجو می‌شود. برای دوربین‌های ۱۰۸۰p و بالاتر مفید است؛ در دوربین "
                "کم‌رزولوشن یا وقتی خودرو کامل در کادر نیست می‌تواند پلاک‌ها را از دست بدهد.",
    },
    "veh_conf": {
        "default": 0.35, "min": 0.05, "max": 0.9, "type": "float",
        "label": "آستانه اطمینان مدل خودرو", "group": "detection",
        "help": "فقط وقتی گیت خودرو روشن است استفاده می‌شود.",
    },
    "gate_fallback": {
        "default": 1, "min": 0, "max": 1, "type": "bool",
        "label": "اگر خودرویی پیدا نشد، کل قاب بررسی شود", "group": "detection",
        "help": "حالت ایمن: گیت خودرو فقط به‌عنوان اولویت است، نه محدودیت.",
    },
    "refine": {
        "default": 1, "min": 0, "max": 1, "type": "bool",
        "label": "بازبینی پلاک‌های دور با رزولوشن کامل", "group": "detection",
        "help": "برای پلاک‌های کوچک، جستجوی دوم روی برش با رزولوشن اصلی انجام می‌شود "
                "(دقت بیشتر، کمی کندتر).",
    },
    "refine_below_px": {
        "default": 260, "min": 40, "max": 800, "type": "int",
        "label": "حد عرض پلاک برای بازبینی (پیکسل)", "group": "detection",
        "help": "پلاک‌های باریک‌تر از این مقدار بازبینی می‌شوند.",
    },
    "use_tracker": {
        "default": 1, "min": 0, "max": 1, "type": "bool",
        "label": "رأی‌گیری چندفریمی (ردیابی پلاک)", "group": "detection",
        "help": "همان پلاک در چند فریم رأی می‌دهد و بهترین خوانش انتخاب می‌شود؛ "
                "برای خودروهای سریع و شب بسیار مؤثر است.",
    },
    "vote_min": {
        "default": 1, "min": 1, "max": 6, "type": "int",
        "label": "حداقل رأی برای ثبت تردد", "group": "detection",
        "help": "۱ = همان اولین فریم ثبت می‌شود (سریع‌ترین). ۲ یا ۳ = تا تأیید چند فریم "
                "صبر می‌کند؛ خطای خواندن کمتر اما خودروهای بسیار سریع ممکن است از دست بروند.",
    },
    "ocr_model": {
        "default": DEFAULT_OCR_MODEL, "type": "enum", "options": ocr_model_ids(),
        "label": "مدل خواندن حروف (OCR)", "group": "detection",
        "help": "بین مدل‌های موجود سوییچ کنید. Platrix سبک و بدون PyTorch است؛ Hezar پلاک دقت "
                "هم‌سطح دارد و در بعضی پلاک‌های سخت بهتر عمل می‌کند (نیازمند torch).",
    },
    "det_model": {
        "default": DEFAULT_DET_MODEL, "type": "enum", "options": detector_ids(),
        "label": "مدل تشخیص محل پلاک", "group": "detection",
        "help": "کادر پلاک را کدام مدل پیدا کند. Platrix YOLOv8 مدل پشتیبان هم دارد؛ "
                "YOLO11n روی پلاک‌های کوچک دقیق‌تر است و مدل پشتیبان ندارد.",
    },
    "service_zone": {
        "default": "national", "type": "enum", "options": ZONE_CHOICES,
        "label": "منطقه سرویس / نوع پلاک", "group": "detection",
        "help": "پلاک ملی = دو رقم + حرف + سه رقم + کد. مناطق آزاد (مثل اروند) پلاک "
                "بدون حرف دارند (۵ رقم + کد منطقه). انتخاب یک منطقه، پلاک‌های آن منطقه را "
                "با استان/شهر واقعی خودش (اروند → خوزستان/اهواز) ثبت می‌کند.",
    },
    "zone_auto": {
        "default": 1, "min": 0, "max": 1, "type": "bool",
        "label": "تشخیص خودکار پلاک مناطق آزاد", "group": "detection",
        "help": "خوانشی که حرف ندارد هیچ‌وقت پلاک ملی نیست؛ اگر کدش مال یک منطقه آزاد باشد "
                "(اروند ۳۳–۳۷، کیش ۲۱/۷۱/۷۲ …) همان‌جا به‌عنوان پلاک آزاد با استان و شهر آن "
                "منطقه ثبت می‌شود، حتی وقتی «منطقه سرویس» روی پلاک ملی است.",
    },
    "dedupe_s": {
        "default": 45, "min": 1, "max": 3600, "type": "int",
        "label": "فاصله ثبت تکراری (ثانیه)", "group": "storage",
        "help": "یک پلاک از همان دوربین تا این مدت دوباره ثبت نمی‌شود.",
    },
    "save_frames": {
        "default": 1, "min": 0, "max": 1, "type": "bool",
        "label": "ذخیره تصویر کامل هر تردد", "group": "storage",
        "help": "قاب کامل لحظه تشخیص برای صفحه جزئیات ذخیره شود.",
    },
    "frame_width": {
        "default": 1280, "min": 480, "max": 2560, "type": "int",
        "label": "عرض ذخیره قاب کامل", "group": "storage",
        "help": "کوچک‌تر = فضای کمتر روی دیسک.",
    },
}


class SettingsStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: Dict[str, Any] = {}
        self.reload()

    # ------------------------------------------------------------------ io
    def reload(self) -> None:
        stored = db.get_all_settings()
        with self._lock:
            self._data = self.coerce(stored)

    def coerce(self, raw: Dict[str, Any]) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for key, spec in SPEC.items():
            val = raw.get(key, spec["default"])
            try:
                if spec["type"] == "enum":
                    val = str(val)
                    if val not in spec["options"]:
                        val = spec["default"]
                elif spec["type"] == "bool":
                    val = 1 if str(val).lower() in ("1", "true", "yes", "on") else 0
                elif spec["type"] == "int":
                    val = int(float(val))
                else:
                    val = float(val)
            except (TypeError, ValueError):
                val = spec["default"]
            if spec["type"] != "enum":
                val = max(spec["min"], min(spec["max"], val))
            out[key] = val
        return out

    def get(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._data)

    def __getitem__(self, key: str) -> Any:
        with self._lock:
            return self._data.get(key, SPEC.get(key, {}).get("default"))

    def update(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        clean = {k: v for k, v in patch.items() if k in SPEC}
        merged = {**self.get(), **clean}
        merged = self.coerce(merged)
        db.set_settings(merged)
        with self._lock:
            self._data = merged
        return dict(merged)

    def defaults(self) -> Dict[str, Any]:
        return {k: s["default"] for k, s in SPEC.items()}

    def describe(self) -> Dict[str, Any]:
        return {
            "values": self.get(),
            "defaults": self.defaults(),
            "spec": {
                k: {kk: vv for kk, vv in v.items() if kk != "default"} for k, v in SPEC.items()
            },
            "ocr_models": ocr_catalog(),
            "det_models": detector_catalog(),
            "veh_models": vehicle_catalog(),
            "zones": {
                "choices": ZONE_CHOICES,
                "labels": {z: zone_label(z) for z in ZONE_CHOICES},
            },
        }


store = SettingsStore()
