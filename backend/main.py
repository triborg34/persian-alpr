"""Persian ALPR — FastAPI backend."""
from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from typing import List, Optional

import cv2
import numpy as np
from fastapi import (
    FastAPI,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend import auth, db
from backend.cameras import CameraManager, bus
from backend.relay import gate
from backend.settings import store as settings_store
from engine import ALPREngine, imwrite_safe, parse_plate, resolve_snapshot, safe_filename
from engine.plate_format import decode_full

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MODELS = os.environ.get("ALPR_MODELS", os.path.join(ROOT, "models"))
DIST = os.path.join(ROOT, "frontend", "dist")
API_KEY = os.environ.get("ALPR_API_KEY", "").strip()

engine: ALPREngine | None = None
manager: CameraManager | None = None

# Ctrl+C sets this. Every long-lived stream (MJPEG preview, WebSocket) polls it
# and ends, otherwise uvicorn reports "Waiting for connections to close" and the
# operator has to interrupt twice more.
SHUTDOWN = threading.Event()


def _install_signal_hooks() -> None:
    """Set SHUTDOWN on the first Ctrl+C/SIGTERM.

    uvicorn waits for open connections *before* it runs lifespan shutdown, so
    setting the flag only there is too late: the MJPEG preview keeps the request
    alive and the operator sees "Waiting for connections to close". The streams
    poll SHUTDOWN, so the flag has to be set from the signal itself.
    """
    import signal

    def handler(signum, frame):
        SHUTDOWN.set()
        _arm_force_exit()
        # hand back to whatever handled this signal before (uvicorn's own handler)
        previous = _PREVIOUS.get(signum)
        if callable(previous):
            try:
                previous(signum, frame)
            except Exception:
                pass
        elif signum == signal.SIGTERM:
            raise SystemExit(0)

    _PREVIOUS.clear()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            _PREVIOUS[sig] = signal.getsignal(sig)
            signal.signal(sig, handler)
        except (ValueError, OSError):  # not main thread / unsupported
            pass


_PREVIOUS: dict = {}


def _arm_force_exit() -> None:
    """Last resort: if a stream is stuck in a socket write, leave anyway.

    uvicorn only bounds its graceful wait when --timeout-graceful-shutdown is
    passed, and `python -m uvicorn backend.main:app` does not pass it, so a
    connection that cannot be interrupted would hang the console forever. After
    ALPR_SHUTDOWN_GRACE seconds (default 6) we stop waiting and exit.
    """
    import threading as _th

    grace = float(os.environ.get("ALPR_SHUTDOWN_GRACE", "6"))

    def _bail() -> None:
        time.sleep(grace)
        if SHUTDOWN.is_set():
            print(f"[alpr] graceful shutdown exceeded {grace:.0f}s, exiting now", flush=True)
            os._exit(0)

    _th.Thread(target=_bail, daemon=True, name="alpr-force-exit").start()


@asynccontextmanager
async def lifespan(app: FastAPI):
    global engine, manager
    from engine import runtime_config

    # the launcher writes what it was started with (data/runtime.json): adopt it
    runtime_config.apply_launcher_settings(settings_store)
    current = settings_store.get()
    provider = runtime_config.resolve_provider(current.get("ort_provider"))
    torch_device = runtime_config.resolve_torch_device(current.get("torch_device"))
    det_model = current.get("det_model")
    ocr_model = current.get("ocr_model")
    if provider == "openvino":
        # OpenVINO chosen: run the *_openvino_model exports when they are installed
        from engine import model_registry

        det_model, ocr_model = model_registry.prefer_ov_models(det_model, ocr_model)
        print(f"[alpr] provider=openvino -> models {det_model} / {ocr_model}")
    print(f"[alpr] runtime: ort_provider={provider}, torch_device={torch_device}")
    engine = ALPREngine(
        MODELS,
        det_conf=float(os.environ.get("ALPR_DET_CONF", "0.35")),
        ocr_conf=float(os.environ.get("ALPR_OCR_CONF", "0.45")),
        ocr_model=ocr_model,
        det_model=det_model,
        provider=provider,
        torch_device=torch_device,
    )
    manager = CameraManager(engine)
    manager.start_all_enabled()
    _install_signal_hooks()
    print(f"[alpr] engine ready, models={MODELS}, cameras={len(manager.workers)}")
    try:
        yield
    finally:
        SHUTDOWN.set()
        manager.stop_all()
        try:
            bus.close()
        except Exception:
            pass


app = FastAPI(title="Persian ALPR", version="1.0.0", lifespan=lifespan)

# Developer mode (/dev): its own hard-coded password and its own token, so it is
# deliberately outside the user/session system below.
from backend import devtools  # noqa: E402  (after `app` exists)

app.include_router(devtools.router)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
)


# ---------------------------------------------------------------- authentication
# Open without a token: the login handshake itself, the health probe the load
# balancer uses, and everything that is not the API (the SPA, its assets).
PUBLIC_PATHS = {
    "/api/health",
    "/api/auth/status",
    "/api/auth/login",
    "/api/auth/setup",
}

# An operator is a viewer: داشبورد، پایش زنده، گالری و تاریخچه. Everything that
# changes how the site is configured — users, settings, lists, the image test,
# backups, starting/stopping cameras — belongs to the admin.
ADMIN_ONLY = (
    "/api/users", "/api/settings", "/api/watchlist", "/api/recognize", "/api/backup", "/api/gate",
)
ADMIN_ONLY_WRITES = ("/api/cameras",)


def _needs_admin(request) -> bool:
    path = request.url.path
    if any(path.startswith(p) for p in ADMIN_ONLY):
        return True
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        return any(path.startswith(p) for p in ADMIN_ONLY_WRITES)
    return False


