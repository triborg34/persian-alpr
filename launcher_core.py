"""Helpers behind the Persian ALPR graphical launcher (no Tk in here).

Kept in its own module so ``launcher.py`` only holds the window: the same
functions are used from the source folder and from the packaged
``PersianALPRLauncher.exe``.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))

DEFAULTS = {
    "port": 8088,
    "host": "127.0.0.1",
    "provider": "auto",
    "torch_device": "auto",
    "open_browser": True,
    "auto_start": False,
}

# onnxruntime execution provider (ONNX models) and the device for the .pt models
PROVIDERS = ("auto", "cpu", "cuda", "openvino")
TORCH_DEVICES = ("auto", "cuda", "cpu")

# What the launcher can pick: a runtime (= model family + provider) and the models.
RUNTIMES = [
    ("auto", "auto (dashboard)"),
    ("onnx_cpu", "onnx - cpu"),
    ("onnx_cuda", "onnx - cuda"),
    ("openvino", "openvino - IR"),
    ("torch", "torch - .pt"),
]
MODEL_DEFAULTS = {
    "onnx": ("platrix_yolo8", "platrix"),
    "openvino": ("yolo11_plate_ov", "chars_v26_ov"),
    "torch": ("yolo11_plate_pt", "chars_v26_pt"),
}
DET_MODELS = [
    ("", "auto (runtime default)"),
    ("platrix_yolo8", "platrix_yolo8 - Platrix YOLOv8 ONNX"),
    ("yolo11_plate", "yolo11_plate - YOLO11n ONNX"),
    ("yolo11_plate_pt", "yolo11_plate_pt - YOLO11n .pt (torch)"),
    ("yolo11_plate_ov", "yolo11_plate_ov - YOLO11n OpenVINO IR"),
]
OCR_MODELS = [
    ("", "auto (runtime default)"),
    ("platrix", "platrix - Platrix CRNN ONNX"),
    ("chars_v26", "chars_v26 - CharsV26 ONNX"),
    ("chars_v26_pt", "chars_v26_pt - CharsV26 .pt (torch)"),
    ("chars_v26_ov", "chars_v26_ov - CharsV26 OpenVINO IR"),
    ("hezar_plate", "hezar_plate - Hezar CRNN (torch)"),
    ("hezar_base", "hezar_base - Hezar base (torch)"),
]


def launcher_runtime_settings(runtime: str, det_model: str = "", ocr_model: str = "",
                              torch_device: str = "auto") -> dict:
    """Server settings (ort_provider, torch_device, det_model, ocr_model) for a runtime choice."""
    settings: dict = {"torch_device": torch_device if torch_device in TORCH_DEVICES else "auto"}
    det_default = ocr_default = ""
    if runtime == "onnx_cpu":
        settings["ort_provider"] = "cpu"
        det_default, ocr_default = MODEL_DEFAULTS["onnx"]
    elif runtime == "onnx_cuda":
        settings["ort_provider"] = "cuda"
        det_default, ocr_default = MODEL_DEFAULTS["onnx"]
    elif runtime == "openvino":
        settings["ort_provider"] = "openvino"
        det_default, ocr_default = MODEL_DEFAULTS["openvino"]
    elif runtime == "torch":
        settings["ort_provider"] = "auto"
        det_default, ocr_default = MODEL_DEFAULTS["torch"]
    else:
        settings["ort_provider"] = "auto"
    det = det_model or det_default
    ocr = ocr_model or ocr_default
    if det:
        settings["det_model"] = det
    if ocr:
        settings["ocr_model"] = ocr
    return settings


def derive_runtime(settings: dict) -> str:
    """The launcher's runtime id matching a settings dict (models + provider)."""
    det = str(settings.get("det_model") or "")
    ocr = str(settings.get("ocr_model") or "")
    provider = str(settings.get("ort_provider") or "auto")
    if det.endswith("_pt") or ocr.endswith("_pt"):
        return "torch"
    if det.endswith("_ov") or ocr.endswith("_ov"):
        return "openvino"
    if provider == "cuda":
        return "onnx_cuda"
    if provider == "cpu":
        return "onnx_cpu"
    if provider == "openvino":
        return "openvino"
    return "auto"


