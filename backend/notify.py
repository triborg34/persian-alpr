"""White/black list alerts: the gate, the bell and the alarm.

One call — :func:`on_detection` — runs for every stored detection, right after
the row is written. It does three independent things, each behind its own
setting so an operator can turn any of them off:

* **gate**   — a whitelisted plate asks :mod:`backend.relay` to pulse the relay.
* **bell**   — a whitelist or blacklist hit becomes a notification row and a
               ``{"type": "notify"}`` event on the websocket, so every open
               dashboard shows a toast and the header counter goes up.
* **alarm**  — a blacklist hit (when enabled) tells clients to ring
               ``alarm.mp3``, and optionally plays it on the server's own
               speakers when the machine at the gate has no browser open.

The alarm sound is served from ``assets/alarm.mp3`` (or whatever ``alarm_file``
points at) by ``GET /api/alarm.mp3``, so the browser and the server play the
same file.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from typing import Any, Dict, Optional

from backend import db
from backend.relay import gate
from backend.settings import store as settings_store

log = logging.getLogger("alpr.notify")

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BUNDLED_ALARM = os.path.join(ROOT, "assets", "alarm.mp3")

# One alarm at a time: a queue of cars on the blacklist must not stack mp3
# players on top of each other. The value is the moment the last one started.
_local_playing_until = 0.0
_local_lock = threading.Lock()


# --------------------------------------------------------------------- alarm
def alarm_path() -> Optional[str]:
    """The alarm file on disk, or None when it is missing (path is configurable)."""
    raw = str(settings_store.get().get("alarm_file") or "").strip()
    path = raw or BUNDLED_ALARM
    if not os.path.isabs(path):
        path = os.path.join(ROOT, path)
    if os.path.isfile(path):
        return path
    if os.path.isfile(BUNDLED_ALARM):
        return BUNDLED_ALARM  # configured path moved: fall back to the bundled one
    return None


def _player_command(path: str) -> Optional[list]:
    """A command that plays an mp3 without a GUI, if this machine has one."""
    ffplay = shutil.which("ffplay")
    if ffplay:
        return [ffplay, "-nodisp", "-autoexit", "-loglevel", "quiet", path]
    if sys.platform.startswith("win"):
        return None  # handled by _play_local (default media player)
    for name, args in (("mpg123", ["-q"]), ("paplay", []), ("aplay", ["-q"])):
        exe = shutil.which(name)
        if exe:
            return [exe, *args, path]
    return None


def _play_local(path: str) -> Optional[str]:
    """Play the alarm on this machine's speakers; returns an error text or None."""
    global _local_playing_until
    with _local_lock:
        now = time.time()
        if now < _local_playing_until:
            return None  # already ringing
        _local_playing_until = now + 5.0
    try:
        cmd = _player_command(path)
        if cmd:
            kwargs: Dict[str, Any] = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
            if sys.platform.startswith("win"):
                kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
            subprocess.Popen(cmd, **kwargs)
            return None
        if sys.platform.startswith("win"):
            os.startfile(path)  # noqa: S606 - the default media player
            return None
        return "no mp3 player on this machine (install ffplay or mpg123)"
    except Exception as exc:  # noqa: BLE001 - the reason goes to the log only
        log.warning("local alarm could not play %s: %s", path, exc)
        return f"{type(exc).__name__}: {exc}"


def _ring(path: str, why: str) -> None:
    err = _play_local(path)
    if err:
        log.warning("alarm (%s) not played locally: %s", why, err)


# ----------------------------------------------------------------- detection
def _who(person: Dict[str, Any]) -> str:
    if not person:
        return ""
    name = (person.get("name") or "").strip()
    if not name:
        name = f"{person.get('first_name') or ''} {person.get('family') or ''}".strip()
    return name


def _snapshot_url(name: Optional[str]) -> Optional[str]:
    return f"/api/snapshots/{name}" if name else None


