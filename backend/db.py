"""SQLite persistence for cameras, detections and watchlists."""
from __future__ import annotations

import os
import sqlite3
import threading
from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional

DB_PATH = os.environ.get("ALPR_DB", os.path.join(os.path.dirname(__file__), "..", "data", "alpr.db"))
SNAPSHOT_DIR = os.environ.get(
    "ALPR_SNAPSHOTS", os.path.join(os.path.dirname(__file__), "..", "data", "snapshots")
)

_local = threading.local()
_init_lock = threading.Lock()
_initialised = False

SCHEMA = """
CREATE TABLE IF NOT EXISTS cameras (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    direction TEXT NOT NULL DEFAULT 'both',   -- entry | exit | both
    enabled INTEGER NOT NULL DEFAULT 1,
    always_on INTEGER NOT NULL DEFAULT 1,
    fps_limit REAL NOT NULL DEFAULT 4.0,
    conf REAL NOT NULL DEFAULT 0.35,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS detections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    camera_id INTEGER,
    camera_name TEXT,
    plate TEXT NOT NULL,             -- compact: 81و63813
    plate_display TEXT NOT NULL,     -- 81 و 638 - ایران 13
    part1 TEXT, letter TEXT, part2 TEXT, region TEXT,
    province TEXT, usage TEXT,
    det_conf REAL, ocr_conf REAL,
    direction TEXT,
    snapshot TEXT,                   -- plate crop jpg (ASCII filename)
    frame_snapshot TEXT,             -- full annotated frame jpg at that moment
    list_match TEXT,                 -- whitelist | blacklist | NULL
    latency_ms REAL
);
CREATE INDEX IF NOT EXISTS idx_det_ts ON detections(ts);
CREATE INDEX IF NOT EXISTS idx_det_plate ON detections(plate);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS watchlist (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plate TEXT NOT NULL,
    name TEXT,                                     -- full name, kept for compatibility
    first_name TEXT,                               -- نام
    family TEXT,                                   -- نام خانوادگی
    vehicle TEXT,                                  -- نوع خودرو
    list_type TEXT NOT NULL DEFAULT 'whitelist',   -- whitelist | blacklist
    note TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(plate, list_type)
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    list_type TEXT NOT NULL,          -- whitelist | blacklist
    plate TEXT NOT NULL,
    plate_display TEXT,
    camera_id INTEGER,
    camera_name TEXT,
    person TEXT,                      -- who the plate belongs to, when listed
    vehicle TEXT,
    detection_id INTEGER,             -- row in detections, when it has one
    snapshot TEXT,
    frame_snapshot TEXT,
    gate INTEGER NOT NULL DEFAULT 0,  -- was the gate asked to open
    alarm INTEGER NOT NULL DEFAULT 0, -- should the client ring the alarm
    seen INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_noti_ts ON notifications(ts);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT,
    role TEXT NOT NULL DEFAULT 'operator',   -- admin | operator
    pass_hash TEXT NOT NULL,                 -- scrypt$n$r$p$salt$hash
    active INTEGER NOT NULL DEFAULT 1,
    token_ver INTEGER NOT NULL DEFAULT 1,    -- bumped to invalidate old tokens
    created_at TEXT NOT NULL,
    last_login TEXT
);
"""


def use_path(path: str) -> None:
    """Point the module at another database file (tests, tooling, migrations).

    ``DB_PATH`` is read at import time and the connection is cached per thread,
    so switching databases at runtime needs an explicit reset - assigning the env
    var after import does nothing.
    """
    global DB_PATH, _initialised
    DB_PATH = os.path.abspath(path)
    conn = getattr(_local, "conn", None)
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
    _local.conn = None
    _initialised = False


def connect() -> sqlite3.Connection:
    global _initialised
    conn = getattr(_local, "conn", None)
    if conn is None:
        os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
        os.makedirs(SNAPSHOT_DIR, exist_ok=True)
        conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        _local.conn = conn
    if not _initialised:
        with _init_lock:
            if not _initialised:
                conn.executescript(SCHEMA)
                _migrate(conn)
                conn.commit()
                _initialised = True
    return conn


