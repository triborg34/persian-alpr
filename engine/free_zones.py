"""Free trade-zone (مناطق آزاد) plate support.

Free-zone plates are NOT national plates: they carry **no middle letter**. The
plate has a five-digit serial and a zone code, and the zone name is printed on
the blue strip. For Arvand (اروند) the published codes are:

    33 شخصی (۱) · 34 عمومی · 35 دولتی · 36 شخصی (۲) · 37 گذر موقت

Every zone also carries the province and city it physically sits in, so a
free-zone read lands in the same province/city columns as a national plate
(Arvand is in Khuzestan — the operators file all of them under خوزستان / اهواز).

The other zones' temporary-import codes come from the RAHVAR directive:
Kish 21 · Qeshm 25 · Maku 47 · Aras 58 · Anzali 69 · Chabahar 81.
Free-zone "permanent" codes are also quoted as 71–77 and 61–63 in public lists,
so several codes are accepted per zone. This table is data, not logic — edit it
to match your local reality.
"""
from __future__ import annotations

from typing import Dict, Optional

FREE_ZONES: Dict[str, dict] = {
    "arvand": {
        "name": "منطقه آزاد اروند",
        "name_en": "Arvand",
        "province": "خوزستان",
        "city": "اهواز",
        "codes": {"33", "34", "35", "36", "37"},
        "usage": {
            "33": "شخصی ۱",
            "34": "عمومی",
            "35": "دولتی",
            "36": "شخصی ۲",
            "37": "گذر موقت",
        },
    },
    "kish": {
        "name": "منطقه آزاد کیش",
        "name_en": "Kish",
        "province": "هرمزگان",
        "city": "کیش",
        "codes": {"21", "71", "72"},
        "usage": {"21": "گذر موقت", "71": "شخصی ۱", "72": "شخصی ۲"},
    },
    "qeshm": {
        "name": "منطقه آزاد قشم",
        "name_en": "Qeshm",
        "province": "هرمزگان",
        "city": "قشم",
        "codes": {"25", "73"},
        "usage": {"25": "گذر موقت", "73": "شخصی"},
    },
    "maku": {
        "name": "منطقه آزاد ماکو",
        "name_en": "Maku",
        "province": "آذربایجان غربی",
        "city": "ماکو",
        "codes": {"47", "74"},
        "usage": {"47": "گذر موقت", "74": "شخصی"},
    },
    "aras": {
        "name": "منطقه آزاد ارس",
        "name_en": "Aras",
        "province": "اردبیل",
        "city": "پارس‌آباد",
        "codes": {"58", "75"},
        "usage": {"58": "گذر موقت", "75": "شخصی"},
    },
    "anzali": {
        "name": "منطقه آزاد انزلی",
        "name_en": "Anzali",
        "province": "گیلان",
        "city": "بندر انزلی",
        "codes": {"69", "76"},
        "usage": {"69": "گذر موقت", "76": "شخصی"},
    },
    "chabahar": {
        "name": "منطقه آزاد چابهار",
        "name_en": "Chabahar",
        "province": "سیستان و بلوچستان",
        "city": "چابهار",
        "codes": {"81", "77"},
        "usage": {"81": "گذر موقت", "77": "شخصی"},
    },
}

ZONE_CHOICES = ["national", *FREE_ZONES.keys()]


def zone_for_code(region: str, only: Optional[str] = None) -> Optional[dict]:
    """Which zone owns this 2-digit code (optionally restricted to one zone)."""
    zone_ids = [only] if only and only in FREE_ZONES else list(FREE_ZONES)
    for zid in zone_ids:
        z = FREE_ZONES[zid]
        if region in z["codes"]:
            return {"id": zid, **z}
    return None


def zone_usage(zone: dict, region: str) -> str:
    return zone.get("usage", {}).get(region, "نامشخص")


def zone_of(zid: Optional[str]) -> Optional[dict]:
    """A zone by id, whether or not the read's code matches its table."""
    if zid and zid in FREE_ZONES:
        return {"id": zid, **FREE_ZONES[zid]}
    return None


def zone_short(zone: Optional[dict], zid: Optional[str] = None) -> str:
    """Short zone name for narrow columns: «اروند» instead of «منطقه آزاد اروند»."""
    name = (zone or {}).get("name") or (FREE_ZONES.get(zid or "", {}) or {}).get("name", "")
    return name.replace("منطقه آزاد ", "").strip()


def zone_label(only: Optional[str] = None) -> str:
    if only and only in FREE_ZONES:
        return FREE_ZONES[only]["name"]
    return "پلاک ملی (سراسری)"
