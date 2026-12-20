"""Gate control: open a boom barrier through an NRC network relay.

A whitelisted plate arrives in a camera thread. That thread must not wait on a
TCP connect to a controller that is switched off, and two cars arriving in the
same second must not interleave logins on one socket — the NRC controller only
serves one session. So every pulse is handed to a single worker thread here:

    camera worker ──open_gate()──▶ queue ──▶ worker thread ──▶ NRC device

`open_gate` returns immediately and says whether the pulse was queued. The
outcome of the pulse (opened / failed + why) is published on the event bus as
``{"type": "gate", ...}`` and kept in :meth:`GateController.status` for the UI.

Relay settings live in the settings store, so the gate can be reconfigured from
the settings page without a restart; the worker reads them at pulse time.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Any, Dict, Optional

from backend import nrc_device
from backend.settings import store as settings_store

log = logging.getLogger("alpr.gate")

# How long the worker waits for one pulse job before looking for a new one.
IDLE_POLL_S = 0.5


def _publish(payload: Dict[str, Any]) -> None:
    """Fan out to websocket clients (imported late: cameras imports this module)."""
    try:
        from backend.cameras import bus

        bus.publish(payload)
    except Exception:  # publishing must never break a gate pulse
        pass


class GateController:
    def __init__(self) -> None:
        self._q: "queue.Queue[Dict[str, Any]]" = queue.Queue(maxsize=64)
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._recent: Dict[str, float] = {}
        self.opens = 0
        self.fails = 0
        self.last_open: Optional[float] = None
        self.last_plate: str = ""
        self.last_error: Optional[str] = None
        self.last_result: Optional[str] = None
        self.state: str = "idle"  # idle | opening | ok | error

    # ------------------------------------------------------------------ setup
    def _ensure_thread(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._run, name="alpr-gate", daemon=True)
            self._thread.start()

    def config(self) -> Dict[str, Any]:
        """Relay settings as they are right now (a settings change applies at once)."""
        s = settings_store.get()
        return {
            "ip": str(s.get("relay_ip") or "").strip(),
            "port": int(s.get("relay_port") or 23),
            "username": str(s.get("relay_user") or "").strip(),
            "password": str(s.get("relay_pass") or ""),
            "relay": int(s.get("relay_number") or 1),
            "pulse_ms": int(s.get("relay_pulse_ms") or 300),
        }

    # ------------------------------------------------------------------ public
    def open_gate(self, plate: str = "", camera: str = "", reason: str = "") -> bool:
        """Queue one relay pulse. Returns False when the gate is not asked to open.

        False means: the feature is off in settings, the same plate pulsed inside
        the cooldown window, or a required relay field is empty. Callers use it to
        say «gate: off» in the notification instead of «opening».
        """
        s = settings_store.get()
        if not int(s.get("gate_enabled") or 0):
            return False
        if not self.config()["ip"]:
            log.warning("gate is enabled but relay_ip is empty — nothing to open")
            return False

        cooldown = float(s.get("gate_cooldown_s") or 0)
        now = time.time()
        if plate and cooldown > 0:
            if now - self._recent.get(plate, 0.0) < cooldown:
                log.info("gate: %s already opened %.0fs ago, skipping", plate, now - self._recent[plate])
                return False
        if plate:
            self._recent[plate] = now
            if len(self._recent) > 512:  # keep the dedupe map from growing forever
                for k, t in list(self._recent.items()):
                    if now - t > 3600:
                        self._recent.pop(k, None)

        self._ensure_thread()
        job = {"plate": plate, "camera": camera, "reason": reason or plate, "ts": now}
        try:
            self._q.put_nowait(job)
        except queue.Full:
            log.warning("gate queue is full, dropping pulse for %s", plate)
            return False
        return True

    def test(self) -> Dict[str, Any]:
        """Pulse the relay right now and report the real result (settings page)."""
        cfg = self.config()
        if not cfg["ip"]:
            return {"ok": False, "error": "آدرس IP رله تنظیم نشده است"}
        t0 = time.perf_counter()
        try:
            nrc_device.pulse(
                cfg["ip"], cfg["port"], cfg["username"], cfg["password"],
                relay=cfg["relay"], pulse_ms=cfg["pulse_ms"],
            )
        except Exception as exc:  # noqa: BLE001 - the reason goes to the UI
            self.fails += 1
            self.last_error = f"{type(exc).__name__}: {exc}"
            self.state = "error"
            log.warning("gate test failed for %s:%s — %s", cfg["ip"], cfg["port"], self.last_error)
            return {"ok": False, "error": self.last_error, "ms": round((time.perf_counter() - t0) * 1000)}
        ms = round((time.perf_counter() - t0) * 1000)
        self.opens += 1
        self.last_open = time.time()
        self.last_error = None
        self.last_result = f"relay {cfg['relay']} pulsed {cfg['pulse_ms']}ms in {ms}ms"
        self.state = "ok"
        log.info("gate test ok: %s", self.last_result)
        _publish({"type": "gate", "data": {"plate": "", "action": "test", "ok": True, "ms": ms}})
        return {"ok": True, "relay": cfg["relay"], "pulse_ms": cfg["pulse_ms"], "ms": ms}

    def status(self) -> Dict[str, Any]:
        cfg = self.config()
        s = settings_store.get()
        return {
            "enabled": bool(int(s.get("gate_enabled") or 0)),
            "client": nrc_device.SOURCE,
            "relay": {
                "ip": cfg["ip"],
                "port": cfg["port"],
                "username": cfg["username"],
                "password_set": bool(cfg["password"]),
                "relay_number": cfg["relay"],
                "pulse_ms": cfg["pulse_ms"],
            },
            "cooldown_s": float(s.get("gate_cooldown_s") or 0),
            "opens": self.opens,
            "fails": self.fails,
            "state": self.state,
            "queued": self._q.qsize(),
            "last_open": self.last_open,
            "last_plate": self.last_plate,
            "last_result": self.last_result,
            "last_error": self.last_error,
        }

    # ------------------------------------------------------------------ worker
    def _run(self) -> None:
        log.info("gate worker started (client=%s)", nrc_device.SOURCE)
        while True:
            try:
                job = self._q.get(timeout=IDLE_POLL_S)
            except queue.Empty:
                continue
            try:
                self._pulse(job)
            except Exception as exc:  # noqa: BLE001 - a pulse must never kill the worker
                log.exception("gate worker error: %s", exc)

    def _pulse(self, job: Dict[str, Any]) -> None:
        cfg = self.config()
        self.state = "opening"
        self.last_plate = job.get("plate") or ""
        t0 = time.perf_counter()
        try:
            if not cfg["ip"]:
                raise RuntimeError("relay_ip is empty")
            nrc_device.pulse(
                cfg["ip"], cfg["port"], cfg["username"], cfg["password"],
                relay=cfg["relay"], pulse_ms=cfg["pulse_ms"],
            )
        except Exception as exc:  # noqa: BLE001 - report, do not raise
            self.fails += 1
            self.state = "error"
            self.last_error = f"{type(exc).__name__}: {exc}"
            log.warning(
                "gate did NOT open for %s (%s:%s relay %s) — %s",
                job.get("plate") or "?", cfg["ip"], cfg["port"], cfg["relay"], self.last_error,
            )
            _publish({
                "type": "gate",
                "data": {
                    "plate": job.get("plate") or "",
                    "camera": job.get("camera") or "",
                    "action": "failed",
                    "ok": False,
                    "error": self.last_error,
                },
            })
            return

        ms = round((time.perf_counter() - t0) * 1000)
        self.opens += 1
        self.state = "ok"
        self.last_open = time.time()
        self.last_error = None
        self.last_result = f"relay {cfg['relay']} pulsed {cfg['pulse_ms']}ms in {ms}ms"
        log.info("gate opened for %s in %sms", job.get("plate") or "manual test", ms)
        _publish({
            "type": "gate",
            "data": {
                "plate": job.get("plate") or "",
                "camera": job.get("camera") or "",
                "action": "opened",
                "ok": True,
                "ms": ms,
            },
        })


gate = GateController()
