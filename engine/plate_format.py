"""Iranian plate decoding: region codes, usage letters, formatting."""
from __future__ import annotations

# Two-digit region code -> province (public regional numbering list).
REGION_PROVINCE = {
    # Tehran
    **{c: "تهران" for c in ["10", "11", "20", "22", "33", "44", "55", "66", "68", "77", "78", "88", "90", "95", "99"]},
    # Alborz
    **{c: "البرز" for c in ["21", "30", "38", "78"]},
    # Isfahan
    **{c: "اصفهان" for c in ["13", "23", "43", "53", "67"]},
    # Razavi / North / South Khorasan
    **{c: "خراسان رضوی" for c in ["12", "36", "42", "74"]},
    "26": "خراسان شمالی",
    "32": "خراسان جنوبی",
    "52": "خراسان جنوبی",
    # Fars
    **{c: "فارس" for c in ["63", "73", "83", "93"]},
    # East / West Azerbaijan
    **{c: "آذربایجان شرقی" for c in ["15", "25", "35"]},
    **{c: "آذربایجان غربی" for c in ["17", "27", "37"]},
    # Khuzestan
    **{c: "خوزستان" for c in ["14", "24", "34"]},
    # Mazandaran / Gilan / Golestan
    **{c: "مازندران" for c in ["62", "72", "82", "92"]},
    **{c: "گیلان" for c in ["46", "56", "76"]},
    **{c: "گلستان" for c in ["59", "69"]},
    # Kerman / Sistan / Hormozgan / Bushehr
    **{c: "کرمان" for c in ["45", "65", "75"]},
    **{c: "سیستان و بلوچستان" for c in ["85", "95"]},
    **{c: "هرمزگان" for c in ["84", "94"]},
    **{c: "بوشهر" for c in ["48", "58"]},
    # West
    **{c: "کرمانشاه" for c in ["19", "29"]},
    **{c: "همدان" for c in ["18", "28"]},
    **{c: "مرکزی" for c in ["47", "57"]},
    **{c: "قزوین" for c in ["79", "89"]},
    **{c: "زنجان" for c in ["87", "97"]},
    **{c: "سمنان" for c in ["86", "96"]},
    **{c: "یزد" for c in ["54", "64"]},
    "16": "قم",
    **{c: "لرستان" for c in ["31", "41"]},
    **{c: "کردستان" for c in ["51", "61"]},
    **{c: "چهارمحال و بختیاری" for c in ["71", "81"]},
    "49": "کهگیلویه و بویراحمد",
    "91": "اردبیل",
    "98": "ایلام",
}

# Middle letter -> likely vehicle usage (Iranian national plates).
USAGE_LETTER = {
    "الف": "تشریفات / دولتی",
    "پ": "انتظامی",
    "ث": "سپاه",
    "ش": "ارتش",
    "ژ": "معلولین و جانبازان",
    "ت": "تاکسی",
    "ع": "حمل و نقل عمومی",
    "ک": "کشاورزی",
    "گ": "گذر موقت",
    "د": "شخصی",
    "ب": "شخصی",
    "ج": "شخصی",
    "س": "شخصی",
    "ص": "شخصی",
    "ط": "شخصی",
    "ق": "شخصی",
    "ل": "شخصی",
    "م": "شخصی",
    "ن": "شخصی",
    "و": "شخصی",
    "ه": "شخصی",
    "ی": "شخصی",
}

# Province main colour used by the dashboard badge (per province group).
PROVINCE_COLOR = {
    "تهران": "#e2574c",
    "البرز": "#e08a3c",
    "اصفهان": "#4c8ee2",
    "خراسان رضوی": "#3ca06a",
    "فارس": "#8c6ee0",
    "آذربایجان شرقی": "#c05f9e",
}


def province_of(region: str) -> str:
    return REGION_PROVINCE.get(region or "", "نامشخص")


def usage_of(letter: str) -> str:
    return USAGE_LETTER.get(letter or "", "نامشخص")


