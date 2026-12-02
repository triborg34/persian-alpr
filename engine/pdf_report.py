"""PDF report of the detection history, rendered with Pillow.

Why an image PDF: Persian needs shaping, and the one shaper already proven in
this project is Pango/HarfBuzz through Pillow's libraqm (the same path the
overlay label uses). Rendering pages as images keeps the plate text identical
to what the operator sees on screen — including «الف» in the middle of the
number groups — and needs no new package on an air-gapped box. The cost is that
the text cannot be selected; the CSV export is there for that.

Pages are A4 at 150 dpi (1240x1754) and Pillow writes them as a multi-page PDF.
"""

from __future__ import annotations

import io
import os
from datetime import datetime
from typing import Any, Dict, List, Sequence

from PIL import Image, ImageDraw, ImageFont

from . import jalali

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
# Bumped when the PDF layout/writer changes; /api/system reports it so a
# running instance can be told apart from an old one.
FORMAT_VERSION = 2
PAGE_W, PAGE_H = 1240, 1754
MARGIN = 52
DPI = 150

INK = (18, 26, 34)
INK_SOFT = (94, 110, 126)
LINE = (214, 221, 228)
PAPER = (255, 255, 255)
ZEBRA = (246, 248, 250)
HEADER_BG = (16, 26, 36)
TEAL = (20, 184, 166)
WHITE = (255, 255, 255)
GREEN = (16, 122, 87)
RED = (176, 42, 42)
GREEN_BG = (226, 244, 236)
RED_BG = (250, 231, 231)

_FONT_CACHE: Dict[tuple, ImageFont.FreeTypeFont] = {}

# Persian shaping needs libraqm. Pillow wheels usually bundle it, but a Linux or
# pyenv build without it raises "direction requires libraqm" inside draw.text,
# which turned every PDF export into a 500. Fall back to arabic_reshaper + bidi
# when they are installed, and to plain text (unshaped but rendered) otherwise —
# a report the operator can read beats an error page.
try:
    from PIL import features as _pil_features

    RAQM = bool(_pil_features.check("raqm"))
except Exception:  # pragma: no cover - very old Pillow
    RAQM = False
try:
    import arabic_reshaper as _reshaper
    from bidi.algorithm import get_display as _get_display

    SHAPER = "reshaper" if not RAQM else "raqm"
except Exception:
    _reshaper = None
    _get_display = None
    SHAPER = "raqm" if RAQM else "none"