MIGRATIONS = {
    "frame_snapshot": "ALTER TABLE detections ADD COLUMN frame_snapshot TEXT",
    "latency_ms": "ALTER TABLE detections ADD COLUMN latency_ms REAL",
    "bbox": "ALTER TABLE detections ADD COLUMN bbox TEXT",
    "plate_type": "ALTER TABLE detections ADD COLUMN plate_type TEXT",
    # richer decode from models/plate_data.json + the vehicle gate / tracker
    "area": "ALTER TABLE detections ADD COLUMN area TEXT",
    "vehicle": "ALTER TABLE detections ADD COLUMN vehicle TEXT",
    "votes": "ALTER TABLE detections ADD COLUMN votes INTEGER",
    "track_id": "ALTER TABLE detections ADD COLUMN track_id INTEGER",
    "plate_color": "ALTER TABLE detections ADD COLUMN plate_color TEXT",
    # per-camera region of interest, normalised polygon as JSON
    "cam_region": "ALTER TABLE cameras ADD COLUMN region TEXT",
    # people, not just plates: who the vehicle belongs to
    "watch_first_name": "ALTER TABLE watchlist ADD COLUMN first_name TEXT",
    "watch_family": "ALTER TABLE watchlist ADD COLUMN family TEXT",
    "watch_vehicle": "ALTER TABLE watchlist ADD COLUMN vehicle TEXT",
}


def _migrate(conn: sqlite3.Connection) -> None:
    # canonical Latin digits in stored plates (models emit different digit scripts)
    flag = conn.execute("SELECT value FROM settings WHERE key='migrated_digit_script'").fetchone()
    if not flag:
        try:
            from engine.reader import to_latin_digits

            rows = conn.execute("SELECT id, plate, part1, part2, region FROM detections").fetchall()
            for r in rows:
                conn.execute(
                    "UPDATE detections SET plate=?, part1=?, part2=?, region=? WHERE id=?",
                    (
                        to_latin_digits(r["plate"]), to_latin_digits(r["part1"] or ""),
                        to_latin_digits(r["part2"] or ""), to_latin_digits(r["region"] or ""), r["id"],
                    ),
                )
            for w in conn.execute("SELECT id, plate FROM watchlist").fetchall():
                conn.execute("UPDATE watchlist SET plate=? WHERE id=?", (to_latin_digits(w["plate"]), w["id"]))
            conn.execute(
                "INSERT OR REPLACE INTO settings(key,value,updated_at) VALUES('migrated_digit_script','1',?)",
                (now_iso(),),
            )
        except Exception:
            pass
    # per-camera conf now means "override"; 0.35 was the old hardcoded default
    flag = conn.execute("SELECT value FROM settings WHERE key='migrated_camera_conf'").fetchone()
    if not flag:
        try:
            conn.execute("UPDATE cameras SET conf=0 WHERE conf=0.35")
            conn.execute(
                "INSERT OR REPLACE INTO settings(key,value,updated_at) VALUES('migrated_camera_conf','1',?)",
                (now_iso(),),
            )
        except sqlite3.OperationalError:
            pass
    """Add columns introduced after the first release (idempotent)."""
    have = {row[1] for row in conn.execute("PRAGMA table_info(detections)")}
    for col, sql in MIGRATIONS.items():
        if col not in have:
            try:
                conn.execute(sql)
            except sqlite3.OperationalError:
                pass


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def rows(sql: str, params: Iterable[Any] = ()) -> List[Dict[str, Any]]:
    return [dict(r) for r in connect().execute(sql, tuple(params)).fetchall()]


def one(sql: str, params: Iterable[Any] = ()) -> Optional[Dict[str, Any]]:
    r = connect().execute(sql, tuple(params)).fetchone()
    return dict(r) if r else None


def execute(sql: str, params: Iterable[Any] = ()) -> int:
    conn = connect()
    cur = conn.execute(sql, tuple(params))
    conn.commit()
    return cur.lastrowid or cur.rowcount


# ------------------------------------------------------------------ cameras
def list_cameras() -> List[Dict[str, Any]]:
    return rows("SELECT * FROM cameras ORDER BY id")


def get_camera(cid: int) -> Optional[Dict[str, Any]]:
    return one("SELECT * FROM cameras WHERE id=?", (cid,))


def add_camera(name: str, url: str, direction: str = "both", fps_limit: float = 4.0, conf: float = 0.35) -> int:
    return execute(
        "INSERT INTO cameras(name,url,direction,enabled,always_on,fps_limit,conf,created_at)"
        " VALUES(?,?,?,1,1,?,?,?)",
        (name, url, direction, fps_limit, conf, now_iso()),
    )


def update_camera(cid: int, **fields: Any) -> None:
    allowed = {"name", "url", "direction", "enabled", "always_on", "fps_limit", "conf", "region"}
    sets, vals = [], []
    for k, v in fields.items():
        if k in allowed and v is not None:
            sets.append(f"{k}=?")
            vals.append(int(v) if isinstance(v, bool) else v)
    if sets:
        vals.append(cid)
        execute(f"UPDATE cameras SET {', '.join(sets)} WHERE id=?", vals)


def delete_camera(cid: int) -> None:
    execute("DELETE FROM cameras WHERE id=?", (cid,))


# ------------------------------------------------------------------ watchlist
def list_watchlist() -> List[Dict[str, Any]]:
    return rows("SELECT * FROM watchlist ORDER BY list_type, plate")


