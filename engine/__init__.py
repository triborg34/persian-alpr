"""Persian ALPR engine package.

Importing it also makes the log streams UTF-8: on a Windows console the default
code page is cp1252, and a Persian message in a print() (e.g. the model
availability reason) would raise UnicodeEncodeError and take the server down.
"""
import sys as _sys


def _utf8_stdio() -> None:
    for stream in (_sys.stdout, _sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:                            # noqa: BLE001 - no reconfigure / no stream
            pass


_utf8_stdio()

from .ort_providers import active_providers, make_session  # noqa: E402
from .pipeline import ALPREngine, PlateDetection, annotate
from .model_registry import (
    DEFAULT_DETECTOR as DEFAULT_DET_MODEL,
    DEFAULT_MODEL as DEFAULT_OCR_MODEL,
    catalog as ocr_catalog,
    detector_catalog,
    detector_ids,
    model_ids as ocr_model_ids,
    vehicle_catalog,
    vehicle_ids,
)
from .free_zones import FREE_ZONES, ZONE_CHOICES, zone_for_code, zone_label
from .safe_io import ascii_slug, imwrite_safe, resolve_snapshot, safe_filename
from .reader import parse_plate, pretty, normalise_plate
from .plate_format import decode_full, province_of, usage_of

__all__ = [
    "ALPREngine",
    "PlateDetection",
    "annotate",
    "parse_plate",
    "pretty",
    "normalise_plate",
    "decode_full",
    "province_of",
    "usage_of",
    "active_providers",
    "make_session",
    "ascii_slug",
    "imwrite_safe",
    "resolve_snapshot",
    "safe_filename",
    "FREE_ZONES",
    "ZONE_CHOICES",
    "zone_for_code",
    "zone_label",
    "DEFAULT_OCR_MODEL",
    "DEFAULT_DET_MODEL",
    "ocr_catalog",
    "ocr_model_ids",
    "detector_catalog",
    "detector_ids",
    "vehicle_catalog",
    "vehicle_ids",
]
