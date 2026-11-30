"""Gregorian <-> Jalali conversion and Persian formatting.

Ported from the jalaali-js algorithm (the same 33-year break table the
frontend uses in lib/jalali.js), so a date shown in the browser and one
printed in a PDF cannot disagree. No third-party dependency, so it works on
an air-gapped machine.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Tuple

BREAKS = [
    -61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210,
    1635, 2060, 2097, 2192, 2262, 2324, 2394, 2456, 3178,
]

PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
WEEKDAYS = ("دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه")
MONTHS = (
    "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
    "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند",
)


def _div(a: int, b: int) -> int:
    """Integer division that truncates toward zero, like the JS original.

    Python's floor division gives -1 for _div(-5, 6) where the algorithm needs 0
    (it is called with gm - 8), which shifted every converted date by a day.
    """
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def _mod(a: int, b: int) -> int:
    """Remainder that follows the dividend's sign, like the JS original."""
    return a - _div(a, b) * b


def _jal_cal(jy: int) -> Tuple[int, int, int]:
    """(leap, gregorian year, march day) for a Jalali year."""
    bl = len(BREAKS)
    gy = jy + 621
    leap_j = -14
    jp = BREAKS[0]
    jump = 0
    if jy < jp or jy >= BREAKS[bl - 1]:
        # Outside the supported table: fall back to the arithmetic cycle.
        jp = jy - _mod(jy - 21, 33)
        jump = 33
    else:
        for i in range(1, bl):
            jm = BREAKS[i]
            jump = jm - jp
            if jy < jm:
                break
            leap_j += _div(jump, 33) * 8 + _div(_mod(jump, 33), 4)
            jp = jm
    n = jy - jp
    leap_j += _div(n, 33) * 8 + _div(_mod(n, 33) + 3, 4)
    if _mod(jump, 33) == 4 and jump - n == 4:
        leap_j += 1
    leap_g = _div(gy, 4) - _div((_div(gy, 100) + 1) * 3, 4) - 150
    march = 20 + leap_j - leap_g
    if jump - n < 6:
        n = n - jump + _div(jump + 4, 33) * 33
    leap = _mod(_mod(n + 1, 33) - 1, 4)
    if leap == -1:
        leap = 4
    return leap, gy, march


def _g2d(gy: int, gm: int, gd: int) -> int:
    """Gregorian date -> Julian day number."""
    d = (
        _div((gy + _div(gm - 8, 6) + 100100) * 1461, 4)
        + _div(153 * _mod(gm + 9, 12) + 2, 5)
        + gd
        - 34840408
    )
    return d - _div(_div(gy + 100100 + _div(gm - 8, 6), 100) * 3, 4) + 752


def _d2g(jdn: int) -> Tuple[int, int, int]:
    j = 4 * jdn + 139361631
    j = j + _div(_div(4 * jdn + 183187720, 146097) * 3, 4) * 4 - 3908
    i = _div(_mod(j, 1461), 4) * 5 + 308
    gd = _div(_mod(i, 153), 5) + 1
    gm = _mod(_div(i, 153), 12) + 1
    gy = _div(j, 1461) - 100100 + _div(8 - gm, 6)
    return gy, gm, gd


def to_jalali(gy: int, gm: int, gd: int) -> Tuple[int, int, int]:
    """Gregorian year/month/day -> Jalali year/month/day."""
    jdn = _g2d(gy, gm, gd)
    jy = _d2g(jdn)[0] - 621
    leap, gyear, march = _jal_cal(jy)
    jdn1f = _g2d(gyear, 3, march)
    k = jdn - jdn1f
    if k >= 0:
        if k <= 185:
            return jy, 1 + _div(k, 31), _mod(k, 31) + 1
        k -= 186
    else:
        # The leap flag belongs to the year we started from, not the previous
        # one: reading it after the decrement moved every date in Dey/Bahman
        # one day back.
        jy -= 1
        k += 179
        if leap == 1:
            k += 1
    return jy, 7 + _div(k, 30), _mod(k, 30) + 1


def from_jalali(jy: int, jm: int, jd: int) -> Tuple[int, int, int]:
    """Jalali year/month/day -> Gregorian year/month/day."""
    _, gy, march = _jal_cal(jy)
    jdn = _g2d(gy, 3, march) + (jm - 1) * 31 - _div(jm, 7) * (jm - 7) + jd - 1
    return _d2g(jdn)


def to_fa(text) -> str:
    """Latin digits -> Persian digits."""
    return "".join(PERSIAN_DIGITS[int(c)] if c.isdigit() else c for c in str(text))


def jdate(d: date | datetime) -> Tuple[int, int, int]:
    if isinstance(d, datetime):
        d = d.date()
    return to_jalali(d.year, d.month, d.day)


def format_date(d: date | datetime, persian_digits: bool = True) -> str:
    jy, jm, jd = jdate(d)
    out = f"{jy:04d}/{jm:02d}/{jd:02d}"
    return to_fa(out) if persian_digits else out


def format_datetime(dt: datetime, persian_digits: bool = True) -> str:
    out = f"{format_date(dt, False)} {dt.hour:02d}:{dt.minute:02d}"
    return to_fa(out) if persian_digits else out


def format_long(d: date | datetime, persian_digits: bool = True) -> str:
    """«شنبه ۱۱ آذر ۱۴۰۴» — the form used in report headers."""
    jy, jm, jd = jdate(d)
    wd = WEEKDAYS[d.weekday()]
    out = f"{wd} {jd} {MONTHS[jm - 1]} {jy}"
    return to_fa(out) if persian_digits else out


def parse_ts(ts: str | None) -> datetime | None:
    """Parse the ISO-ish timestamps this app stores (local time, no zone)."""
    if not ts:
        return None
    text = str(ts).replace("T", " ").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None