def add_watch(
    plate: str,
    name: str = "",
    list_type: str = "whitelist",
    note: str = "",
    first_name: str = "",
    family: str = "",
    vehicle: str = "",
) -> int:
    """Insert (or replace) one person on the white/black list.

    ``name`` is derived from the parts when only first_name/family are given, so
    older callers and the existing UI keep working.
    """
    full = (name or f"{first_name} {family}".strip()).strip()
    return execute(
        "INSERT OR REPLACE INTO watchlist(plate,name,first_name,family,vehicle,list_type,note,created_at)"
        " VALUES(?,?,?,?,?,?,?,?)",
        (plate, full, first_name, family, vehicle, list_type, note, now_iso()),
    )


def update_watch(
    wid: int,
    plate: str,
    name: str = "",
    list_type: str = "whitelist",
    note: str = "",
    first_name: str = "",
    family: str = "",
    vehicle: str = "",
) -> int:
    """Rewrite one watchlist row in place (the plate itself may be corrected)."""
    full = (name or f"{first_name} {family}".strip()).strip()
    return execute(
        "UPDATE watchlist SET plate=?, name=?, first_name=?, family=?, vehicle=?,"
        " list_type=?, note=? WHERE id=?",
        (plate, full, first_name, family, vehicle, list_type, note, wid),
    )


def watch_for(plate: str) -> Optional[Dict[str, Any]]:
    """Full watchlist row for a plate (person details), or None."""
    return one("SELECT * FROM watchlist WHERE plate=?", (plate,))


def watch_map() -> Dict[str, Dict[str, Any]]:
    """plate -> row, for annotating lists of detections in one query."""
    return {r["plate"]: r for r in rows("SELECT * FROM watchlist")}


def delete_watch(wid: int) -> None:
    execute("DELETE FROM watchlist WHERE id=?", (wid,))


def match_watch(plate: str) -> Optional[str]:
    r = one("SELECT list_type FROM watchlist WHERE plate=?", (plate,))
    return r["list_type"] if r else None


# ------------------------------------------------------------- notifications
def add_notification(n: Dict[str, Any]) -> int:
    """Store one white/black list alert (the bell in the header reads these)."""
    fields = [
        "ts", "list_type", "plate", "plate_display", "camera_id", "camera_name",
        "person", "vehicle", "detection_id", "snapshot", "frame_snapshot","gate", "alarm", "seen",
    ]
    vals = [n.get(f) for f in fields]
    nid = execute(
        f"INSERT INTO notifications({','.join(fields)}) VALUES({','.join('?' * len(fields))})", vals
    )
    # Keep the table bounded: the history page holds the real archive, this is
    # only the alert feed, so the oldest rows beyond 2000 are dropped.
    try:
        execute(
            "DELETE FROM notifications WHERE id <= (SELECT MAX(id) FROM notifications) - 2000"
        )
    except Exception:
        pass
    return nid


def list_notifications(limit: int = 50, unseen_only: bool = False) -> List[Dict[str, Any]]:
    sql = "SELECT * FROM notifications"
    if unseen_only:
        sql += " WHERE seen=0"
    sql += " ORDER BY id DESC LIMIT ?"
    return rows(sql, (max(1, min(limit, 500)),))


def unseen_notifications() -> int:
    r = one("SELECT COUNT(*) c FROM notifications WHERE seen=0")
    return int((r or {}).get("c") or 0)


def mark_notifications_seen(ids: Optional[List[int]] = None) -> int:
    if ids:
        marks = ",".join("?" * len(ids))
        return execute(f"UPDATE notifications SET seen=1 WHERE id IN ({marks})", ids)
    return execute("UPDATE notifications SET seen=1 WHERE seen=0")


def clear_notifications() -> int:
    return execute("DELETE FROM notifications")


# ---------------------------------------------------------------- detections
def add_detection(d: Dict[str, Any]) -> int:
    fields = [
        "ts", "camera_id", "camera_name", "plate", "plate_display", "part1", "letter",
        "part2", "region", "province", "usage", "det_conf", "ocr_conf", "direction",
        "snapshot", "frame_snapshot", "list_match", "latency_ms", "bbox", "plate_type",
        "area", "vehicle", "votes", "track_id", "plate_color",
    ]
    vals = [d.get(f) for f in fields]
    return execute(
        f"INSERT INTO detections({','.join(fields)}) VALUES({','.join('?' * len(fields))})", vals
    )


def _day_bound(value: str, edge: str) -> str:
    """Whole-day bound for a date, or the timestamp as given."""
    v = str(value).replace("T", " ").strip()
    return v if len(v) > 10 else f"{v} {edge}"