@app.middleware("http")
async def auth_guard(request, call_next):
    """Require a valid token (or the legacy ALPR_API_KEY) on every API call."""
    path = request.url.path
    # /api/dev has its own password and token check (backend/devtools.py); a
    # signed-in operator must not be able to reach it and vice versa.
    if path.startswith("/api/dev"):
        return await call_next(request)
    if request.method == "OPTIONS" or not path.startswith("/api") or path in PUBLIC_PATHS:
        return await call_next(request)

    if API_KEY and request.headers.get("x-api-key") == API_KEY:
        request.state.user = {"username": "api-key", "role": "admin", "display_name": "API key"}
        return await call_next(request)

    user = auth.user_from_request(request)
    if not user:
        return JSONResponse(
            status_code=401,
            content={"detail": "برای دسترسی باید وارد شوید"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    if _needs_admin(request) and user.get("role") != "admin":
        return JSONResponse(
            status_code=403,
            content={"detail": "این بخش فقط برای مدیر سامانه است"},
        )
    request.state.user = user
    return await call_next(request)


# Login throttling: 10 failures per username inside 5 minutes is plenty for the
# typo case and stops a script guessing passwords against the gate network.
_FAILS: dict[str, list[float]] = {}
FAIL_LIMIT, FAIL_WINDOW = 10, 300.0


def _throttle_check(username: str) -> None:
    now = time.time()
    hits = [t for t in _FAILS.get(username, []) if now - t < FAIL_WINDOW]
    _FAILS[username] = hits
    if len(hits) >= FAIL_LIMIT:
        raise HTTPException(429, "تلاش‌های ناموفق زیاد بود؛ چند دقیقه بعد دوباره امتحان کنید")


def _throttle_hit(username: str) -> None:
    _FAILS.setdefault(username, []).append(time.time())


def _session(user: dict, remember: bool = False) -> dict:
    """A signed-in session; «remember me» lengthens the token, nothing else."""
    ttl = auth.REMEMBER_TTL if remember else auth.TOKEN_TTL
    return {
        "token": auth.make_token(user, ttl),
        "expires_in": ttl,
        "remember": bool(remember),
        "user": user,
    }


class LoginIn(BaseModel):
    username: str
    password: str
    remember: bool = False


class SetupIn(BaseModel):
    username: str
    password: str
    display_name: str = ""
    remember: bool = False


class PasswordIn(BaseModel):
    current: str = ""
    password: str


class UserIn(BaseModel):
    username: str = ""
    password: str = ""
    role: str = "operator"
    display_name: str = ""
    active: Optional[bool] = None


# ------------------------------------------------------------------ auth API
@app.get("/api/auth/status")
def auth_status() -> dict:
    """Whether the app has an account yet (first run shows «ساخت مدیر»)."""
    count = auth.user_count()
    return {"setup_required": count == 0, "users": count}


@app.post("/api/auth/setup")
def auth_setup(body: SetupIn) -> dict:
    """Create the first admin — only while there is no account at all."""
    if auth.user_count() > 0:
        raise HTTPException(400, "سامانه قبلاً راه‌اندازی شده است")
    try:
        user = auth.create_user(body.username, body.password, "admin", body.display_name)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return _session(user, body.remember)


@app.post("/api/auth/login")
def auth_login(body: LoginIn) -> dict:
    _throttle_check(body.username)
    user = auth.authenticate(body.username, body.password)
    if not user:
        _throttle_hit(body.username)
        raise HTTPException(401, "نام کاربری یا رمز عبور نادرست است")
    _FAILS.pop(body.username, None)
    return _session(user, body.remember)


@app.get("/api/auth/me")
def auth_me(request: Request) -> dict:
    return {"user": getattr(request.state, "user", None) or auth.user_from_request(request)}


@app.post("/api/auth/password")
def auth_password(body: PasswordIn, request: Request) -> dict:
    """Change your own password; every other session of yours stops working."""
    user = getattr(request.state, "user", None) or {}
    uid = user.get("id")
    if not uid:
        raise HTTPException(401, "برای دسترسی باید وارد شوید")
    if not auth.authenticate(user["username"], body.current):
        raise HTTPException(400, "رمز فعلی درست نیست")
    try:
        auth.set_password(int(uid), body.password)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return _session(auth.get_user(int(uid)))


@app.post("/api/auth/logout")
def auth_logout() -> dict:
    """The token is not stored server-side; the browser drops it."""
    return {"ok": True}


@app.get("/api/users")
def users_list() -> list:
    return [_with_role_label(u) for u in auth.list_users()]


def _with_role_label(user: dict) -> dict:
    return {**user, "role_label": auth.ROLE_LABELS.get(user.get("role", ""), user.get("role", ""))}


@app.post("/api/users")
def users_create(body: UserIn) -> dict:
    try:
        user = auth.create_user(body.username, body.password, body.role or "operator", body.display_name)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return _with_role_label(user)


@app.patch("/api/users/{uid}")
def users_update(uid: int, body: UserIn, request: Request) -> dict:
    fields: dict = {}
    if body.role:
        fields["role"] = body.role
    if body.active is not None:
        fields["active"] = body.active
    if body.display_name:
        fields["display_name"] = body.display_name
    if body.password:
        fields["password"] = body.password
    me = getattr(request.state, "user", None) or {}
    if me.get("id") == uid and fields.get("active") is False:
        raise HTTPException(400, "حساب خودتان را نمی‌توانید غیرفعال کنید")
    if me.get("id") == uid and fields.get("role") not in (None, "admin"):
        raise HTTPException(400, "نقش خودتان را نمی‌توانید تغییر دهید")
    try:
        user = auth.update_user(uid, **fields)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return _with_role_label(user)


@app.delete("/api/users/{uid}")
def users_delete(uid: int, request: Request) -> dict:
    me = getattr(request.state, "user", None) or {}
    if me.get("id") == uid:
        raise HTTPException(400, "حساب خودتان را نمی‌توانید حذف کنید")
    try:
        auth.delete_user(uid)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True}


# --------------------------------------------------------------------- models
class CameraIn(BaseModel):
    name: str
    url: str
    direction: str = "both"
    fps_limit: float = 4.0
    conf: float = 0.35
    enabled: bool = True
    always_on: bool = True
    # normalised polygon [[x,y], ...] in 0..1; null/empty = whole frame
    region: list[list[float]] | None = None


class WatchIn(BaseModel):
    plate: str
    name: str = ""
    first_name: str = ""
    family: str = ""
    vehicle: str = ""
    list_type: str = "whitelist"
    note: str = ""


# --------------------------------------------------------------------- health
@app.get("/api/health")
def health() -> dict:
    return {
        "ok": True,
        "engine": engine is not None,
        "compute": engine.providers() if engine else None,
        "settings": settings_store.get(),
        "cameras_running": len(manager.workers) if manager else 0,
        "auth": bool(API_KEY),
        "models_dir": MODELS,
        "ts": db.now_iso(),
    }


# ------------------------------------------------------------------- recognize
def _det_to_payload(d, ms: float) -> dict:
    return {
        "plate": d.plate,
        "plate_display": d.display,
        "part1": d.parsed.get("part1"),
        "letter": d.parsed.get("letter"),
        "part2": d.parsed.get("part2"),
        "region": d.parsed.get("region"),
        "province": d.parsed.get("province"),
        "area": d.parsed.get("area"),
        "usage": d.parsed.get("usage"),
        "plate_color": d.parsed.get("plate_bg"),
        "track_id": getattr(d, "track_id", 0),
        "votes": getattr(d, "votes", 0),
        "vehicle": getattr(d, "vehicle", ""),
        "refined": getattr(d, "refined", False),
        "plate_type": d.parsed.get("plate_type", "national"),
        "zone_name": d.parsed.get("zone_name"),
        "serial": d.parsed.get("serial"),
        "valid": bool(d.parsed.get("valid")),
        "det_conf": d.det_conf,
        "ocr_conf": d.ocr_conf,
        "bbox": list(d.bbox),
        "latency_ms": ms,
    }


class SettingsPatch(BaseModel):
    service_zone: str | None = None
    ocr_model: str | None = None
    det_model: str | None = None
    ort_provider: str | None = None
    torch_device: str | None = None
    det_conf: float | None = None
    ocr_conf: float | None = None
    min_plate_px: int | None = None
    max_plates: int | None = None
    use_fallback: bool | int | None = None
    vehicle_gate: bool | int | None = None
    veh_conf: float | None = None
    gate_fallback: bool | int | None = None
    refine: bool | int | None = None
    refine_below_px: int | None = None
    use_tracker: bool | int | None = None
    vote_min: int | None = None
    dedupe_s: int | None = None
    save_frames: bool | int | None = None
    frame_width: int | None = None
    # gate (NRC relay) — see backend/relay.py
    gate_enabled: bool | int | None = None
    relay_ip: str | None = None
    relay_port: int | None = None
    relay_user: str | None = None
    relay_pass: str | None = None
    relay_number: int | None = None
    relay_pulse_ms: int | None = None
    gate_cooldown_s: int | None = None
    # white/black list alerts — see backend/notify.py
    notify_whitelist: bool | int | None = None
    notify_blacklist: bool | int | None = None
    alarm_enabled: bool | int | None = None
    alarm_local: bool | int | None = None
    alarm_file: str | None = None


@app.get("/api/models")
def models() -> dict:
    from engine import detector_catalog, ocr_catalog, vehicle_catalog

    return {
        "active": engine.ocr_model if engine else None,
        "active_detector": engine.det_model if engine else None,
        "running": engine.providers() if engine else None,
        "items": ocr_catalog(),
        "detectors": detector_catalog(),
        "vehicles": vehicle_catalog(),
    }


@app.get("/api/settings")
def get_settings() -> dict:
    return settings_store.describe()


@app.put("/api/settings")
def put_settings(patch: SettingsPatch) -> dict:
    data = {k: v for k, v in patch.model_dump().items() if v is not None}
    if not data:
        raise HTTPException(400, "no settings supplied")
    if "det_conf" in data and not (0.05 <= float(data["det_conf"]) <= 0.95):
        raise HTTPException(400, "آستانه تشخیص پلاک باید بین ۰.۰۵ و ۰.۹۵ باشد")
    if "ocr_conf" in data and not (0.05 <= float(data["ocr_conf"]) <= 0.99):
        raise HTTPException(400, "آستانه حروف باید بین ۰.۰۵ و ۰.۹۹ باشد")
    # apply an OCR model change immediately (otherwise it only takes effect when
    # the next frame is processed, and the UI would show the old model)
    model_note = None
    if "ocr_model" in data and engine is not None:
        from engine import model_registry

        ok, why = model_registry.available(data["ocr_model"])
        if not ok:
            raise HTTPException(400, f"این مدل قابل استفاده نیست: {why}")
        if not engine.set_ocr_model(data["ocr_model"]):
            raise HTTPException(500, "بارگذاری مدل جدید ناموفق بود؛ مدل قبلی فعال ماند")
        model_note = f"{data['ocr_model']} → {engine.providers().get('reader')}"
    if "det_model" in data and engine is not None:
        from engine import model_registry

        ok, why = model_registry.detector_available(data["det_model"])
        if not ok:
            raise HTTPException(400, f"این مدل تشخیص قابل استفاده نیست: {why}")
        if not engine.set_det_model(data["det_model"]):
            raise HTTPException(500, "بارگذاری مدل تشخیص جدید ناموفق بود؛ مدل قبلی فعال ماند")
        model_note = f"{data['det_model']} → {engine.providers().get('detector')}"

    # provider / torch device: re-create the sessions live and keep data/runtime.json
    # (the launcher window reads that file, so both windows show the same state)
    if "ort_provider" in data or "torch_device" in data:
        from engine import runtime_config

        merged = {**settings_store.get(), **data}
        provider = runtime_config.resolve_provider(merged.get("ort_provider"))
        torch_device = runtime_config.resolve_torch_device(merged.get("torch_device"))
        if engine is not None and not engine.set_options(provider=provider, torch_device=torch_device):
            raise HTTPException(500, "اجرای مدل روی پردازنده جدید ناموفق بود؛ تنظیم قبلی فعال ماند")
        if engine is not None:
            # OpenVINO -> the *_openvino_model exports; anything else -> the chosen models
            from engine import model_registry

            want_det, want_ocr = merged.get("det_model"), merged.get("ocr_model")
            if provider == "openvino":
                want_det, want_ocr = model_registry.prefer_ov_models(want_det, want_ocr)
            if want_det and want_det != engine.det_model:
                engine.set_det_model(want_det)
            if want_ocr and want_ocr != engine.ocr_model:
                engine.set_ocr_model(want_ocr)
        runtime_config.write_runtime_file(
            provider=merged.get("ort_provider"), torch_device=merged.get("torch_device")
        )
        if engine is not None:
            info = engine.providers()
            model_note = (f"provider={info.get('ort_provider')} | detector {info.get('detector')} "
                          f"| reader {info.get('reader')}")

    updated = settings_store.update(data)
    if any(k in data for k in ("ort_provider", "torch_device", "det_model", "ocr_model")):
        from engine import runtime_config

        runtime_config.write_runtime_file(
            provider=updated.get("ort_provider"),
            torch_device=updated.get("torch_device"),
            det_model=updated.get("det_model"),
            ocr_model=updated.get("ocr_model"),
        )
    bus.publish({"type": "settings", "data": updated})
    return {
        "ok": True,
        "values": updated,
        "defaults": settings_store.defaults(),
        "engine": model_note,
    }


@app.post("/api/settings/reset")
def reset_settings() -> dict:
    updated = settings_store.update(settings_store.defaults())
    bus.publish({"type": "settings", "data": updated})
    return {"ok": True, "values": updated}


@app.post("/api/recognize")
async def recognize(file: UploadFile = File(...), save: bool = Query(default=False)) -> dict:
    if engine is None:
        raise HTTPException(503, "engine not ready")
    raw = await file.read()
    arr = np.frombuffer(raw, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise HTTPException(400, "not a valid image")
    s = settings_store.get()
    dets, ms = engine.process_frame(
        img,
        max_plates=int(s["max_plates"]),
        det_conf=float(s["det_conf"]),
        ocr_conf=float(s["ocr_conf"]),
        min_plate_px=int(s["min_plate_px"]),
        use_fallback=bool(s["use_fallback"]),
        freezone=s.get("service_zone") or "national",
        auto_zone=bool(s.get("zone_auto", 1)),
        ocr_model=s.get("ocr_model"),
        det_model=s.get("det_model"),
        vehicle_gate=bool(s.get("vehicle_gate", 0)),
        veh_conf=float(s.get("veh_conf", 0.35)),
        gate_fallback=bool(s.get("gate_fallback", 1)),
        refine=bool(s.get("refine", 1)),
        refine_below_px=int(s.get("refine_below_px", 260)),
    )
    payload = [_det_to_payload(d, ms) for d in dets]
    if save:
        from engine import annotate

        vis = annotate(img, dets)
        for d in dets:
            if not d.parsed.get("valid"):
                continue
            stamp = db.now_iso().replace(":", "-").replace("T", "_")
            name = safe_filename(stamp, d.plate, "upload", "plate")
            if not imwrite_safe(os.path.join(db.SNAPSHOT_DIR, name), d.crop, quality=90):
                name = None
            frame_name = safe_filename(stamp, d.plate, "upload", "frame")
            if not imwrite_safe(os.path.join(db.SNAPSHOT_DIR, frame_name), vis, quality=85):
                frame_name = None
            # an uploaded image is a detection like any other: the bell, the
            # gate and the alarm must react to it exactly as a camera frame does
            person = db.watch_for(d.plate)
            match = (person or {}).get("list_type")
            row = {
                "ts": db.now_iso(),
                "camera_id": None,
                "camera_name": "بارگذاری تصویر",
                "plate": d.plate,
                "plate_display": d.display,
                "part1": d.parsed.get("part1"),
                "letter": d.parsed.get("letter"),
                "part2": d.parsed.get("part2"),
                "region": d.parsed.get("region"),
                "province": d.parsed.get("province"),
                "usage": d.parsed.get("usage"),
                "det_conf": d.det_conf,
                "ocr_conf": d.ocr_conf,
                "direction": None,
                "snapshot": name,
                "frame_snapshot": frame_name,
                "list_match": match,
                "plate_type": d.parsed.get("plate_type", "national"),
                "latency_ms": ms,
                "bbox": str(list(d.bbox)),
                "person": {
                    "name": (person or {}).get("name") or "",
                    "first_name": (person or {}).get("first_name") or "",
                    "family": (person or {}).get("family") or "",
                    "vehicle": (person or {}).get("vehicle") or "",
                } if person else None,
            }
            try:
                row["id"] = db.add_detection(row)
            except Exception:
                row["id"] = None
            bus.publish({"type": "detection", "data": row})
            if match in ("whitelist", "blacklist"):
                try:
                    from backend import notify

                    notify.on_detection(row)
                except Exception as exc:  # noqa: BLE001 - never lose the detection
                    logging.getLogger("alpr").warning("alert for %s failed: %s", d.plate, exc)
    return {"count": len(payload), "latency_ms": ms, "detections": payload}


@app.post("/api/recognize/annotated")
async def recognize_annotated(file: UploadFile = File(...)) -> Response:
    if engine is None:
        raise HTTPException(503, "engine not ready")
    from engine import annotate

    arr = np.frombuffer(await file.read(), np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise HTTPException(400, "not a valid image")
    s = settings_store.get()
    dets, _ = engine.process_frame(
        img,
        max_plates=int(s["max_plates"]),
        det_conf=float(s["det_conf"]),
        ocr_conf=float(s["ocr_conf"]),
        min_plate_px=int(s["min_plate_px"]),
        use_fallback=bool(s["use_fallback"]),
        freezone=s.get("service_zone") or "national",
        auto_zone=bool(s.get("zone_auto", 1)),
        ocr_model=s.get("ocr_model"),
        det_model=s.get("det_model"),
        vehicle_gate=bool(s.get("vehicle_gate", 0)),
        veh_conf=float(s.get("veh_conf", 0.35)),
        gate_fallback=bool(s.get("gate_fallback", 1)),
        refine=bool(s.get("refine", 1)),
        refine_below_px=int(s.get("refine_below_px", 260)),
    )
    ok, buf = cv2.imencode(".jpg", annotate(img, dets), [int(cv2.IMWRITE_JPEG_QUALITY), 88])
    return Response(buf.tobytes(), media_type="image/jpeg", headers={"X-Plates": str(len(dets))})


# -------------------------------------------------------------------- cameras
@app.get("/api/cameras")
def get_cameras() -> List[dict]:
    from engine import region as region_mod

    out = []
    for c in db.list_cameras():
        c["region"] = region_mod.from_json(c.get("region"))
        st = manager.by_camera(int(c["id"])) if manager else None
        c["state"] = st.snapshot_state() if st else {"status": "stopped", "frames_read": 0, "plates_read": 0}
        out.append(c)
    return out


def _region_json(cam: CameraIn) -> Optional[str]:
    """Validate a camera region; raises 400 with a readable reason."""
    if cam.region is None:
        return None
    from engine import region as region_mod

    pts = region_mod.normalise(cam.region)
    if pts is None:
        raise HTTPException(
            400,
            "ناحیه نامعتبر است: حداقل ۳ نقطه در بازه ۰ تا ۱ لازم است (مثلاً [[0.1,0.2],[0.6,0.2],[0.6,0.9]])",
        )
    return region_mod.to_json(pts)


@app.post("/api/cameras")
def create_camera(cam: CameraIn) -> dict:
    cid = db.add_camera(cam.name, cam.url, cam.direction, cam.fps_limit, cam.conf)
    db.update_camera(cid, enabled=cam.enabled, always_on=cam.always_on, region=_region_json(cam))
    row = db.get_camera(cid)
    if manager and cam.enabled:
        manager.start(row)
    return row or {}


@app.put("/api/cameras/{cid}")
def put_camera(cid: int, cam: CameraIn) -> dict:
    if not db.get_camera(cid):
        raise HTTPException(404, "camera not found")
    db.update_camera(
        cid,
        name=cam.name,
        url=cam.url,
        direction=cam.direction,
        fps_limit=cam.fps_limit,
        conf=cam.conf,
        enabled=cam.enabled,
        always_on=cam.always_on,
        region=_region_json(cam) if cam.region is not None else (db.get_camera(cid) or {}).get("region"),
    )
    row = db.get_camera(cid)
    if manager:
        manager.stop(cid)
        if cam.enabled:
            manager.start(row)
    return row or {}


@app.delete("/api/cameras/{cid}")
def remove_camera(cid: int) -> dict:
    if manager:
        manager.stop(cid)
    db.delete_camera(cid)
    return {"deleted": cid}


@app.post("/api/cameras/{cid}/start")
def start_camera(cid: int) -> dict:
    row = db.get_camera(cid)
    if not row:
        raise HTTPException(404, "camera not found")
    if manager:
        manager.start(row)
    return {"started": cid}


@app.post("/api/cameras/{cid}/stop")
def stop_camera(cid: int) -> dict:
    if manager:
        manager.stop(cid)
    return {"stopped": cid}


def _mjpeg(cid: int):
    boundary = b"--frame\r\n"
    sent_seq = -1
    # Pace the stream. Unpaced it spins as fast as the socket accepts (measured
    # 273 MB in 4 s), and a slow client then blocks the generator inside the
    # write, so the shutdown check is never reached - that is what made Ctrl+C
    # take 30 s with a live camera running.
    interval = 1.0 / max(1.0, float(os.environ.get("ALPR_PREVIEW_FPS", "12")))
    while not SHUTDOWN.is_set():
        t0 = time.perf_counter()
        w = manager.by_camera(cid) if manager else None
        if w is None:
            time.sleep(0.5)
            yield boundary + b"Content-Type: image/jpeg\r\n\r\n" + _placeholder() + b"\r\n"
            continue
        with w.preview_lock:
            buf = w.preview
            seq = w.preview_seq
        if buf is None or seq == sent_seq:
            time.sleep(0.05)
            continue
        sent_seq = seq
        yield boundary + b"Content-Type: image/jpeg\r\nContent-Length: " + str(len(buf)).encode() + b"\r\n\r\n" + buf + b"\r\n"
        spare = interval - (time.perf_counter() - t0)
        if spare > 0:
            time.sleep(spare)
    return


def _placeholder() -> bytes:
    img = np.full((360, 640, 3), 18, np.uint8)
    cv2.putText(img, "no signal", (250, 185), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (90, 90, 90), 2)
    return cv2.imencode(".jpg", img)[1].tobytes()


@app.get("/api/preview/{cid}")
def preview(cid: int) -> StreamingResponse:
    return StreamingResponse(_mjpeg(cid), media_type="multipart/x-mixed-replace; boundary=frame")


@app.delete("/api/cameras/{cid}/region")
def clear_region(cid: int) -> dict:
    if not db.get_camera(cid):
        raise HTTPException(404, "camera not found")
    db.execute("UPDATE cameras SET region=NULL WHERE id=?", (cid,))
    row = db.get_camera(cid)
    if manager:
        manager.stop(cid)
        if row and row.get("enabled"):
            manager.start(row)
    return {"cleared": cid}


@app.get("/api/preview/{cid}/frame")
def preview_frame(cid: int) -> Response:
    w = manager.by_camera(cid) if manager else None
    buf = None
    if w:
        with w.preview_lock:
            buf = w.preview
    return Response(buf or _placeholder(), media_type="image/jpeg")


# ----------------------------------------------------------------- detections
def _person_of(w: dict | None) -> dict | None:
    """Who the plate belongs to, for the UI (only for listed plates)."""
    if not w:
        return None
    return {
        "id": w.get("id"),
        "first_name": w.get("first_name") or "",
        "family": w.get("family") or "",
        "name": w.get("name") or f"{w.get('first_name') or ''} {w.get('family') or ''}".strip(),
        "vehicle": w.get("vehicle") or "",
        "list_type": w.get("list_type"),
        "note": w.get("note") or "",
    }


@app.get("/api/detections")
def detections(
    plate: str | None = None,
    camera_id: int | None = None,
    province: str | None = None,
    area: str | None = None,
    list_match: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict:
    items = db.query_detections(
        plate, camera_id, province, list_match, date_from, date_to, min(limit, 500), offset, area
    )
    people = db.watch_map()
    for it in items:
        it["person"] = _person_of(people.get(it.get("plate", "")))
    return {"count": len(items), "items": items}


@app.get("/api/plate_data")
def plate_data() -> dict:
    """Provinces with their sub-regions and the plate letters, for the UI filters.

    Comes from models/plate_data.json; the letters are the ones legal on Iranian
    plates (used by the plate search selector, so it can never suggest a letter
    that cannot appear on a plate).
    """
    from engine.province_data import data as plate_db
    from engine.reader import PLATE_LETTERS

    d = plate_db()
    provinces = []
    if d.ok:
        for prov in d.provinces:
            areas = sorted({e["area"] for codes in d.by_code.values() for e in codes
                            if e["province"] == prov and e["area"]})
            provinces.append({"name": prov, "areas": areas})
    # «الف» covers the bare «ا»; showing both would put the same plate letter
    # twice in the picker.
    letters = [ch for ch in PLATE_LETTERS if ch and ch != "ا"]
    # letter -> what that letter means on a plate (شخصی، تاکسی، دولتی …), taken
    # from carplate_types so the picker can describe the choice.
    detail = []
    for letter in ["الف"] + letters:
        t = d.type_of(letter) if d.ok else None
        detail.append({"letter": letter, "label": (t or {}).get("label") or "سایر"})
    return {
        "available": d.ok,
        "provinces": provinces,
        "letters": ["الف"] + letters,
        "letters_detail": detail,
        "types": [{"id": t["id"], "label": t["label"]} for t in d.type_list] if d.ok else [],
    }


@app.get("/api/detections/export.csv")
def export_csv(
    plate: str | None = None,
    camera_id: int | None = None,
    list_match: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> Response:
    items = db.query_detections(plate, camera_id, None, list_match, date_from, date_to, 100000, 0)
    buf = io.StringIO()
    cols = [
        "id", "ts", "camera_name", "plate", "plate_display", "province", "usage",
        "direction", "det_conf", "ocr_conf", "list_match",
    ]
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for it in items:
        w.writerow(it)
    return Response(
        "\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=detections.csv"},
    )


@app.get("/api/detections/pdf")
def export_pdf(
    plate: str | None = None,
    camera_id: int | None = None,
    province: str | None = None,
    area: str | None = None,
    list_match: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = 5000,
) -> Response:
    """The history the page is showing, as a printable A4 PDF.

    Declared before /api/detections/{did} so «pdf» is not read as an id.
    """
    from backend import pdf_route_meta

    try:
        items = db.query_detections(
            plate, camera_id, province, list_match, date_from, date_to,
            min(max(limit, 1), 20000), 0, area,
        )
        from engine.pdf_report import build_pdf

        data = build_pdf(items, db.watch_map(), pdf_route_meta.filters_text(
            plate, camera_id, province, area, list_match, date_from, date_to
        ))
    except Exception as exc:  # a broken report must say why, not just 500
        logging.exception("pdf export failed (rows=%s)", locals().get("items", "?"))
        return JSONResponse(
            status_code=500,
            content={"detail": f"ساخت PDF ناموفق بود: {type(exc).__name__}: {exc}"},
            headers={"X-PDF-Error": type(exc).__name__},
        )
    fname = "detections-" + pdf_route_meta.stamp() + ".pdf"
    return Response(
        data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename={fname}",
            "Content-Length": str(len(data)),
        },
    )


@app.get("/api/backup")
def get_backup(with_detections: int = 0) -> Response:
    """Settings, cameras and the white/black list as one JSON file."""
    from backend import backup as backup_mod

    payload = backup_mod.build(bool(with_detections))
    name = "alpr-backup-" + time.strftime("%Y%m%d-%H%M") + ".json"
    return Response(
        backup_mod.to_json(payload),
        media_type="application/json",
        headers={"Content-Disposition": f"attachment; filename={name}"},
    )


@app.post("/api/backup/restore")
async def post_backup_restore(request: Request, mode: str = "merge") -> dict:
    """Put a backup file back. mode=merge keeps what is here, replace clears first."""
    from backend import backup as backup_mod

    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(400, "فایل پشتیبان خوانده نشد: JSON معتبر نیست")
    try:
        result = backup_mod.restore(payload, mode)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:  # noqa: BLE001 - report the reason instead of a 500
        raise HTTPException(400, f"بازگردانی انجام نشد: {exc}")

    # workers for cameras that are now in the database must exist again
    if result.get("cameras") and manager:
        running = set(manager.workers)
        for cam in db.list_cameras():
            if cam.get("enabled") and int(cam["id"]) not in running:
                manager.start(cam)
    return result


@app.get("/api/snapshots/{name}")
def snapshot(name: str) -> FileResponse:
    path = resolve_snapshot(db.SNAPSHOT_DIR, name)
    if not path:
        raise HTTPException(404, "no snapshot")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/detections/{did}")
def detection_detail(did: int) -> dict:
    """Everything about one read: crop, full frame, decoded fields and the
    travel history of that plate."""
    row = db.detection(did) if hasattr(db, "detection") else db.one(
        "SELECT * FROM detections WHERE id=?", (did,)
    )
    if not row:
        raise HTTPException(404, "detection not found")

    parsed = decode_full(
        parse_plate(row.get("plate", ""), d_settings_zone()),
        d_settings_zone(),
    )
    row["parsed"] = parsed
    row["plate_compact"] = parsed.get("compact", row.get("plate"))
    row["crop_url"] = f"/api/snapshots/{row['snapshot']}" if row.get("snapshot") else None
    row["frame_url"] = f"/api/snapshots/{row['frame_snapshot']}" if row.get("frame_snapshot") else None
    row["bbox"] = _parse_bbox(row.get("bbox"))

    row["summary"] = db.plate_summary(row["plate"])
    row["history"] = db.plate_history(row["plate"], limit=40)
    for h in row["history"]:
        h["crop_url"] = f"/api/snapshots/{h['snapshot']}" if h.get("snapshot") else None
        h["frame_url"] = f"/api/snapshots/{h['frame_snapshot']}" if h.get("frame_snapshot") else None
    row["cameras_seen"] = db.cameras_seen(row["plate"])
    row["watch"] = db.watch_for(row["plate"])
    row["person"] = _person_of(row["watch"])
    return row


def d_settings_zone() -> str:
    return settings_store.get().get("service_zone") or "national"


def _parse_bbox(raw) -> list | None:
    if not raw:
        return None
    try:
        return json.loads(str(raw).replace("'", '"'))
    except Exception:
        return None


def _git_commit() -> str:
    """Short hash of the checkout the server runs from ("unknown" in a wheel)."""
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    try:
        head = open(os.path.join(root, ".git", "HEAD"), encoding="ascii").read().strip()
        if head.startswith("ref:"):
            ref = head.split(":", 1)[1].strip()
            path = os.path.join(root, ".git", ref)
            head = open(path, encoding="ascii").read().strip() if os.path.exists(path) else head
        return head[:12] or "unknown"
    except Exception:
        return "unknown"


@app.get("/api/system")
def system() -> dict:
    from backend import sysinfo
    from engine import pdf_report

    payload = sysinfo.snapshot(os.path.dirname(os.path.abspath(db.DB_PATH)))
    # Which code is actually running: an instance started before an update cannot
    # be told apart from a fixed one without this.
    payload["build"] = {
        "commit": _git_commit(),
        "pdf_report": getattr(pdf_report, "FORMAT_VERSION", 0),
        "pdf_shaper": getattr(pdf_report, "SHAPER", "?"),
    }
    payload["cameras"] = [
        w.snapshot_state() for w in (manager.workers.values() if manager else [])
    ]
    # the gate is hardware: its state belongs on the system panel, not the
    # dashboard, and it is never exposed on the unauthenticated /api/health
    from backend import notify as notify_mod

    payload["gate"] = gate.status()
    payload["alerts"] = {
        "unseen": db.unseen_notifications(),
        "alarm_file": notify_mod.alarm_path(),
    }
    return payload


@app.get("/api/frames")
def frames(limit: int = 24, camera_id: int | None = None) -> dict:
    """Recent detections that have a full-frame snapshot, for the gallery grid."""
    sql = (
        "SELECT id, ts, camera_name, camera_id, plate, part1, letter, part2, region,"
        " province, area, usage, direction, det_conf, ocr_conf, list_match, snapshot,"
        " frame_snapshot, plate_type, vehicle"
        " FROM detections WHERE frame_snapshot IS NOT NULL"
    )
    params: list = []
    if camera_id:
        sql += " AND camera_id=?"
        params.append(camera_id)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, min(limit, 120)))
    items = db.rows(sql, params)
    people = db.watch_map()
    for it in items:
        it["person"] = _person_of(people.get(it.get("plate", "")))
        it["frame_url"] = f"/api/snapshots/{it['frame_snapshot']}"
        it["crop_url"] = f"/api/snapshots/{it['snapshot']}" if it.get("snapshot") else None
    return {"count": len(items), "items": items}


@app.get("/api/stats")
def get_stats() -> dict:
    return db.stats()


# ------------------------------------------------------------------ watchlist
@app.get("/api/watchlist")
def get_watchlist() -> List[dict]:
    return db.list_watchlist()


@app.post("/api/watchlist")
def post_watch(w: WatchIn) -> dict:
    parsed = decode_full(parse_plate(w.plate))
    if not w.plate.strip():
        raise HTTPException(400, "plate required")
    from engine.reader import canonical

    if w.list_type not in ("whitelist", "blacklist"):
        raise HTTPException(400, "list_type must be whitelist or blacklist")
    wid = db.add_watch(
        canonical(w.plate) or w.plate.strip(),
        w.name,
        w.list_type,
        w.note,
        first_name=w.first_name.strip(),
        family=w.family.strip(),
        vehicle=w.vehicle.strip(),
    )
    return {"id": wid, "parsed": parsed}


@app.put("/api/watchlist/{wid}")
def put_watch(wid: int, w: WatchIn) -> dict:
    """Edit a person on the list: fix the plate, rename, or move white <-> black."""
    from engine.reader import canonical

    if not w.plate.strip():
        raise HTTPException(400, "plate required")
    if w.list_type not in ("whitelist", "blacklist"):
        raise HTTPException(400, "list_type must be whitelist or blacklist")
    plate = canonical(w.plate) or w.plate.strip()
    if not db.rows("SELECT id FROM watchlist WHERE id=?", (wid,)):
        raise HTTPException(404, "این فرد در لیست نیست")
    clash = db.rows("SELECT id FROM watchlist WHERE plate=? AND id<>?", (plate, wid))
    if clash:
        raise HTTPException(409, f"پلاک {plate} از قبل در لیست است (ردیف {clash[0]['id']})")
    changed = db.update_watch(
        wid,
        plate,
        w.name,
        w.list_type,
        w.note,
        first_name=w.first_name.strip(),
        family=w.family.strip(),
        vehicle=w.vehicle.strip(),
    )
    return {"id": wid, "updated": changed, "parsed": decode_full(parse_plate(plate))}


@app.delete("/api/watchlist/{wid}")
def del_watch(wid: int) -> dict:
    db.delete_watch(wid)
    return {"deleted": wid}


# ------------------------------------------------------------------ gate (NRC)
@app.get("/api/gate/status")
def gate_status() -> dict:
    """Relay configuration as the server sees it, plus what the last pulses did."""
    return gate.status()


@app.post("/api/gate/test")
def gate_test() -> dict:
    """Pulse the relay once, right now, and report whether the controller answered."""
    return gate.test()


@app.post("/api/gate/open")
def gate_open() -> dict:
    """Manual open from the UI (operator at the gate has no plate to read)."""
    queued = gate.open_gate("", "manual", reason="manual")
    if not queued:
        raise HTTPException(400, "گیت غیرفعال است یا آدرس رله تنظیم نشده")
    return {"queued": True}


# ------------------------------------------------------------- notifications
@app.get("/api/notifications")
def get_notifications(limit: int = 50, unseen_only: int = 0) -> dict:
    """The alert feed (white and black list hits) and the unread counter."""
    return {
        "unseen": db.unseen_notifications(),
        "items": db.list_notifications(limit, bool(unseen_only)),
    }


class SeenIn(BaseModel):
    ids: list[int] | None = None


@app.post("/api/notifications/seen")
def post_notifications_seen(body: SeenIn | None = None) -> dict:
    marked = db.mark_notifications_seen((body.ids if body else None) or None)
    return {"marked": marked, "unseen": db.unseen_notifications()}


@app.post("/api/notifications/clear")
def post_notifications_clear() -> dict:
    return {"deleted": db.clear_notifications()}


@app.post("/api/notify/test")
def notify_test(kind: str = "blacklist") -> dict:
    """Fire a fake alert so the operator can hear the alarm and see the toast."""
    from backend import notify as notify_mod

    return notify_mod.test_event(kind)


@app.get("/api/alarm.mp3")
def alarm_mp3() -> Response:
    """The alarm sound, for the browser's <audio> (the session rides in ?auth=)."""
    from backend import notify as notify_mod

    path = notify_mod.alarm_path()
    if not path:
        raise HTTPException(404, "فایل آژیر پیدا نشد")
    return FileResponse(
        path,
        media_type="audio/mpeg",
        headers={"Cache-Control": "public, max-age=3600"},
    )


# ------------------------------------------------------------------ websocket
def async_qp(websocket: WebSocket) -> str:
    """?auth= or ?token= on a WebSocket handshake (API-key clients)."""
    for key in ("auth", "token"):
        value = websocket.query_params.get(key)
        if value:
            return value
    return ""


@app.websocket("/api/ws")
async def ws(websocket: WebSocket):
    # A browser WebSocket cannot send an Authorization header, so the token rides
    # in the query string: ws://host/api/ws?token=...
    if not (auth.user_from_request(websocket) or (API_KEY and async_qp(websocket) == API_KEY)):
        await websocket.close(code=4401)
        return
    await websocket.accept()
    q: asyncio.Queue = asyncio.Queue(maxsize=200)
    loop = asyncio.get_running_loop()
    bus.subscribe(loop, q)
    try:
        while not SHUTDOWN.is_set():
            try:
                item = await asyncio.wait_for(q.get(), timeout=1.0)
            except asyncio.TimeoutError:
                continue
            await websocket.send_json(item)
        await websocket.close()
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        bus.unsubscribe(loop, q)


# --------------------------------------------------------------- static files
if os.path.isdir(DIST):
    assets = os.path.join(DIST, "assets")
    if os.path.isdir(assets):
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str) -> Response:
        """Serve the built SPA; unknown paths fall back to index.html (client routing)."""
        if full_path.startswith("api/"):
            raise HTTPException(404, "not found")
        candidate = os.path.join(DIST, os.path.normpath(full_path))
        if full_path and os.path.isfile(candidate) and candidate.startswith(DIST):
            return FileResponse(candidate)
        return FileResponse(os.path.join(DIST, "index.html"))

else:

    @app.get("/")
    def index() -> JSONResponse:
        return JSONResponse(
            {
                "message": "UI not built. Run: cd frontend && npm install && npm run build",
                "api": "/api/health",
            }
        )