def read_db_settings() -> dict:
    """Current dashboard settings from data/alpr.db (read-only, best effort)."""
    path = runtime_root() / "data" / "alpr.db"
    if not path.is_file():
        return {}
    try:
        import sqlite3

        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        try:
            return {str(k): str(v) for k, v in conn.execute("SELECT key, value FROM settings")}
        finally:
            conn.close()
    except Exception:                                   # noqa: BLE001 - best effort
        return {}


# ------------------------------------------------------------------- folders
def runtime_root() -> Path:
    """Folder the program was started from - data\\ lives here, never in _internal."""
    if FROZEN:
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def bundle_root() -> Path:
    """Frozen resources (sys._MEIPASS) or the source project folder."""
    if FROZEN:
        return Path(getattr(sys, "_MEIPASS", runtime_root()))
    return Path(__file__).resolve().parent


def settings_path() -> Path:
    return runtime_root() / "data" / "launcher.json"


def runtime_config_path() -> Path:
    """data/runtime.json - shared with the dashboard so both show the same choice."""
    return runtime_root() / "data" / "runtime.json"


def write_runtime_config(provider: str, torch_device: str, det_model: str | None = None,
                         ocr_model: str | None = None) -> None:
    """Persist the launcher choice where the server reads it (the dashboard adopts it)."""
    data: dict = {}
    try:
        data = json.loads(runtime_config_path().read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        pass
    data["ort_provider"] = provider if provider in PROVIDERS else "auto"
    data["torch_device"] = torch_device if torch_device in TORCH_DEVICES else "auto"
    for key, value in (("det_model", det_model), ("ocr_model", ocr_model)):
        if value:
            data[key] = value
        else:
            data.pop(key, None)
    try:
        path = runtime_config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def load_settings() -> dict:
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(settings_path().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return cfg


def save_settings(settings: dict) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")


# ------------------------------------------------------------------- program
def find_server_exe() -> Path | None:
    """PersianALPR.exe sitting next to the launcher."""
    names = ("PersianALPR.exe", "PersianALPR") if os.name == "nt" else ("PersianALPR", "PersianALPR.exe")
    for folder in (runtime_root(), bundle_root()):
        for name in names:
            candidate = folder / name
            if candidate.is_file():
                return candidate
    return None


def project_python() -> Path:
    """The .venv interpreter when it exists, otherwise the running interpreter."""
    sub = "Scripts" if os.name == "nt" else "bin"
    exe = "python.exe" if os.name == "nt" else "python"
    for base in (runtime_root(), bundle_root()):
        candidate = base / ".venv" / sub / exe
        if candidate.is_file():
            return candidate
    return Path(sys.executable)


def missing_modules(python: Path) -> list[str]:
    """Server packages this interpreter cannot import (empty list = ready)."""
    code = (
        "import importlib.util as u\n"
        "mods = ['fastapi', 'uvicorn', 'onnxruntime', 'cv2', 'numpy', 'PIL', 'psutil']\n"
        "print(' '.join(m for m in mods if u.find_spec(m) is None))\n"
    )
    try:
        done = subprocess.run([str(python), "-c", code], capture_output=True,
                              text=True, timeout=90)
    except (OSError, subprocess.SubprocessError):
        return ["python"]
    if done.returncode != 0:
        return ["python"]
    return [name for name in done.stdout.split() if name]


# --------------------------------------------------------------------- ports
def port_is_free(host: str, port: int) -> bool:
    """True when nothing is already listening on that port."""
    bind_host = "0.0.0.0" if host in ("0.0.0.0", "", None) else host
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((bind_host, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


# ------------------------------------------------------------------- run env
def _base_environment(provider: str, base: dict | None = None) -> dict:
    env = dict(base or os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["ALPR_OFFLINE"] = "1"          # the weights ship with the program
    env["HF_HUB_OFFLINE"] = "1"
    if provider and provider != "auto":
        env["ALPR_PROVIDER"] = provider
    else:
        env.pop("ALPR_PROVIDER", None)
    env.pop("ALPR_TORCH_DEVICE", None)
    return env


def server_environment(provider: str, base: dict | None = None, torch_device: str = "auto") -> dict:
    """Environment for the server: offline, data next to the program, provider set."""
    env = _base_environment(provider, base)
    if torch_device and torch_device != "auto":
        env["ALPR_TORCH_DEVICE"] = torch_device
    return env


def server_command(server_exe: Path | None, python: Path, host: str, port: int,
                   provider: str) -> tuple[list[str], str]:
    """(argv, working folder): the packaged server, or uvicorn from the venv."""
    if server_exe is not None:
        cmd = [str(server_exe), "--host", host, "--port", str(port), "--provider", provider]
        return cmd, str(server_exe.parent)
    cmd = [str(python), "-m", "uvicorn", "backend.main:app",
           "--host", host, "--port", str(port), "--timeout-graceful-shutdown", "3"]
    return cmd, str(runtime_root())


# -------------------------------------------------------------------- health
def wait_for_health(url: str, timeout: float = 180.0, stop_flag=None) -> dict | None:
    """Poll /api/health until the server answers, the timeout passes or stop is set."""
    deadline = time.time() + timeout
    target = url.rstrip("/") + "/api/health"
    while time.time() < deadline:
        if stop_flag is not None and stop_flag():
            return None
        try:
            with urllib.request.urlopen(target, timeout=2) as response:
                if response.status == 200:
                    return json.loads(response.read().decode("utf-8", "replace"))
        except (urllib.error.URLError, OSError, ValueError):
            pass
        time.sleep(0.6)
    return None


class ServerRunner:
    """One running server: the packaged exe, or uvicorn started from python."""

    def __init__(self, cmd: list[str], cwd: str, env: dict, on_line, on_exit) -> None:
        self.cmd = cmd
        self.cwd = cwd
        self.env = env
        self.on_line = on_line
        self.on_exit = on_exit
        self.proc: subprocess.Popen | None = None

    def start(self) -> None:
        kwargs: dict = {}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.proc = subprocess.Popen(
            self.cmd, cwd=self.cwd, env=self.env, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
            bufsize=1, **kwargs,
        )
        threading.Thread(target=self._pump, name="server-log", daemon=True).start()

    def _pump(self) -> None:
        assert self.proc is not None and self.proc.stdout is not None
        for line in self.proc.stdout:
            self.on_line(line.rstrip())
        code = self.proc.wait()
        self.on_exit(code)

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def stop(self, timeout: float = 8.0) -> int:
        if self.proc is None or self.proc.poll() is not None:
            return 0
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)],
                               capture_output=True, timeout=30)
            else:
                self.proc.terminate()
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            return self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            return self.proc.wait()


# ------------------------------------------------------------- offline check
def offline_check(server_exe: Path | None, python: Path, frozen: bool) -> list[str]:
    """Lines describing whether this install is complete (runs a short subprocess)."""
    if server_exe is not None:
        cmd = [str(server_exe), "--check"]
        cwd = str(server_exe.parent)
    elif not frozen:
        script = runtime_root() / "scripts" / "offline_check.py"
        cmd = [str(python), str(script)]
        cwd = str(runtime_root())
    else:
        return ["[FAIL] PersianALPR.exe not found next to the launcher",
                "       build it with build_windows.bat"]
    try:
        done = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=180,
                              encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError) as exc:
        return [f"[FAIL] the check could not run: {exc}"]
    lines = [line.rstrip() for line in (done.stdout or "").splitlines() if line.strip()]
    for line in (done.stderr or "").splitlines():
        if line.strip():
            lines.append(line.rstrip())
    if done.returncode != 0:
        lines.append(f"(exit code {done.returncode})")
    return lines