def on_detection(det: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Gate on a whitelist hit; notify on a white or black list hit; alarm on black.

    Returns the notification payload that was published (None when nothing was
    worth telling anyone), which also makes this easy to exercise from tests.
    """
    match = det.get("list_match")
    if match not in ("whitelist", "blacklist"):
        return None

    s = settings_store.get()
    person = det.get("person") or {}
    who = _who(person)
    plate = det.get("plate") or ""

    want = bool(int(s.get("notify_whitelist" if match == "whitelist" else "notify_blacklist") or 0))
    alarm = match == "blacklist" and bool(int(s.get("alarm_enabled") or 0))

    # 1. the barrier: whitelisted vehicles are let in (the relay decides if it can)
    opened = False
    if match == "whitelist":
        opened = gate.open_gate(plate, det.get("camera_name") or "", reason="whitelist")

    if not want and not alarm and not opened:
        return None

    note = {
        "ts": db.now_iso(),
        "list_type": match,
        "plate": plate,
        "plate_display": det.get("plate_display") or plate,
        "camera_id": det.get("camera_id"),
        "camera_name": det.get("camera_name") or "",
        "person": who,
        "vehicle": person.get("vehicle") or det.get("vehicle") or "",
        "detection_id": det.get("id"),
        "snapshot": det.get("snapshot"),
        "frame_snapshot": det.get("frame_snapshot"),
        "gate": 1 if opened else 0,
        "alarm": 1 if alarm else 0,
        "seen": 0,
    }
    try:
        note["id"] = db.add_notification(note)
    except Exception as exc:  # noqa: BLE001 - an alert that cannot be stored still gets shown
        log.warning("notification could not be stored: %s", exc)
        note["id"] = None

    path = alarm_path() if alarm else None
    if alarm and int(s.get("alarm_local") or 0):
        if path:
            threading.Thread(target=_ring, args=(path, match), daemon=True, name="alpr-alarm").start()
        else:
            log.warning("alarm enabled but no alarm file found (alarm_file=%r)", s.get("alarm_file"))

    payload = {
        **{k: note[k] for k in ("id", "ts", "list_type", "plate", "plate_display", "camera_id",
                                "camera_name", "person", "vehicle", "detection_id", "gate", "alarm")},
        "snapshot_url": _snapshot_url(note.get("snapshot")),
        "frame_url": _snapshot_url(note.get("frame_snapshot")),
        "alarm_url": "/api/alarm.mp3" if alarm and path else None,
    }
    try:
        from backend.cameras import bus

        bus.publish({"type": "notify", "data": payload})
    except Exception:
        pass
    log.info(
        "%s hit: %s (%s) camera=%s gate=%s alarm=%s",
        match, plate, who or "unlisted name", payload["camera_name"] or "?", opened, alarm,
    )
    return payload


def test_event(kind: str = "blacklist", ring: bool = True) -> Dict[str, Any]:
    """A fake alert for the settings page: shows the toast and rings the alarm.

    Nothing is stored — a test must not leave a blacklist hit in the history.
    """
    kind = "whitelist" if kind == "whitelist" else "blacklist"
    s = settings_store.get()
    path = alarm_path()
    if ring and kind == "blacklist" and path and int(s.get("alarm_local") or 0):
        threading.Thread(target=_ring, args=(path, "test"), daemon=True, name="alpr-alarm").start()
    payload = {
        "id": None,
        "ts": db.now_iso(),
        "list_type": kind,
        "plate": "00ب00000",
        "plate_display": "۰۰ ب ۰۰۰ - ایران ۰۰",
        "camera_id": None,
        "camera_name": "پیام آزمایشی",
        "person": "کاربر آزمایشی",
        "vehicle": "",
        "detection_id": None,
        "gate": 0,
        "alarm": 1 if kind == "blacklist" else 0,
        "snapshot_url": None,
        "frame_url": None,
        "alarm_url": "/api/alarm.mp3" if path else None,
        "test": True,
    }
    try:
        from backend.cameras import bus

        bus.publish({"type": "notify", "data": payload})
    except Exception:
        pass
    return {"ok": True, "sent": payload, "alarm_file": path, "alarm_local": bool(int(s.get("alarm_local") or 0))}