def _font_path(bold: bool) -> str | None:
    name = "Vazirmatn-Bold.ttf" if bold else "Vazirmatn-Regular.ttf"
    candidates = [
        os.environ.get("ALPR_PDF_FONT_BOLD" if bold else "ALPR_PDF_FONT"),
        os.path.join(ROOT, "fonts", name),
        os.path.join(ROOT, "frontend", "public", "fonts", name),
        os.path.join(ROOT, "frontend", "dist", "fonts", name),
        # a single-weight install still has to produce a report
        os.path.join(ROOT, "fonts", "Vazirmatn-Bold.ttf"),
        os.path.join(ROOT, "frontend", "public", "fonts", "Vazirmatn-Bold.ttf"),
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return None


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    key = (size, bold)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    path = _font_path(bold)
    if not path:
        raise FileNotFoundError("Vazirmatn font not found; cannot render a Persian PDF")
    cache_key = (path, size)
    if cache_key in _FONT_CACHE:
        f = _FONT_CACHE[cache_key]
    else:
        f = ImageFont.truetype(path, size)
        _FONT_CACHE[cache_key] = f
    _FONT_CACHE[key] = f
    return f


# ------------------------------------------------------------------ text bits
def _fa(text: Any) -> str:
    return jalali.to_fa("" if text is None else text)


def _rtl(draw: ImageDraw.ImageDraw, xy, text, f, fill, anchor="rm"):
    """Draw shaped RTL Persian text; libraqm needs an explicit base direction."""
    if RAQM:
        draw.text(xy, text, font=f, fill=fill, anchor=anchor, direction="rtl", language="fa")
    elif _reshaper is not None:
        draw.text(xy, _get_display(_reshaper.reshape(str(text))), font=f, fill=fill, anchor=anchor)
    else:
        draw.text(xy, str(text), font=f, fill=fill, anchor=anchor)


def _ltr(draw: ImageDraw.ImageDraw, xy, text, f, fill, anchor="mm"):
    if RAQM:
        draw.text(xy, text, font=f, fill=fill, anchor=anchor, direction="ltr")
    else:
        draw.text(xy, str(text), font=f, fill=fill, anchor=anchor)


# ---------------------------------------------------------------------- pages
# Widths must add up to PAGE_W - 2 * MARGIN = 1136, or the last column runs
# off the page (it did: 1168 px pushed اطمینان past the left margin).
COLUMNS = [
    # (key, title, width)
    ("row", "ردیف", 44),
    ("date", "تاریخ", 116),
    ("time", "ساعت", 78),
    ("plate", "پلاک", 226),
    ("camera", "دوربین", 160),
    ("area", "ناحیه", 112),
    ("vehicle", "خودرو", 92),
    ("person", "شخص", 140),
    ("status", "وضعیت", 88),
    ("conf", "اطمینان", 80),
]

HEADER_H = 132
TABLE_HEAD_H = 46
ROW_H = 48
FOOTER_H = 46


def _plate_text(item: Dict[str, Any]) -> str:
    """«۸۴ د ۹۵۳» — the plate reads left to right, the letter sits between the
    two number groups just like the metal plate."""
    p1 = item.get("part1")
    letter = item.get("letter") or ""
    p2 = item.get("part2")
    if not (p1 or p2):
        return _fa(item.get("plate") or "")
    return f"{_fa(p1 or '')} {letter} {_fa(p2 or '')}".replace("  ", " ").strip()


def _status_of(item: Dict[str, Any], person: Dict[str, Any] | None) -> tuple[str, tuple]:
    lm = item.get("list_match")
    if lm == "whitelist" or (person and person.get("list_type") == "whitelist"):
        return "سفید", GREEN
    if lm == "blacklist" or (person and person.get("list_type") == "blacklist"):
        return "سیاه", RED
    return "—", INK_SOFT


def _cell_text(key: str, item: Dict[str, Any], person: Dict[str, Any] | None) -> str:
    if key == "date" or key == "time":
        dt = jalali.parse_ts(item.get("ts"))
        if not dt:
            return ""
        return jalali.format_date(dt) if key == "date" else _fa(f"{dt.hour:02d}:{dt.minute:02d}")
    if key == "camera":
        return item.get("camera_name") or "—"
    if key == "area":
        return item.get("area") or "—"
    if key == "vehicle":
        return item.get("vehicle") or "—"
    if key == "person":
        if person:
            name = person.get("name") or " ".join(
                x for x in (person.get("first_name"), person.get("family")) if x
            )
            return name.strip() or "—"
        return "—"
    if key == "conf":
        try:
            return _fa(f"{round(float(item.get('ocr_conf')) * 100)}٪")
        except (TypeError, ValueError):  # a row imported with an empty/odd conf
            return "—"
    return ""


def _new_page() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (PAGE_W, PAGE_H), PAPER)
    return img, ImageDraw.Draw(img)


def _draw_header(draw, meta: Dict[str, Any], page: int, pages: int) -> None:
    draw.rectangle([0, 0, PAGE_W, HEADER_H], fill=HEADER_BG)
    draw.rectangle([0, HEADER_H, PAGE_W, HEADER_H + 3], fill=TEAL)
    _rtl(draw, (PAGE_W - MARGIN, 46), meta.get("title") or "تاریخچه تردد", font(34, True), WHITE)
    sub = meta.get("subtitle") or ""
    if sub:
        _rtl(draw, (PAGE_W - MARGIN, 88), sub, font(19), (168, 186, 200))
    _ltr(draw, (MARGIN, 52), "Persian ALPR", font(19, True), TEAL, anchor="lm")
    _ltr(draw, (MARGIN, 82), f"page {page}/{pages}", font(15), (120, 138, 152), anchor="lm")