def rich_of(region: str, letter: str) -> dict:
    """Province / sub-region / plate type from models/plate_data.json.

    Returns an empty dict when the data file is unavailable, so callers can fall
    back to the static tables without branching on every field.
    """
    try:
        from .province_data import data

        d = data()
        if not d.ok:
            return {}
        hit = d.lookup(region, letter)
        t = d.type_of(letter)
        out: dict = {}
        if hit:
            out["province"] = hit["province"]
            out["area"] = hit["area"]
            if hit["letters"]:
                out["region_letters"] = "".join(hit["letters"])
                out["region_letter_ok"] = bool(letter) and letter in hit["letters"]
        if t:
            out["usage"] = t["label"]
            out["plate_type_id"] = t["id"]
            out["plate_bg"] = t["bg"]
            out["plate_fg"] = t["color"]
        return out
    except Exception:  # pragma: no cover - data file is optional
        return {}


def decode_full(parsed: dict, freezone: str | None = None) -> dict:
    """Attach province + usage to a parsed plate (zone-aware)."""
    from .free_zones import zone_for_code, zone_usage

    parsed = dict(parsed)
    # Free-zone plates use the national layout (2 digits + letter + 3 digits + code)
    # but their 2-digit code belongs to the zone, e.g. Arvand 33-37. When the
    # operator selected that zone, label the plate as free-zone.
    if (
        parsed.get("plate_type") == "national"
        and freezone
        and freezone != "national"
        and parsed.get("region") in {c for c in (zone_for_code(parsed.get("region", ""), freezone) or {}).get("codes", set())}
    ):
        zone = zone_for_code(parsed.get("region", ""), freezone)
        parsed["plate_type"] = "freezone"
        parsed["zone_id"] = zone["id"]
        parsed["zone_name"] = zone["name"]
        # The serial is the five digits, without the middle letter the free-zone
        # metal does not carry ("77ب59333" -> serial "77593").
        digits = "".join(c for c in parsed.get("compact", "")[:-2] if c.isdigit())
        parsed["serial"] = digits[:5]
    if parsed.get("plate_type") == "freezone":
        from .free_zones import zone_of, zone_short

        zone = zone_for_code(parsed.get("region", ""), freezone or parsed.get("zone_id")) or zone_of(
            freezone or parsed.get("zone_id")
        )
        # Province/city are the real ones for the zone (Arvand -> خوزستان / اهواز)
        # so free-zone reads are filtered and ranked like national plates; the
        # zone name stays on the plate itself (plate_display / zone_name).
        parsed["province"] = (zone or {}).get("province") or (zone or {}).get("name") or "منطقه آزاد"
        parsed["area"] = (zone or {}).get("city", "")
        parsed["usage"] = zone_usage(zone, parsed.get("region", "")) if zone else "نامشخص"
        parsed["zone_name"] = zone["name"] if zone else "منطقه آزاد"
        # The vehicle column names the zone for these plates («اروند») instead of
        # car/bus/truck: a free-zone plate is recognisable at a glance in the
        # table, and the zone is what the operator files it under.
        parsed["vehicle"] = zone_short(zone, freezone or parsed.get("zone_id"))
        return parsed
    parsed["province"] = province_of(parsed.get("region", ""))
    parsed["usage"] = usage_of(parsed.get("letter", ""))
    parsed["plate_type"] = parsed.get("plate_type", "national")
    # models/plate_data.json (when present) resolves sub-region and plate type
    # far more precisely than the static tables above.
    rich = rich_of(parsed.get("region", ""), parsed.get("letter", ""))
    if rich:
        if rich.get("province") and parsed.get("province") in ("", "نامشخص"):
            parsed["province"] = rich["province"]
        parsed.setdefault("area", rich.get("area", ""))
        parsed["area"] = rich.get("area", parsed.get("area", ""))
        if rich.get("usage"):
            parsed["usage"] = rich["usage"]
        for k in ("plate_type_id", "plate_bg", "plate_fg", "region_letters", "region_letter_ok"):
            if k in rich:
                parsed[k] = rich[k]
    return parsed
