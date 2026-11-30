"""Backup and restore of everything this install knows.

A backup is one JSON file: settings, cameras (with their region polygons) and
the watchlist with the people on it. Detection rows are optional — they are
the only part that grows without bound, so they are opt-in.

Restore runs in one transaction per table and reports what it did. Two modes:

* ``replace`` — the file becomes the truth; tables are emptied first.
* ``merge``   — rows already present are kept, missing ones are added, so an
  older backup cannot wipe newer entries.

Snapshot images are not copied: they live in the snapshot directory and the
restored detection rows point at names that may not exist locally. The UI says
so.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, List

from . import db
from .settings import store as settings_store

FORMAT = "persian-alpr-backup"
VERSION = 1

CAMERA_FIELDS = ("name", "url", "direction", "enabled", "always_on", "fps_limit", "conf")
WATCH_FIELDS = ("plate", "name", "first_name", "family", "vehicle", "list_type", "note")
DETECTION_FIELDS = (
    "ts", "camera_id", "camera_name", "plate", "plate_display", "part1", "letter",
    "part2", "region", "province", "usage", "det_conf", "ocr_conf", "direction",
    "snapshot", "frame_snapshot", "list_match", "latency_ms", "bbox", "plate_type",
    "area", "vehicle", "votes", "track_id", "plate_color",
)


def _region_text(region) -> str | None:
    from engine import region as region_mod

    pts = region_mod.from_json(region) if isinstance(region, str) else region
    return region_mod.to_json(pts) if pts else None


def build(with_detections: bool = False, limit_detections: int = 100000) -> Dict[str, Any]:
    """Everything needed to bring this install back on another machine."""
    cameras: List[Dict[str, Any]] = []
    for c in db.list_cameras():
        item = {k: c.get(k) for k in CAMERA_FIELDS}
        item["region"] = db_region(c)
        cameras.append(item)

    watch = []
    for w in db.list_watchlist():
        item = {k: w.get(k) for k in WATCH_FIELDS}
        item["created_at"] = w.get("created_at")
        watch.append(item)

    payload: Dict[str, Any] = {
        "format": FORMAT,
        "version": VERSION,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "counts": {
            "settings": len(settings_store.get()),
            "cameras": len(cameras),
            "watchlist": len(watch),
        },
        "settings": settings_store.get(),
        "cameras": cameras,
        "watchlist": watch,
    }
    if with_detections:
        dets = db.rows("SELECT * FROM detections ORDER BY id", [])
        payload["detections"] = [
            {k: d.get(k) for k in DETECTION_FIELDS} for d in dets[:limit_detections]
        ]
        payload["counts"]["detections"] = len(payload["detections"])
    return payload


def db_region(camera: Dict[str, Any]) -> Any:
    """Region as stored in the database row (already JSON text) or normalised."""
    from engine import region as region_mod

    raw = camera.get("region")
    pts = region_mod.from_json(raw) if isinstance(raw, str) else raw
    return [[round(x, 4), round(y, 4)] for x, y in pts] if pts else None


def _validate(payload: Any) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("فایل پشتیبان معتبر نیست: ساختار JSON نبود")
    if payload.get("format") != FORMAT:
        raise ValueError("این فایل پشتیبان مربوط به این برنامه نیست (format نامعتبر)")
    version = payload.get("version")
    if not isinstance(version, int) or version > VERSION:
        raise ValueError(f"نسخه فایل پشتیبان پشتیبانی نمیشود: {version}")
    return payload


def restore(payload: Any, mode: str = "merge") -> Dict[str, Any]:
    """Write a backup back into the database; returns per-table counts."""
    if mode not in ("merge", "replace"):
        raise ValueError("mode باید merge یا replace باشد")
    payload = _validate(payload)

    result: Dict[str, Any] = {"mode": mode, "settings": 0, "cameras": 0, "watchlist": 0,
                              "detections": 0, "skipped": 0}

    # ---------------------------------------------------------------- settings
    settings = payload.get("settings") or {}
    if isinstance(settings, dict) and settings:
        settings_store.update(settings)   # update() drops keys it does not know
        result["settings"] = len(settings)

    # ----------------------------------------------------------------- cameras
    cams = payload.get("cameras") or []
    if mode == "replace":
        for cam in db.list_cameras():
            db.delete_camera(int(cam["id"]))
    existing = {str(c.get("name") or "").strip(): c for c in db.list_cameras()}
    for cam in cams:
        if not isinstance(cam, dict) or not cam.get("name") or not cam.get("url"):
            result["skipped"] += 1
            continue
        name = str(cam["name"]).strip()
        if mode == "merge" and name in existing:
            result["skipped"] += 1
            continue
        try:
            region = _region_text(cam.get("region"))
        except Exception:  # a broken polygon must not abort the whole restore
            region = None
        cid = db.add_camera(
            name,
            str(cam.get("url")).strip(),
            cam.get("direction") if cam.get("direction") in ("entry", "exit", "both") else "both",
            float(cam.get("fps_limit") or 4.0),
            float(cam.get("conf") or 0.35),
        )
        db.update_camera(
            cid,
            enabled=int(bool(cam.get("enabled", 1))),
            always_on=int(bool(cam.get("always_on", 1))),
            region=region,
        )
        result["cameras"] += 1

    # --------------------------------------------------------------- watchlist
    if mode == "replace":
        db.execute("DELETE FROM watchlist", [])
    seen = {(w.get("plate"), w.get("list_type")) for w in db.list_watchlist()}
    for w in payload.get("watchlist") or []:
        if not isinstance(w, dict) or not str(w.get("plate") or "").strip():
            result["skipped"] += 1
            continue
        key = (w.get("plate"), w.get("list_type") or "whitelist")
        if mode == "merge" and key in seen:
            result["skipped"] += 1
            continue
        db.add_watch(
            str(w.get("plate")).strip(),
            str(w.get("name") or ""),
            key[1],
            str(w.get("note") or ""),
            first_name=str(w.get("first_name") or ""),
            family=str(w.get("family") or ""),
            vehicle=str(w.get("vehicle") or ""),
        )
        seen.add(key)
        result["watchlist"] += 1

    # -------------------------------------------------------------- detections
    dets = payload.get("detections") or []
    if dets:
        if mode == "replace":
            db.execute("DELETE FROM detections", [])
        have = {
            (r["plate"], r["ts"])
            for r in db.rows("SELECT plate, ts FROM detections", [])
        }
        for d in dets:
            if not isinstance(d, dict) or not d.get("plate") or not d.get("ts"):
                result["skipped"] += 1
                continue
            key = (d.get("plate"), d.get("ts"))
            if mode == "merge" and key in have:
                result["skipped"] += 1
                continue
            row = {k: d.get(k) for k in DETECTION_FIELDS}
            row["plate_display"] = row.get("plate_display") or row["plate"]
            db.add_detection(row)
            have.add(key)
            result["detections"] += 1

    return result


def to_json(payload: Dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, indent=1).encode("utf-8")