def query_detections(
    plate: str | None = None,
    camera_id: int | None = None,
    province: str | None = None,
    list_match: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = 100,
    offset: int = 0,
    area: str | None = None,
) -> List[Dict[str, Any]]:
    sql = "SELECT * FROM detections WHERE 1=1"
    p: List[Any] = []
    if plate:
        sql += " AND plate LIKE ?"
        p.append(f"%{plate}%")
    if camera_id:
        sql += " AND camera_id=?"
        p.append(camera_id)
    if province:
        sql += " AND province=?"
        p.append(province)
    if area:
        sql += " AND area=?"
        p.append(area)
    if list_match:
        sql += " AND list_match=?"
        p.append(list_match)
    # date_from / date_to accept a plain date (whole day) or a full timestamp
    # ("2026-01-31T14:30"), so the UI can filter by time as well as by day.
    #
    # Both timestamps are compared with the same separator: rows have been
    # written as both "2026-11-30 08:00:00" (backups, imports) and
    # "2026-11-30T08:00:00" (now_iso), and a text comparison across the two
    # hides every row of the chosen day, because " " sorts before "T".
    if date_from:
        sql += " AND replace(ts,'T',' ') >= ?"
        p.append(_day_bound(date_from, "00:00:00"))
    if date_to:
        sql += " AND replace(ts,'T',' ') <= ?"
        p.append(_day_bound(date_to, "23:59:59"))
    sql += " ORDER BY id DESC LIMIT ? OFFSET ?"
    p += [limit, offset]
    return rows(sql, p)


def recent_same_plate(plate: str, camera_id: int, seconds: int = 8) -> Optional[Dict[str, Any]]:
    since = (datetime.now() - timedelta(seconds=seconds)).isoformat(timespec="seconds")
    return one(
        "SELECT * FROM detections WHERE plate=? AND camera_id=? AND ts>=? ORDER BY id DESC LIMIT 1",
        (plate, camera_id, since),
    )


def stats() -> Dict[str, Any]:
    today = datetime.now().date().isoformat()
    total = one("SELECT COUNT(*) c FROM detections")["c"]
    today_c = one("SELECT COUNT(*) c FROM detections WHERE ts LIKE ?", (today + "%",))["c"]
    unique = one("SELECT COUNT(DISTINCT plate) c FROM detections")["c"]
    black = one("SELECT COUNT(*) c FROM detections WHERE list_match='blacklist'")["c"]
    white = one("SELECT COUNT(*) c FROM detections WHERE list_match='whitelist'")["c"]
    hourly = rows(
        "SELECT substr(ts,12,2) h, COUNT(*) c FROM detections WHERE ts LIKE ? GROUP BY h ORDER BY h",
        (today + "%",),
    )
    top_prov = rows(
        "SELECT province, COUNT(*) c FROM detections WHERE province IS NOT NULL"
        " AND province<>'نامشخص' GROUP BY province ORDER BY c DESC LIMIT 6"
    )
    cams = one("SELECT COUNT(*) c FROM cameras")["c"]
    return {
        "total": total,
        "today": today_c,
        "unique_plates": unique,
        "blacklist_hits": black,
        "whitelist_hits": white,
        "cameras": cams,
        "hourly": hourly,
        "top_provinces": top_prov,
    }


# ------------------------------------------------------------------- details
def detection(cid: int) -> Optional[Dict[str, Any]]:
    return one("SELECT * FROM detections WHERE id=?", (cid,))


def plate_history(plate: str, limit: int = 30) -> List[Dict[str, Any]]:
    """Every sighting of one plate, newest first (its own travel timeline)."""
    return rows(
        "SELECT id, ts, camera_id, camera_name, direction, det_conf, ocr_conf,"
        " snapshot, frame_snapshot, list_match"
        " FROM detections WHERE plate=? ORDER BY id DESC LIMIT ?",
        (plate, limit),
    )


def plate_summary(plate: str) -> Dict[str, Any]:
    r = one(
        "SELECT COUNT(*) sightings, MIN(ts) first_seen, MAX(ts) last_seen,"
        " COUNT(DISTINCT camera_id) cameras FROM detections WHERE plate=?",
        (plate,),
    ) or {}
    return r


def cameras_seen(plate: str) -> List[Dict[str, Any]]:
    return rows(
        "SELECT camera_name, direction, COUNT(*) hits, MAX(ts) last_seen"
        " FROM detections WHERE plate=? GROUP BY camera_name, direction ORDER BY hits DESC",
        (plate,),
    )


# -------------------------------------------------------------------- settings
def get_all_settings() -> Dict[str, str]:
    return {r["key"]: r["value"] for r in rows("SELECT key, value FROM settings")}


def set_settings(values: Dict[str, Any]) -> None:
    conn = connect()
    now = now_iso()
    for k, v in values.items():
        conn.execute(
            "INSERT INTO settings(key, value, updated_at) VALUES(?,?,?)"
            " ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (k, str(v), now),
        )
    conn.commit()
