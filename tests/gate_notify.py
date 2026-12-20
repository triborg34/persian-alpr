"""Whitelist gate + white/black list alerts, end to end, without hardware.

A fake NRC controller listens on a local socket and speaks the same text
protocol as the real one ("Successful Login", "%RCT2:250"), so this exercises
the whole path the camera worker takes:

    on_detection(whitelist) ──▶ relay queue ──▶ real socket ──▶ fake controller

Run it with:  python tests/gate_notify.py
It uses a temporary database, so the development data is untouched.
"""
from __future__ import annotations

import os
import socket
import sys
import tempfile
import threading
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

# Windows consoles default to cp1252, and the labels here are Persian.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

TMP = tempfile.mkdtemp(prefix="alpr-test-")
os.environ["ALPR_DB"] = os.path.join(TMP, "test.db")
os.environ["ALPR_SNAPSHOTS"] = os.path.join(TMP, "snapshots")

from backend import db, notify  # noqa: E402
from backend.relay import gate  # noqa: E402
from backend.settings import store  # noqa: E402


class FakeNrc(threading.Thread):
    """Minimal NRC controller: answers the login and records every command."""

    def __init__(self) -> None:
        super().__init__(daemon=True, name="fake-nrc")
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.commands: list[str] = []
        self.ready = threading.Event()

    def run(self) -> None:
        self.ready.set()
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                while True:
                    data = conn.recv(1024)
                    if not data:
                        break
                    text = data.decode(errors="replace").strip()
                    self.commands.append(text)
                    if ":" in text:
                        conn.sendall(b"Successful Login")
                    elif text.startswith("%RST"):
                        conn.sendall(b"1h")
                    else:
                        conn.sendall(b"OK")

    def wait_for(self, prefix: str, timeout: float = 5.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if any(c.startswith(prefix) for c in self.commands):
                return True
            time.sleep(0.05)
        return False

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


def det(plate: str, match: str, camera: str = "دوربین ورودی") -> dict:
    return {
        "id": None,
        "ts": db.now_iso(),
        "camera_id": 1,
        "camera_name": camera,
        "plate": plate,
        "plate_display": plate,
        "list_match": match,
        "person": {"name": "علی رضایی", "first_name": "علی", "family": "رضایی", "vehicle": "پژو ۲۰۶"},
        "vehicle": "",
        "snapshot": None,
        "frame_snapshot": None,
    }


def check(name: str, ok: bool, detail: str = "") -> bool:
    print(("  OK   " if ok else "  FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))
    return ok


def main() -> int:
    nrc = FakeNrc()
    nrc.start()
    nrc.ready.wait(2)

    store.update({
        "gate_enabled": 0,
        "relay_ip": "127.0.0.1",
        "relay_port": nrc.port,
        "relay_user": "admin",
        "relay_pass": "secret-pass",
        "relay_number": 2,
        "relay_pulse_ms": 250,
        "gate_cooldown_s": 0,
        "notify_whitelist": 0,
        "notify_blacklist": 1,
        "alarm_enabled": 1,
        "alarm_local": 0,
        "alarm_file": "assets/alarm.mp3",
    })

    results: list[bool] = []

    # ---------------------------------------------------------------- 1. gate off
    payload = notify.on_detection(det("11ب11111", "whitelist"))
    results.append(check("toggles off → no pulse, no alert", not nrc.commands and payload is None,
                         f"commands={nrc.commands} payload={payload}"))

    # ------------------------------------------------------- 2. gate on, whitelist
    store.update({"gate_enabled": 1, "notify_whitelist": 1})
    nrc.commands.clear()
    payload = notify.on_detection(det("22ب22222", "whitelist"))
    pulsed = nrc.wait_for("%RCT2")
    results.append(check("whitelist → relay 2 pulsed", pulsed, f"commands={nrc.commands}"))
    results.append(check("whitelist → pulse length 250 ms", "%RCT2:250" in nrc.commands, f"{nrc.commands}"))
    results.append(check("whitelist → login with the configured user",
                         "admin:secret-pass" in nrc.commands, f"{nrc.commands}"))
    results.append(check("whitelist → notification marks the gate", bool(payload and payload.get("gate"))))
    results.append(check("whitelist → no alarm", bool(payload and not payload.get("alarm"))))

    # --------------------------------------------------------- 3. blacklist alarm
    store.update({"gate_enabled": 1})
    nrc.commands.clear()
    payload = notify.on_detection(det("33ج33333", "blacklist"))
    results.append(check("blacklist → never opens the gate", not nrc.commands, f"{nrc.commands}"))
    results.append(check("blacklist → alarm flag set", bool(payload and payload.get("alarm"))))
    results.append(check("blacklist → alarm url points at the sound",
                         bool(payload and payload.get("alarm_url") == "/api/alarm.mp3")))
    results.append(check("blacklist → person name carried to the alert",
                         bool(payload and payload.get("person") == "علی رضایی")))

    # ------------------------------------------------- 4. notification toggles off
    store.update({"notify_whitelist": 0, "notify_blacklist": 0, "alarm_enabled": 0, "gate_enabled": 0})
    before = db.unseen_notifications()
    notify.on_detection(det("44د44444", "blacklist"))
    results.append(check("every toggle off → nothing stored", db.unseen_notifications() == before,
                         f"{before} → {db.unseen_notifications()}"))
    # an alarm with the blacklist bell off still leaves a trace (documented)
    store.update({"alarm_enabled": 1})
    before = db.unseen_notifications()
    notify.on_detection(det("44د44444", "blacklist"))
    results.append(check("alarm alone still records the alert", db.unseen_notifications() == before + 1,
                         f"{before} → {db.unseen_notifications()}"))

    # ------------------------------------------------------- 5. cooldown skips it
    store.update({"notify_whitelist": 1, "gate_enabled": 1, "gate_cooldown_s": 60})
    nrc.commands.clear()
    notify.on_detection(det("55ه55555", "whitelist"))
    first = nrc.wait_for("%RCT", 3)
    notify.on_detection(det("55ه55555", "whitelist"))
    time.sleep(0.6)
    pulses = [c for c in nrc.commands if c.startswith("%RCT")]
    results.append(check("cooldown → same plate pulses once", first and len(pulses) == 1, f"{pulses}"))

    # --------------------------------------------------- 6. controller unreachable
    store.update({"gate_cooldown_s": 0})
    nrc.close()
    ok, err = gate.test()["ok"], gate.last_error
    results.append(check("dead controller → error reported, not a crash", ok is False and bool(err), str(err)))
    results.append(check("dead controller → failure counted", gate.fails >= 1))

    # --------------------------------------------------------- 7. feed bookkeeping
    unseen = db.unseen_notifications()
    results.append(check("alerts stored for the bell", unseen >= 3, f"unseen={unseen}"))
    db.mark_notifications_seen()
    results.append(check("mark all seen", db.unseen_notifications() == 0))
    results.append(check("alarm file is present", bool(notify.alarm_path()), str(notify.alarm_path())))
    test = notify.test_event("blacklist")
    results.append(check("test event builds an alert", test["ok"] and test["sent"]["list_type"] == "blacklist"))

    failed = results.count(False)
    print(f"\n{len(results) - failed}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
