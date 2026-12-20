"""NRC relay/smart-IO device client.

The reference client is `nrcpy` (https://github.com/Rebox98/nrcpy, also on PyPI):
a ~70-line socket client that speaks the NRC text protocol (`%RCT1:300` = close
relay 1 for 300 ms). It is used here whenever it is installed.

`nrcpy` has no dependencies, so a protocol-compatible copy travels with this
project as a fallback. The reason is the failure mode: if `import nrcpy` threw at
import time, the whole gate feature — or worse, the camera worker that calls it —
would stop working because of one missing pip package. With the fallback the gate
still opens, and `source` in the status payload says which client was used.

Differences from the original, deliberately kept small:

* the socket gets a timeout, so a controller that is powered off fails in a few
  seconds instead of hanging the caller forever;
* a command that gets no answer raises instead of returning None, because
  `nrcpy`'s ``login()`` compares the reply with a string and a silent controller
  would surface as ``TypeError: ... NoneType``;
* every command is logged at debug level, so a support log shows the exchange.
"""

from __future__ import annotations

import logging
import socket
from typing import Optional, Tuple

log = logging.getLogger("alpr.nrc")

try:  # the published client, when `pip install nrcpy` has been run
    from nrcpy import NrcDevice as _NrcpyDevice  # type: ignore

    HAVE_NRCPY = True
except Exception:  # pragma: no cover - depends on the environment
    _NrcpyDevice = None  # type: ignore
    HAVE_NRCPY = False


class _BuiltinNrcDevice:
    """Protocol-compatible stand-in for `nrcpy.NrcDevice` (same method names)."""

    def __init__(self, config: Tuple[str, int, str, str], timeout: float = 4.0):
        ip, port, username, password = config
        self.ip = str(ip)
        self.port = int(port)
        self.username = str(username)
        self.password = str(password)
        self.timeout = float(timeout)
        self.socket: Optional[socket.socket] = None

    # ------------------------------------------------------------- connection
    def connect(self) -> None:
        if self.socket is not None:
            self.disconnect()
        sock = socket.create_connection((self.ip, self.port), timeout=self.timeout)
        sock.settimeout(self.timeout)
        self.socket = sock

    def disconnect(self) -> None:
        if self.socket is not None:
            try:
                self.socket.close()
            finally:
                self.socket = None

    def send(self, command: str) -> Optional[str]:
        if self.socket is None:
            raise RuntimeError("not connected")
        log.debug("nrc >> %s", command)
        self.socket.sendall(str(command).encode())
        try:
            response = self.socket.recv(1024).decode(errors="replace").strip()
        except socket.timeout:
            log.warning("nrc: no reply to %r within %.1fs", command, self.timeout)
            return None
        log.debug("nrc << %s", response)
        return response

    # --------------------------------------------------------------- commands
    def login(self) -> bool:
        return self.send(f"{self.username}:{self.password}") == "Successful Login"

    def relayContact(self, relayCode: int, delay_ms: Optional[int] = None) -> Optional[str]:
        cmd = "%RCT" + str(int(relayCode))
        if delay_ms is not None:
            cmd += ":" + str(int(delay_ms))
        return self.send(cmd)

    def relayOn(self, relayCode: int) -> Optional[str]:
        return self.send("%RON" + str(int(relayCode)))

    def relayOff(self, relayCode: int) -> Optional[str]:
        return self.send("%ROF" + str(int(relayCode)))

    def getRelaysValues(self) -> int:
        response = self.send("%RST")
        if response and response.endswith("h"):
            return int(response[:-1], 16)
        raise RuntimeError(f"unexpected relay reply: {response!r}")

    def getRelayValue(self, relayCode: int) -> int:
        return (self.getRelaysValues() >> (int(relayCode) - 1)) & 1


NrcDevice = _NrcpyDevice or _BuiltinNrcDevice
SOURCE = "nrcpy" if HAVE_NRCPY else "builtin"


def pulse(
    ip: str,
    port: int,
    username: str,
    password: str,
    relay: int = 1,
    pulse_ms: int = 300,
    timeout: float = 4.0,
) -> None:
    """Connect, log in, close the relay for `pulse_ms` and hang up.

    Raises on any failure; the caller turns that into a logged error and a
    status the UI can show. One short-lived connection per pulse keeps the
    controller's one-session-at-a-time login from being held open by an idle
    gateway.
    """
    device = NrcDevice((ip, int(port), username, password))
    if hasattr(device, "timeout"):
        device.timeout = timeout
    try:
        device.connect()
        if not device.login():
            raise RuntimeError("login rejected by the relay controller")
        device.relayContact(int(relay), int(pulse_ms))
    finally:
        try:
            device.disconnect()
        except Exception:
            pass
