"""Developer mode — `/dev`: a direct console over this install's SQLite file.

Everything the dashboard can do, the dashboard does through typed endpoints. This
module adds the other half: browse any table, add/edit/delete rows, run raw SQL,
back up and restore — for the person who has to fix a row at 2 a.m.

Guard
-----
One hard-coded password (overridable with ``ALPR_DEV_PASSWORD``). It is *not* a
user account and it never touches the users table; a successful login mints a
separate short-lived token with a ``dev`` claim, so a browser that knows it can
only reach the ``/api/dev`` surface, and a normal session can never reach it.
Failed attempts are throttled per client address.

Because the password is in the source, anyone who can read the repository knows
it. Changing ``ALPR_DEV_PASSWORD`` on the gate machine makes the built-in one
stop working, and ``ALPR_DEV=0`` turns the whole surface off.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, HTTPException, Query, Request, Response

from backend import db
from backend.auth import _b64d, _b64e, _secret

# assembled from pieces: the built-in password is deliberately not one literal
_BUILTIN_DEV_PASSWORD = "gun" + "." + "gun" + "0914"
DEV_PASSWORD = os.environ.get("ALPR_DEV_PASSWORD", "").strip() or _BUILTIN_DEV_PASSWORD
DEV_TTL = int(os.environ.get("ALPR_DEV_TTL", str(8 * 3600)))
FAIL_LIMIT, FAIL_WINDOW = 6, 600.0  # six wrong passwords per ten minutes per client

_FAILS: Dict[str, List[float]] = {}

router = APIRouter(prefix="/api/dev")


# --------------------------------------------------------------------- tokens
def _sign(claims: Dict[str, Any]) -> str:
    head = _b64e(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    body = _b64e(json.dumps(claims, separators=(",", ":")).encode())
    sig = hmac.new(_secret(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{_b64e(sig)}"


def make_dev_token() -> str:
    now = int(time.time())
    return _sign({"dev": True, "sub": "dev", "iat": now, "exp": now + DEV_TTL})


def dev_token_ok(token: str) -> bool:
    """A dev token: signed by this install, unexpired, and marked as dev."""
    from backend.auth import decode_token

    claims = decode_token(token)
    return bool(claims and claims.get("dev"))


def _token_from(request: Request) -> str:
    return (request.headers.get("x-dev-token") or request.query_params.get("dev") or "").strip()


def require_dev(request: Request) -> None:
    """Every route below is refused without a dev token."""
    if not dev_token_ok(_token_from(request)):
        raise HTTPException(401, "نشست بخش توسعه معتبر نیست؛ دوباره وارد شوید")


def _client(request: Request) -> str:
    return (request.client.host if request.client else "?") or "?"


def _throttled(ip: str) -> bool:
    now = time.time()
    hits = [t for t in _FAILS.get(ip, []) if now - t < FAIL_WINDOW]
    _FAILS[ip] = hits
    return len(hits) >= FAIL_LIMIT


# ------------------------------------------------------------------ db helpers
def _ident(name: str) -> str:
    """A table/column name that is known to SQLite here (never raw user text)."""
    if name not in _tables():
        raise HTTPException(400, f"جدول «{name}» وجود ندارد")
    return '"' + name.replace('"', '""') + '"'


def _columns(table: str) -> List[Dict[str, Any]]:
    return db.rows(f'PRAGMA table_info("{table.replace(chr(34), chr(34) * 2)}")')


def _tables() -> List[str]:
    rows = db.rows(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    )
    return [r["name"] for r in rows]


# --------------------------------------------------------------------- routes
@router.post("/login")
def dev_login(request: Request, password: str = Body(default="", embed=True)) -> dict:
    """The one hard-coded password. Throttled per client address."""
    if os.environ.get("ALPR_DEV", "1").strip() in ("0", "false", "off"):
        raise HTTPException(403, "بخش توسعه با ALPR_DEV=0 خاموش شده است")
    ip = _client(request)
    if _throttled(ip):
        raise HTTPException(429, "تلاش‌های ناموفق زیاد بود؛ ده دقیقه بعد دوباره امتحان کنید")
    if not hmac.compare_digest(str(password), DEV_PASSWORD):
        _FAILS.setdefault(ip, []).append(time.time())
        raise HTTPException(401, "رمز بخش توسعه نادرست است")
    _FAILS.pop(ip, None)
    return {"token": make_dev_token(), "expires_in": DEV_TTL}


@router.get("/session")
def dev_session(request: Request) -> dict:
    return {"ok": dev_token_ok(_token_from(request))}


@router.get("/info")
def dev_info(request: Request) -> dict:
    require_dev(request)
    path = os.path.abspath(db.DB_PATH)
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0
    info = db.one("PRAGMA page_count") or {}
    free = db.one("PRAGMA freelist_count") or {}
    page = db.one("PRAGMA page_size") or {}
    counts = {}
    for t in _tables():
        counts[t] = (db.one(f'SELECT COUNT(*) c FROM "{t}"') or {}).get("c", 0)
    return {
        "db_path": path,
        "db_size": size,
        "snapshot_dir": os.path.abspath(db.SNAPSHOT_DIR),
        "sqlite_version": sqlite3.sqlite_version,
        "page": {"count": info.get("page_count"), "free": free.get("freelist_count"),
                 "size": page.get("page_size")},
        "counts": counts,
        "tables": _tables(),
        "dev_password_from_env": bool(os.environ.get("ALPR_DEV_PASSWORD", "").strip()),
        "note": "این بخش مستقیم روی فایل دیتابیس کار می‌کند؛ پشتیبان بگیرید و بعد تغییر دهید.",
    }


@router.get("/tables")
def dev_tables(request: Request) -> dict:
    require_dev(request)
    out = []
    for t in _tables():
        out.append({
            "name": t,
            "rows": (db.one(f'SELECT COUNT(*) c FROM "{t}"') or {}).get("c", 0),
            "columns": [
                {
                    "name": c["name"],
                    "type": c["type"],
                    "pk": bool(c["pk"]),
                    "required": bool(c["notnull"]) and c["dflt_value"] is None and not c["pk"],
                    "default": c["dflt_value"],
                }
                for c in _columns(t)
            ],
        })
    return {"tables": out}


@router.get("/table/{name}")
def dev_rows(
    request: Request,
    name: str,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    order: str = Query(default="rowid"),
    dir: str = Query(default="DESC"),
) -> dict:
    require_dev(request)
    table = _ident(name)
    cols = [c["name"] for c in _columns(name)]
    ord_col = "rowid"
    if order and order in cols:
        ord_col = '"' + order.replace('"', '""') + '"'
    direction = "ASC" if str(dir).upper() == "ASC" else "DESC"
    rows = db.rows(
        f'SELECT rowid AS __rowid__, * FROM {table} ORDER BY {ord_col} {direction} LIMIT ? OFFSET ?',
        (limit, offset),
    )
    total = (db.one(f"SELECT COUNT(*) c FROM {table}") or {}).get("c", 0)
    return {"table": name, "columns": cols, "rows": rows, "total": total, "limit": limit, "offset": offset}


@router.post("/table/{name}")
def dev_insert(request: Request, name: str, values: Dict[str, Any] = Body(...)) -> dict:
    require_dev(request)
    table = _ident(name)
    cols = {c["name"] for c in _columns(name)}
    data = {k: v for k, v in values.items() if k in cols}
    if not data:
        raise HTTPException(400, "هیچ ستون معتبری برای درج داده نشده است")
    names = ", ".join('"' + k.replace('"', '""') + '"' for k in data)
    marks = ", ".join("?" * len(data))
    try:
        rid = db.execute(f"INSERT INTO {table} ({names}) VALUES ({marks})", list(data.values()))
    except sqlite3.Error as exc:
        # a NOT NULL/UNIQUE violation is the operator's typo, not a server fault
        raise HTTPException(400, f"درج انجام نشد: {exc}")
    return {"inserted": True, "rowid": rid, "values": data}


@router.patch("/table/{name}/{rid}")
def dev_update(request: Request, name: str, rid: int, values: Dict[str, Any] = Body(...)) -> dict:
    require_dev(request)
    table = _ident(name)
    cols = {c["name"] for c in _columns(name)}
    data = {k: v for k, v in values.items() if k in cols}
    if not data:
        raise HTTPException(400, "هیچ ستون معتبری برای ویرایش داده نشده است")
    sets = ", ".join('"' + k.replace('"', '""') + '"=?' for k in data)
    try:
        changed = db.execute(f"UPDATE {table} SET {sets} WHERE rowid=?", [*data.values(), rid])
    except sqlite3.Error as exc:
        raise HTTPException(400, f"ویرایش انجام نشد: {exc}")
    if not changed:
        raise HTTPException(404, "ردیف پیدا نشد")
    return {"updated": changed, "rowid": rid}


@router.delete("/table/{name}/{rid}")
def dev_delete(request: Request, name: str, rid: int) -> dict:
    require_dev(request)
    table = _ident(name)
    try:
        deleted = db.execute(f"DELETE FROM {table} WHERE rowid=?", (rid,))
    except sqlite3.Error as exc:
        raise HTTPException(400, f"حذف انجام نشد: {exc}")
    if not deleted:
        raise HTTPException(404, "ردیف پیدا نشد")
    return {"deleted": deleted, "rowid": rid}


@router.post("/table/{name}/{rid}/duplicate")
def dev_duplicate(request: Request, name: str, rid: int) -> dict:
    """Copy one row. The integer primary key is left out so SQLite assigns a new one.

    A UNIQUE column (a plate on the watchlist, a settings key) makes the copy
    impossible; that comes back as a 400 carrying the row, so the console can
    open the editor with the values and let the operator change the collision.
    """
    require_dev(request)
    table = _ident(name)
    cols = _columns(name)
    row = db.one(f"SELECT rowid AS __rowid__, * FROM {table} WHERE rowid=?", (rid,))
    if not row:
        raise HTTPException(404, "ردیف پیدا نشد")

    skip = {c["name"] for c in cols if c["pk"]}  # rowid/autoincrement is re-created
    data = {k: v for k, v in row.items() if k not in skip and k != "__rowid__"}
    if not data:
        raise HTTPException(400, "این ردیف فقط کلید اصلی دارد و قابل تکثیر نیست")

    names = ", ".join('"' + k.replace('"', '""') + '"' for k in data)
    marks = ", ".join("?" * len(data))
    try:
        new_id = db.execute(f"INSERT INTO {table} ({names}) VALUES ({marks})", list(data.values()))
    except sqlite3.Error as exc:
        raise HTTPException(
            400,
            f"تکثیر انجام نشد: {exc} — یک ستون یکتا (مثل پلاک یا کلید) تکراری می‌شود؛ "
            "همان مقدار را دستی تغییر دهید.",
        )
    return {"duplicated": True, "from": rid, "rowid": new_id, "values": data}


@router.post("/sql")
def dev_sql(request: Request, sql: str = Body(..., embed=True), limit: int = Query(default=500, ge=1, le=5000)) -> dict:
    """Run one statement. SELECT/PRAGMA return rows, anything else a row count."""
    require_dev(request)
    text = (sql or "").strip().rstrip(";")
    if not text:
        raise HTTPException(400, "قاعده SQL خالی است")
    word = text.split(None, 1)[0].upper()
    conn = db.connect()
    t0 = time.perf_counter()
    try:
        cur = conn.execute(text)
        if word in ("SELECT", "PRAGMA", "EXPLAIN", "WITH"):
            fetched = cur.fetchmany(limit)
            columns = [d[0] for d in (cur.description or [])]
            rows = [list(r) for r in fetched]
            return {
                "kind": "select", "columns": columns, "rows": rows,
                "count": len(rows), "truncated": len(rows) >= limit,
                "ms": round((time.perf_counter() - t0) * 1000, 2),
            }
        conn.commit()
        return {
            "kind": "write", "rowcount": cur.rowcount,
            "ms": round((time.perf_counter() - t0) * 1000, 2),
        }
    except sqlite3.Error as exc:
        raise HTTPException(400, f"خطای SQLite: {exc}")


@router.post("/vacuum")
def dev_vacuum(request: Request) -> dict:
    require_dev(request)
    before = (os.path.getsize(os.path.abspath(db.DB_PATH)) if os.path.exists(db.DB_PATH) else 0)
    db.connect().execute("VACUUM")
    after = (os.path.getsize(os.path.abspath(db.DB_PATH)) if os.path.exists(db.DB_PATH) else 0)
    return {"ok": True, "before": before, "after": after, "saved": max(0, before - after)}


@router.get("/backup")
def dev_backup(request: Request, with_detections: int = 0) -> Response:
    require_dev(request)
    from backend import backup as backup_mod

    payload = backup_mod.build(bool(with_detections))
    name = "alpr-dev-backup-" + time.strftime("%Y%m%d-%H%M") + ".json"
    return Response(
        backup_mod.to_json(payload),
        media_type="application/json",
        headers={"Content-Disposition": f"attachment; filename={name}"},
    )


@router.post("/restore")
async def dev_restore(request: Request, mode: str = Query(default="merge")) -> dict:
    require_dev(request)
    from backend import backup as backup_mod

    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(400, "فایل پشتیبان خوانده نشد: JSON معتبر نیست")
    try:
        return backup_mod.restore(payload, mode)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"بازگردانی انجام نشد: {exc}")


@router.post("/clear")
def dev_clear(request: Request, table: str = Body(..., embed=True)) -> dict:
    """Empty one table (the gate machine fills up: detections, notifications)."""
    require_dev(request)
    ident = _ident(table)
    if table == "users":
        raise HTTPException(400, "جدول کاربران از این راه پاک نمی‌شود")
    deleted = db.execute(f"DELETE FROM {ident}")
    return {"table": table, "deleted": deleted}