def _draw_table_head(draw, y: int) -> int:
    draw.rectangle([MARGIN, y, PAGE_W - MARGIN, y + TABLE_HEAD_H], fill=(236, 241, 245))
    draw.line([MARGIN, y, PAGE_W - MARGIN, y], fill=LINE, width=1)
    x = PAGE_W - MARGIN
    for _, title, w in COLUMNS:
        _rtl(draw, (x - 10, y + TABLE_HEAD_H // 2), title, font(19, True), (40, 56, 70))
        x -= w
    return y + TABLE_HEAD_H


def _draw_row(draw, y: int, index: int, item: Dict[str, Any], person: Dict[str, Any] | None) -> None:
    if index % 2 == 1:
        draw.rectangle([MARGIN, y, PAGE_W - MARGIN, y + ROW_H], fill=ZEBRA)
    draw.line([MARGIN, y + ROW_H, PAGE_W - MARGIN, y + ROW_H], fill=LINE, width=1)
    mid = y + ROW_H // 2
    x = PAGE_W - MARGIN
    for key, _, w in COLUMNS:
        if key == "row":
            _rtl(draw, (x - 10, mid), _fa(index), font(17), INK_SOFT)
        elif key == "plate":
            _draw_plate(draw, x - 6 - w, mid, w - 12, item)
        elif key == "status":
            text, colour = _status_of(item, person)
            if text != "—":
                bg = GREEN_BG if colour == GREEN else RED_BG
                bw = 52
                draw.rounded_rectangle(
                    [x - 12 - bw, mid - 13, x - 12, mid + 13], radius=13, fill=bg
                )
                _rtl(draw, (x - 12 - bw // 2, mid), text, font(15, True), colour, anchor="mm")
            else:
                _rtl(draw, (x - 12, mid), "—", font(15), INK_SOFT)
        else:
            text = _cell_text(key, item, person)
            if text:
                _rtl(draw, (x - 10, mid), text, font(17), INK)
        x -= w


def _draw_plate(draw, left: int, mid: int, width: int, item: Dict[str, Any]) -> None:
    """A small white plate: number groups with the letter between them, and the
    region code on the left with the «ایران» caption, as on the metal plate."""
    h = 32
    draw.rounded_rectangle([left, mid - h // 2, left + width, mid + h // 2], radius=5,
                           fill=WHITE, outline=(176, 188, 200), width=1)
    region = _fa(item.get("region") or "")
    region_w = 62 if region else 0
    if region:
        draw.line([left + region_w, mid - h // 2 + 2, left + region_w, mid + h // 2 - 2],
                  fill=(200, 210, 220), width=1)
        _rtl(draw, (left + region_w // 2, mid - 9), "ایران", font(10), INK_SOFT, anchor="mm")
        _ltr(draw, (left + region_w // 2, mid + 6), region, font(15, True), INK, anchor="mm")
    # Each run is placed by hand instead of relying on bidi: with judges
    # Arabic-Indic digits next to one RTL letter, the letter kept drifting to the
    # end of the string. Two digit groups with the letter between them is the
    # only acceptable arrangement, so the positions are explicit.
    f = font(21, True)
    x = left + region_w + 8
    for piece in (_fa(item.get("part1") or ""), item.get("letter") or "",
                  _fa(item.get("part2") or "")):
        if not piece:
            continue
        _ltr(draw, (x, mid), piece, f, INK, anchor="lm")
        x += f.getlength(piece) + 5


def _draw_footer(draw, page: int, pages: int, total: int, made: str) -> None:
    y = PAGE_H - FOOTER_H
    draw.line([MARGIN, y, PAGE_W - MARGIN, y], fill=LINE, width=1)
    _rtl(draw, (PAGE_W - MARGIN, y + FOOTER_H // 2), made, font(14), INK_SOFT)
    _ltr(draw, (MARGIN, y + FOOTER_H // 2), f"{total} rows · {page}/{pages}",
         font(14), INK_SOFT, anchor="lm")


def iter_pages(
    items: Sequence[Dict[str, Any]],
    people: Dict[str, Dict[str, Any]] | None = None,
    meta: Dict[str, Any] | None = None,
):
    """Yield the pages one at a time.

    A page is 1240x1754 RGB, ~6.5 MB in memory. Holding every page of a 5000-row
    export at once took 1.6 GB and ended in a MemoryError — a bare 500 on the
    export. Building and writing one page at a time keeps the peak at one page.
    """
    meta = dict(meta or {})
    people = people or {}
    total = len(items)

    rows_per_page = max(1, (PAGE_H - HEADER_H - TABLE_HEAD_H - FOOTER_H - MARGIN) // ROW_H)
    pages = max(1, (total + rows_per_page - 1) // rows_per_page)

    made = "ساخته‌شده در " + jalali.format_datetime(datetime.now())
    meta.setdefault("title", "تاریخچه تردد")

    for p in range(pages):
        img, draw = _new_page()
        _draw_header(draw, meta, p + 1, pages)
        y = _draw_table_head(draw, HEADER_H + 18)
        chunk = items[p * rows_per_page:(p + 1) * rows_per_page]
        for i, item in enumerate(chunk):
            person = people.get(item.get("plate", ""))
            _draw_row(draw, y, p * rows_per_page + i + 1, item, person)
            y += ROW_H
        if not chunk:
            _rtl(draw, (PAGE_W // 2, HEADER_H + 120), "ترددی با این فیلترها ثبت نشده است",
                 font(22), INK_SOFT, anchor="mm")
        _draw_footer(draw, p + 1, pages, total, made)
        yield img


def build_pages(
    items: Sequence[Dict[str, Any]],
    people: Dict[str, Dict[str, Any]] | None = None,
    meta: Dict[str, Any] | None = None,
) -> List[Image.Image]:
    """Render the rows into page images (A4 at 150 dpi), one per page."""
    return list(iter_pages(items, people, meta))


def build_pdf(
    items: Sequence[Dict[str, Any]],
    people: Dict[str, Dict[str, Any]] | None = None,
    meta: Dict[str, Any] | None = None,
    dpi: int = DPI,
    quality: int = 80,
) -> bytes:
    """Render the detection rows into a multi-page A4 PDF and return its bytes.

    Written by hand rather than through Pillow's PDF writer, for two reasons a
    history export hits immediately: each page is embedded as a JPEG (a 5000-row
    report is a few MB instead of 38 MB of flate images), and the pages are
    produced and written one at a time, so peak memory is a single page instead
    of every page of the report at once.
    """
    meta = dict(meta or {})
    meta.setdefault("title", "تاریخچه تردد")

    out = io.BytesIO()
    # The binary comment tells tools the file is not text; without a header line
    # readers complain "invalid pdf header" even when the body parses.
    out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: Dict[int, int] = {}

    def write(oid: int, body: bytes) -> None:
        offsets[oid] = out.tell()
        out.write(b"%d 0 obj\n" % oid)
        out.write(body)
        out.write(b"\nendobj\n")

    # Points, not pixels: 1240 px at 150 dpi is an A4 page (595 x 842 pt).
    page_w = PAGE_W * 72.0 / dpi
    page_h = PAGE_H * 72.0 / dpi
    kids: List[int] = []
    for i, page in enumerate(iter_pages(items, people, meta)):
        buf = io.BytesIO()
        page.convert("RGB").save(buf, "JPEG", quality=quality)
        jpeg = buf.getvalue()
        page_id, content_id, image_id = 3 + 3 * i, 4 + 3 * i, 5 + 3 * i
        write(
            image_id,
            b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB "
            b"/BitsPerComponent 8 /Filter /DCTDecode /Length %d >>\nstream\n"
            % (PAGE_W, PAGE_H, len(jpeg)) + jpeg + b"\nendstream",
        )
        content = b"q %d 0 0 %d 0 0 cm /Im0 Do Q" % (PAGE_W, PAGE_H)
        write(content_id, b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        write(
            page_id,
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.2f %.2f] "
            b"/Resources << /XObject << /Im0 %d 0 R >> >> /Contents %d 0 R >>"
            % (page_w, page_h, image_id, content_id),
        )
        kids.append(page_id)

    write(
        2,
        b"<< /Type /Pages /Count %d /Kids [%s] >>"
        % (len(kids), b" ".join(b"%d 0 R" % k for k in kids)),
    )
    write(1, b"<< /Type /Catalog /Pages 2 0 R >>")

    size = max(offsets) + 1
    xref_at = out.tell()
    out.write(b"xref\n0 %d\n" % size)
    out.write(b"0000000000 65535 f \n")
    for oid in range(1, size):
        out.write(b"%010d 00000 n \n" % offsets[oid])
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (size, xref_at))
    return out.getvalue()
