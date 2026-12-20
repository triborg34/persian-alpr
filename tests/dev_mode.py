"""Developer mode (/dev): the console that edits the database directly.

Self-contained: it starts the app in-process on a temporary database and walks
the whole dev surface — password, token, table browse, insert/update/delete, raw
SQL, clear, vacuum and backup — plus the isolation rules that make the mode safe
to leave enabled:

* no dev token → every /api/dev route is 401
* a *user* session token is not a dev token (and vice versa)
* a wrong password is refused, and repeated failures are throttled

Run it with:  python tests/dev_mode.py
(It only needs what requirements.txt already installs: uvicorn + requests.)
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

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

TMP = tempfile.mkdtemp(prefix="alpr-dev-")
os.environ["ALPR_DB"] = os.path.join(TMP, "dev.db")
os.environ["ALPR_SNAPSHOTS"] = os.path.join(TMP, "snapshots")

import requests  # noqa: E402
import uvicorn  # noqa: E402

from backend import auth, db, devtools  # noqa: E402
from backend.main import app  # noqa: E402


def check(name: str, ok: bool, detail: str = "") -> bool:
    print(("  OK   " if ok else "  FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))
    return bool(ok)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server() -> tuple[str, uvicorn.Server]:
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True, name="alpr-test-server").start()
    base = f"http://127.0.0.1:{port}/api"
    deadline = time.time() + 90
    while time.time() < deadline:
        try:
            if requests.get(base + "/health", timeout=1).status_code == 200:
                return base, server
        except requests.RequestException:
            time.sleep(0.3)
    raise RuntimeError("the app did not start")


def main() -> int:
    base, server = start_server()
    try:
        return run(base)
    finally:
        server.should_exit = True


def run(B: str) -> int:
    out: list[bool] = []
    s = requests.Session()

    # -------------------------------------------------------------- no token
    out.append(check("no token → tables refused", s.get(B + "/dev/tables").status_code == 401))
    out.append(check("no token → sql refused",
                     s.post(B + "/dev/sql", json={"sql": "SELECT 1"}).status_code == 401))

    # ---------------------------------------------------------- wrong password
    out.append(check("wrong password refused",
                     s.post(B + "/dev/login", json={"password": "nope"}).status_code == 401))

    # a normal user session must not open /api/dev
    user = auth.create_user("devtest", "OperatorPass1", "operator", "اپراتور")
    session = auth.make_token(user)
    out.append(check("user session is not a dev token",
                     s.get(B + "/dev/tables", headers={"X-Dev-Token": session}).status_code == 401))
    out.append(check("the app itself is up", s.get(B + "/health").status_code == 200))

    # ----------------------------------------------------------------- login
    r = s.post(B + "/dev/login", json={"password": devtools.DEV_PASSWORD})
    out.append(check("hard-coded password logs in", r.status_code == 200, r.text[:120]))
    token = (r.json() or {}).get("token", "")
    H = {"X-Dev-Token": token}
    out.append(check("dev token is not a user session",
                     s.get(B + "/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401))
    out.append(check("session probe says the token is good",
                     s.get(B + "/dev/session", headers=H).json().get("ok") is True))

    # ------------------------------------------------------------------ info
    info = s.get(B + "/dev/info", headers=H).json()
    out.append(check("info lists the tables", "detections" in info.get("tables", []), str(info)[:160]))
    out.append(check("info reports the db file", bool(info.get("db_path"))))

    names = [t["name"] for t in s.get(B + "/dev/tables", headers=H).json().get("tables", [])]
    out.append(check("watchlist is browsable", "watchlist" in names, str(names)))

    # --------------------------------------------------------- add a person
    ins = s.post(B + "/dev/table/watchlist", headers=H,
                 json={"plate": "12ب34567", "name": "تست", "list_type": "whitelist", "note": "dev",
                       "created_at": db.now_iso()})
    out.append(check("insert a row", ins.status_code == 200 and ins.json().get("rowid"), ins.text[:160]))
    rid = ins.json().get("rowid")

    rows = s.get(B + "/dev/table/watchlist", headers=H).json()
    out.append(check("the row is listed", any(r.get("plate") == "12ب34567" for r in rows["rows"])))

    s.patch(B + f"/dev/table/watchlist/{rid}", headers=H, json={"note": "edited"})
    again = s.get(B + "/dev/table/watchlist", headers=H).json()["rows"]
    out.append(check("update a row", any(r.get("note") == "edited" for r in again)))

    missing = s.post(B + "/dev/table/watchlist", headers=H, json={"plate": "99ب99999"})
    out.append(check("missing required column explains itself",
                     missing.status_code == 400 and "created_at" in missing.text, missing.text[:160]))
    out.append(check("unknown columns are refused",
                     s.post(B + "/dev/table/watchlist", headers=H, json={"nope": 1}).status_code == 400))
    out.append(check("unknown table is refused",
                     s.post(B + "/dev/table/nosuchtable", headers=H, json={"plate": "x"}).status_code == 400))

    # ------------------------------------------------------------------- sql
    sel = s.post(B + "/dev/sql", headers=H, json={"sql": "SELECT plate FROM watchlist"}).json()
    out.append(check("select returns rows", sel.get("kind") == "select" and sel["count"] >= 1, str(sel)[:160]))

    upd = s.post(B + "/dev/sql", headers=H, json={"sql": "UPDATE watchlist SET list_type='blacklist'"}).json()
    out.append(check("write returns a row count", upd.get("kind") == "write" and upd["rowcount"] >= 1, str(upd)))

    broken = s.post(B + "/dev/sql", headers=H, json={"sql": "SELECT * FROM ghost"})
    out.append(check("bad sql reports why", broken.status_code == 400 and "SQLite" in broken.text))

    # --------------------------------------------------------- notifications
    db.add_notification({
        "ts": db.now_iso(), "list_type": "blacklist", "plate": "00ب00000", "plate_display": "x",
        "camera_id": None, "camera_name": "cam", "person": "", "vehicle": "", "detection_id": None,
        "snapshot": None, "frame_snapshot": None, "gate": 0, "alarm": 1, "seen": 0,
    })
    cleared = s.post(B + "/dev/clear", headers=H, json={"table": "notifications"}).json()
    out.append(check("clear one table", cleared.get("deleted", 0) >= 1, str(cleared)))
    out.append(check("users table is protected from clear",
                     s.post(B + "/dev/clear", headers=H, json={"table": "users"}).status_code == 400))

    # ------------------------------------------------------------- duplicate
    # a table without a UNIQUE key copies as-is
    cam = s.post(B + "/dev/table/cameras", headers=H,
                 json={"name": "دوربین تکثیر", "url": "rtsp://x/1", "direction": "entry",
                       "enabled": 1, "always_on": 1, "fps_limit": 4, "conf": 0,
                       "created_at": db.now_iso()}).json()
    dup = s.post(B + f"/dev/table/cameras/{cam['rowid']}/duplicate", headers=H)
    out.append(check("duplicate a row", dup.status_code == 200 and dup.json().get("rowid"), dup.text[:160]))
    cams = [r for r in s.get(B + "/dev/table/cameras", headers=H).json()["rows"]
            if r.get("name") == "دوربین تکثیر"]
    out.append(check("the copy sits next to the original", len(cams) == 2, str(len(cams))))
    out.append(check("the copy got its own rowid",
                     len(cams) == 2 and len({r["__rowid__"] for r in cams}) == 2))
    s.delete(B + f"/dev/table/cameras/{dup.json()['rowid']}", headers=H)

    # a UNIQUE column (plate + list_type here) makes the copy impossible: it must
    # come back as a readable 400 so the console can open the editor instead
    blocked = s.post(B + f"/dev/table/watchlist/{rid}/duplicate", headers=H)
    out.append(check("a UNIQUE collision is reported, not raised",
                     blocked.status_code == 400 and "تکثیر انجام نشد" in blocked.text, blocked.text[:160]))
    out.append(check("duplicating a missing row is a 404",
                     s.post(B + "/dev/table/watchlist/999999/duplicate", headers=H).status_code == 404))

    # ------------------------------------------------------- delete + tidy up
    out.append(check("delete a row", s.delete(B + f"/dev/table/watchlist/{rid}", headers=H).status_code == 200))
    left = s.get(B + "/dev/table/watchlist", headers=H).json()["rows"]
    out.append(check("the row is gone", not any(r.get("plate") == "12ب34567" for r in left)))

    vac = s.post(B + "/dev/vacuum", headers=H).json()
    out.append(check("vacuum runs", vac.get("ok") is True and "before" in vac, str(vac)))

    # ---------------------------------------------------------------- backup
    bc = s.get(B + "/dev/backup", headers=H, params={"with_detections": 1})
    out.append(check("backup downloads json",
                     bc.status_code == 200 and bc.headers["content-type"].startswith("application/json")
                     and b"persian-alpr-backup" in bc.content, bc.text[:120]))

    # -------------------------------------------------------------- throttle
    for _ in range(devtools.FAIL_LIMIT):
        s.post(B + "/dev/login", json={"password": "wrong"})
    out.append(check("repeated wrong passwords are throttled",
                     s.post(B + "/dev/login", json={"password": "wrong"}).status_code == 429))

    failed = out.count(False)
    print(f"\n{len(out) - failed}/{len(out)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
