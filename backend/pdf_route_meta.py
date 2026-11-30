"""Wording for the PDF header: which filters produced this report."""

from __future__ import annotations

from engine import jalali


def stamp() -> str:
    """ASCII filename stamp, Jalali date so it sorts with the operator's calendar."""
    from datetime import datetime

    now = datetime.now()
    jy, jm, jd = jalali.to_jalali(now.year, now.month, now.day)
    return f"{jy:04d}{jm:02d}{jd:02d}-{now.hour:02d}{now.minute:02d}"


def _when(value: str | None) -> str:
    dt = jalali.parse_ts(value)
    if not dt:
        return str(value)
    if "T" in str(value) or " " in str(value):
        return jalali.format_datetime(dt)
    return jalali.format_date(dt)


def filters_text(
    plate: str | None,
    camera_id: int | None,
    province: str | None,
    area: str | None,
    list_match: str | None,
    date_from: str | None,
    date_to: str | None,
) -> dict:
    """Title + subtitle for build_pdf(meta=...)."""
    from backend import db

    parts: list[str] = []
    if camera_id:
        cam = db.get_camera(int(camera_id))
        parts.append("دوربین: " + (cam["name"] if cam else str(camera_id)))
    else:
        parts.append("دوربین: همه")
    if plate:
        parts.append("پلاک: " + jalali.to_fa(plate))
    if province:
        parts.append("استان: " + province)
    if area:
        parts.append("ناحیه: " + area)
    if list_match:
        parts.append("لیست: " + ("سفید" if list_match == "whitelist" else "سیاه"))
    if date_from or date_to:
        if date_from and date_to:
            parts.append(f"از {_when(date_from)} تا {_when(date_to)}")
        elif date_from:
            parts.append(f"از {_when(date_from)}")
        else:
            parts.append(f"تا {_when(date_to)}")
    return {"title": "تاریخچه تردد", "subtitle": "  ·  ".join(parts)}
