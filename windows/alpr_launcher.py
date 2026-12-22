#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""راه‌انداز گرافیکی سامانه پلاک‌خوان فارسی

پورت (و حالت پردازنده) را انتخاب می‌کنید، «شروع» را می‌زنید و سامانه بالا می‌آید.
هیچ چیزی از اینترنت دانلود نمی‌شود: اگر پکیج یا مدل یا داشبورد نبود، همین‌جا
پیام می‌دهد که چه چیزی کم است.

    Windows :  RUN.bat  را دوبار کلیک کنید (یا: python windows\\alpr_launcher.py)
    Linux   :  python3 windows/alpr_launcher.py

این فایل فقط از کتابخانه استاندارد + tkinter استفاده می‌کند تا حتی وقتی هنوز
پکیج‌ها نصب نشده‌اند هم پنجره باز شود.
"""
from __future__ import annotations

import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser

# Frozen (PyInstaller) the exe sits in the project folder, next to backend/ and
# models/; from source this file lives in windows/, so go one level up.
FROZEN = bool(getattr(sys, "frozen", False))
if FROZEN:
    ROOT = os.path.dirname(os.path.abspath(sys.executable))
else:
    ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
VENV_DIR = os.path.join(ROOT, ".venv")


def _bundled_server() -> bool:
    """A 'fat' build carries uvicorn+backend inside the exe: no venv, no Python."""
    if not FROZEN:
        return False
    try:
        import importlib.util as iu

        return iu.find_spec("uvicorn") is not None and iu.find_spec("backend") is not None
    except Exception:
        return False


INPROC = _bundled_server()


class _StreamToQueue:
    """sys.stdout/stderr replacement that pushes complete lines into the GUI queue."""

    def __init__(self, put):
        self._put = put
        self._buf = ""

    def write(self, text: str) -> int:
        self._buf += text
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if line.strip():
                self._put(line.rstrip())
        return len(text)

    def flush(self) -> None:
        if self._buf.strip():
            self._put(self._buf.rstrip())
        self._buf = ""

    def isatty(self) -> bool:
        return False

    def fileno(self):
        raise OSError("no fileno")
CONFIG = os.path.join(ROOT, "data", "launcher.json")
IS_WIN = os.name == "nt"

PROVIDERS = [
    ("auto", "خودکار — توصیه‌شده"),
    ("cpu", "فقط CPU"),
    ("cuda", "CUDA — کارت گرافیک NVIDIA"),
    ("tensorrt", "TensorRT — سریع‌ترین روی NVIDIA"),
    ("openvino", "OpenVINO — اینتل"),
]

DEFAULTS = {"port": 8088, "lan": False, "provider": "auto", "open_browser": True}


# --------------------------------------------------------------------- helpers
def load_config() -> dict:
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    return cfg


def save_config(cfg: dict) -> None:
    try:
        os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def port_free(port: int, host: str = "0.0.0.0") -> bool:
    """True when nothing is already listening on that port."""
    for fam, addr in ((socket.AF_INET, (host, port)), ):
        s = socket.socket(fam, socket.SOCK_STREAM)
        try:
            if IS_WIN and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(addr)
            return True
        except OSError:
            return False
        finally:
            s.close()


def venv_python(windowed: bool = False) -> str | None:
    """The interpreter inside .venv, if it exists."""
    name = "pythonw.exe" if (IS_WIN and windowed) else ("python.exe" if IS_WIN else "python")
    sub = "Scripts" if IS_WIN else "bin"
    p = os.path.join(VENV_DIR, sub, name)
    return p if os.path.isfile(p) else None


def app_ready(py: str) -> bool:
    """Can this interpreter import everything the backend needs?"""
    code = "import fastapi, uvicorn, onnxruntime, cv2, numpy, PIL, psutil; print('ok')"
    try:
        r = subprocess.run([py, "-c", code], capture_output=True, text=True, timeout=180)
    except Exception:
        return False
    return r.returncode == 0 and "ok" in r.stdout


def find_system_python() -> str | None:
    """A Python 3.10-3.13 to build the venv with, preferring the py launcher."""
    # frozen, sys.executable is this exe — never use it to build the venv
    cands = [] if FROZEN else ([[sys.executable]] if sys.executable else [])
    if IS_WIN:
        cands += [["py", "-3.13"], ["py", "-3.12"], ["py", "-3.11"], ["py", "-3"], ["python"]]
    else:
        cands += [["python3.13"], ["python3.12"], ["python3.11"], ["python3"]]
    for cmd in cands:
        try:
            r = subprocess.run(cmd + ["-c", "import sys;print('%d.%d'%sys.version_info[:2])"],
                               capture_output=True, text=True, timeout=30)
        except Exception:
            continue
        if r.returncode != 0:
            continue
        ver = r.stdout.strip()
        if ver.startswith(("3.11", "3.12", "3.13")):   # what wheels/ was built for
            exe = cmd[0]
            if len(cmd) == 1:
                return exe
            try:
                r2 = subprocess.run(cmd + ["-c", "import sys;print(sys.executable)"],
                                    capture_output=True, text=True, timeout=30)
                if r2.returncode == 0:
                    return r2.stdout.strip()
            except Exception:
                pass
    return None


# ------------------------------------------------------------------ installing
def install_offline(py: str, log) -> bool:
    """pip install the requirements with no index; wheels/ makes that possible."""
    req = os.path.join(ROOT, "requirements.txt")
    wheels = os.path.join(ROOT, "wheels")
    if os.path.isdir(wheels) and any(f.endswith(".whl") for f in os.listdir(wheels)):
        cmd = [py, "-m", "pip", "install", "--no-index", "--find-links", wheels,
               "--disable-pip-version-check", "-r", req]
        log("نصب پکیج‌ها از پوشه wheels (بدون اینترنت)…")
    else:
        cmd = [py, "-m", "pip", "install", "--disable-pip-version-check", "-r", req]
        log("پوشه wheels پیدا نشد — نصب از اینترنت انجام می‌شود (روی سیستم آفلاین کار نمی‌کند).")
    log("$ " + " ".join(cmd))
    try:
        proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", bufsize=1)
    except Exception as exc:
        log(f"اجرای pip ناموفق بود: {exc}")
        return False
    assert proc.stdout is not None
    for line in proc.stdout:
        line = line.rstrip()
        if line and not line.startswith(("Requirement already satisfied", "  ")):
            log(line)
    proc.wait()
    ok = proc.returncode == 0
    if ok:
        # RTL shaping for the GUI itself - optional, the launcher works without it
        extra = os.path.join(ROOT, "requirements-launcher.txt")
        if os.path.isfile(extra):
            subprocess.run([py, "-m", "pip", "install", "--no-index", "--find-links", wheels,
                            "--disable-pip-version-check", "-q", "-r", extra],
                           cwd=ROOT, capture_output=True, text=True, timeout=600)
    log("نصب پکیج‌ها تمام شد." if ok else f"pip با کد {proc.returncode} خطا داد.")
    return ok


def create_venv(log) -> bool:
    """Make .venv with any suitable system Python, then install into it."""
    base = find_system_python()
    if not base:
        log("هیچ Python 3.11 تا 3.13 روی این سیستم پیدا نشد.")
        log("Python 3.12 (64-bit) را از python.org نصب کنید (گزینه Add to PATH) و دوباره RUN.bat را بزنید.")
        return False
    log(f"ساخت محیط مجازی با {base}")
    try:
        r = subprocess.run([base, "-m", "venv", VENV_DIR], cwd=ROOT,
                           capture_output=True, text=True, timeout=600)
    except Exception as exc:
        log(f"ساخت venv ناموفق بود: {exc}")
        return False
    if r.returncode != 0:
        log((r.stderr or r.stdout).strip()[-800:])
        return False
    py = venv_python()
    if not py:
        log("venv ساخته شد ولی python داخل آن پیدا نشد.")
        return False
    return install_offline(py, log)


def kill_tree(proc: subprocess.Popen) -> None:
    """Stop uvicorn and everything it spawned."""
    if proc.poll() is not None:
        return
    try:
        if IS_WIN:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=30)
        else:
            proc.terminate()
    except Exception:
        pass
    try:
        proc.wait(timeout=8)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


# ------------------------------------------------------------------------ GUI
def main() -> int:
    import tkinter as tk
    from tkinter import font as tkfont
    from tkinter import messagebox, ttk

    # from source: reopen inside .venv so the GUI and the venv agree. A frozen
    # exe already carries tkinter + the RTL helpers, so it stays as it is.
    if not FROZEN and not os.environ.get("ALPR_LAUNCHER_IN_VENV"):
        py = venv_python(windowed=True) or venv_python()
        if py and os.path.abspath(py) != os.path.abspath(sys.executable):
            env = dict(os.environ, ALPR_LAUNCHER_IN_VENV="1")
            subprocess.Popen([py, os.path.abspath(__file__)], cwd=ROOT, env=env)
            return 0

    try:                                    # shipped in wheels/, installed with the app
        import arabic_reshaper
        from bidi.algorithm import get_display as _bidi

        def fa(s: str) -> str:
            return _bidi(arabic_reshaper.reshape(s))
    except Exception:                       # still usable, just unjoined letters
        fa = _mini_bidi  # type: ignore[assignment]

    root = tk.Tk()
    root.title(fa("سامانه پلاک‌خوان فارسی — راه‌انداز"))
    root.geometry("760x560")
    root.minsize(660, 480)
    try:
        root.iconname("Persian ALPR")
    except Exception:
        pass

    UI_FONT = "Tahoma" if IS_WIN else "DejaVu Sans"
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            tkfont.nametofont(name).configure(family=fa, size=9)
        except Exception:
            pass

    cfg = load_config()
    q: queue.Queue = queue.Queue()
    state = {"proc": None, "healthy": False, "stopping": False, "server": None, "thread": None}

    bg = "#f4f6f6"
    root.configure(bg=bg)

    # ------------------------------------------------------------- widgets
    head = tk.Frame(root, bg=bg)
    head.pack(fill="x", padx=16, pady=(14, 6))
    tk.Label(head, text=fa("سامانه پلاک‌خوان فارسی"), font=(UI_FONT, 15, "bold"), bg=bg, fg="#0f766e").pack(side="right")
    tk.Label(head, text=fa("آفلاین • بدون ارسال داده به اینترنت"), font=(UI_FONT, 9), bg=bg, fg="#64748b").pack(side="right", padx=(0, 12))

    box = tk.LabelFrame(root, text=fa(" تنظیمات "), font=(UI_FONT, 9), bg=bg, fg="#334155", bd=1, relief="groove")
    box.pack(fill="x", padx=16, pady=6)

    row1 = tk.Frame(box, bg=bg)
    row1.pack(fill="x", padx=10, pady=8)
    tk.Label(row1, text=fa("پورت:"), font=(UI_FONT, 10), bg=bg).pack(side="right")
    port_var = tk.StringVar(value=str(cfg["port"]))
    sp = tk.Spinbox(row1, from_=80, to=65535, textvariable=port_var, width=8, font=(UI_FONT, 10), justify="center")
    sp.pack(side="right", padx=(4, 14))

    lan_var = tk.BooleanVar(value=bool(cfg["lan"]))
    tk.Checkbutton(row1, text=fa("دسترسی از شبکه (0.0.0.0)"), variable=lan_var, bg=bg, font=(UI_FONT, 9)).pack(side="right", padx=(0, 16))

    tk.Label(row1, text=fa("پردازنده:"), font=(UI_FONT, 10), bg=bg).pack(side="right")
    prov_labels = [fa(label) for _, label in PROVIDERS]
    prov_var = tk.StringVar(value=dict(PROVIDERS).get(cfg["provider"], PROVIDERS[0][1]))
    cb = ttk.Combobox(row1, values=prov_labels, textvariable=prov_var, state="readonly", width=26, font=(UI_FONT, 9))
    cb.pack(side="right", padx=(4, 0))

    row2 = tk.Frame(box, bg=bg)
    row2.pack(fill="x", padx=10, pady=(0, 10))
    ob_var = tk.BooleanVar(value=bool(cfg["open_browser"]))
    tk.Checkbutton(row2, text=fa("بازکردن داشبورد در مرورگر بعد از بالا آمدن"), variable=ob_var,
                   bg=bg, font=(UI_FONT, 9)).pack(side="right")

    btns = tk.Frame(root, bg=bg)
    btns.pack(fill="x", padx=16, pady=4)

    def mkbtn(parent, text, cmd, fg="#ffffff", bgc="#0d9488", w=13):
        b = tk.Button(parent, text=text, command=cmd, font=(UI_FONT, 10, "bold"), relief="flat",
                      bg=bgc, fg=fg, activebackground=bgc, activeforeground=fg,
                      padx=10, pady=6, width=w, cursor="hand2")
        b.pack(side="right", padx=4)
        return b

    status_row = tk.Frame(root, bg=bg)
    status_row.pack(fill="x", padx=16, pady=(8, 2))
    dot = tk.Label(status_row, text="●", font=(UI_FONT, 14), bg=bg, fg="#94a3b8")
    dot.pack(side="right")
    status_var = tk.StringVar(value="متوقف")
    tk.Label(status_row, textvariable=status_var, font=(UI_FONT, 10, "bold"), bg=bg, fg="#334155").pack(side="right", padx=6)
    url_var = tk.StringVar(value="")
    tk.Label(status_row, textvariable=url_var, font=(UI_FONT, 8), bg=bg, fg="#0d9488").pack(side="right", padx=10)

    logframe = tk.Frame(root, bg=bg)
    logframe.pack(fill="both", expand=True, padx=16, pady=(6, 14))
    log = tk.Text(logframe, bg="#0f172a", fg="#cbd5e1", insertbackground="#cbd5e1",
                  font=("Consolas" if IS_WIN else "DejaVu Sans Mono", 8), wrap="word",
                  relief="flat", padx=8, pady=6, height=14)
    sb = tk.Scrollbar(logframe, command=log.yview)
    log.configure(yscrollcommand=sb.set)
    sb.pack(side="left", fill="y")
    log.pack(side="right", fill="both", expand=True)
    log.tag_configure("err", foreground="#fca5a5")
    log.tag_configure("ok", foreground="#86efac")

    def logline(msg: str, tag: str | None = None) -> None:
        log.configure(state="normal")
        log.insert("end", fa(msg) + "\n", tag or ())
        log.see("end")
        log.configure(state="disabled")

    # ------------------------------------------------------------- behaviour
    def set_status(text: str, colour: str) -> None:
        status_var.set(fa(text))
        dot.configure(fg=colour)

    def current_provider() -> str:
        for pid, label in PROVIDERS:
            if fa(label) == prov_var.get():
                return pid
        return "auto"

    def read_port() -> int:
        raw = port_var.get().strip()
        if not raw.isdigit():
            raise ValueError("پورت باید عدد باشد.")
        port = int(raw)
        if not (1 <= port <= 65535):
            raise ValueError("پورت باید بین ۱ و ۶۵۵۳۵ باشد.")
        return port

    def server_python() -> str | None:
        return venv_python() or None

    def running() -> bool:
        if INPROC:
            th = state["thread"]
            return th is not None and th.is_alive()
        p = state["proc"]
        return p is not None and p.poll() is None

    # ---- background workers (they only ever talk through the queue) --------
    def work_setup() -> None:
        if INPROC:
            q.put(("log", "این نسخه همه پکیج‌ها را همراه خود دارد — نیازی به آماده‌سازی نیست.", "ok"))
            return
        q.put(("log", "— آماده‌سازی محیط اجرا —", "ok"))
        ok = create_venv(lambda m: q.put(("log", m, None)))
        q.put(("log", "محیط آماده است." if ok else "آماده‌سازی ناقص ماند؛ لاگ بالا را ببینید.",
               "ok" if ok else "err"))
        q.put(("setup_done", ok, None))

    def check_inline() -> None:
        """The fat build has no scripts/ on disk: run the checks in-process."""
        q.put(("log", f"— بررسی نصب کامل — پایتون {sys.version.split()[0]} "
                      f"({'64' if sys.maxsize > 2**32 else '32'}-bit)", "ok"))
        for mod in ("fastapi", "uvicorn", "onnxruntime", "cv2", "numpy", "PIL", "psutil"):
            try:
                __import__(mod)
                q.put(("log", f"[OK  ] {mod}", None))
            except Exception as exc:
                q.put(("log", f"[FAIL] {mod}: {exc}", "err"))
        try:
            import onnxruntime as ort

            q.put(("log", "[OK  ] providers: " + ", ".join(ort.get_available_providers()), None))
        except Exception:
            pass
        models_dir = os.environ.get("ALPR_MODELS") or os.path.join(ROOT, "models")
        bundle = getattr(sys, "_MEIPASS", "")
        for cand in (models_dir, os.path.join(bundle, "models") if bundle else ""):
            if cand and os.path.isdir(cand):
                have = [f for f in os.listdir(cand) if f.endswith((".onnx", ".json"))]
                q.put(("log", f"[OK  ] models: {cand} ({len(have)} files)", None))
                break
        else:
            q.put(("log", "[FAIL] هیچ پوشه مدلی پیدا نشد", "err"))
        dist = os.path.join(bundle, "frontend", "dist") if bundle else os.path.join(ROOT, "frontend", "dist")
        q.put(("log", ("[OK  ] dashboard: " if os.path.isfile(os.path.join(dist, "index.html"))
                       else "[FAIL] dashboard missing: ") + dist,
               None if os.path.isfile(os.path.join(dist, "index.html")) else "err"))
        q.put(("log", "", None))

    def work_check() -> None:
        if INPROC:
            check_inline()
            return
        py = server_python() or sys.executable
        q.put(("log", "— بررسی آفلاین بودن نصب —", "ok"))
        cmd = [py, os.path.join(ROOT, "scripts", "offline_check.py")]
        try:
            proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, encoding="utf-8", errors="replace", bufsize=1)
        except Exception as exc:
            q.put(("log", f"اجرای بررسی ناموفق بود: {exc}", "err"))
            return
        for line in proc.stdout:
            q.put(("log", line.rstrip(), None))
        proc.wait()
        q.put(("log", "", None))

    def work_inprocess(port: int, host: str) -> None:
        """Fat build: uvicorn runs inside this process (the exe *is* the Python)."""
        import uvicorn

        stream = _StreamToQueue(lambda line: q.put(("log", line, None)))
        sys.stdout = stream
        sys.stderr = stream
        try:
            from backend.main import app as fastapi_app

            config = uvicorn.Config(fastapi_app, host=host, port=port, log_level="info",
                                    timeout_graceful_shutdown=3, access_log=True)
            server = uvicorn.Server(config)
            state["server"] = server
            q.put(("log", f"uvicorn in-process on {host}:{port}", "ok"))
            server.run()
        except BaseException as exc:                      # keep the window alive
            import traceback

            q.put(("log", "اجرای سرور ناموفق بود: " + repr(exc), "err"))
            for line in traceback.format_exc().splitlines()[-8:]:
                q.put(("log", line, "err"))
            q.put(("exit", 1, None))
        else:
            q.put(("exit", 0, None))
        finally:
            state["server"] = None
            sys.stdout, sys.stderr = sys.__stdout__, sys.__stderr__

    def work_health(port: int) -> None:
        deadline = time.time() + 180
        url = f"http://127.0.0.1:{port}/api/health"
        while time.time() < deadline:
            if not running():
                break
            try:
                with urllib.request.urlopen(url, timeout=2) as r:
                    if r.status == 200:
                        data = json.loads(r.read().decode("utf-8", "replace"))
                        q.put(("ready", data, None))
                        return
            except (urllib.error.URLError, OSError, ValueError):
                time.sleep(0.6)
        q.put(("log", "سرور بالا نیامد یا پاسخ نداد (پورت اشغال / خطای راه‌اندازی).", "err"))

    def pump(proc: subprocess.Popen) -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            q.put(("log", line.rstrip(), None))
        q.put(("exit", proc.poll(), None))

    # ---- actions ----------------------------------------------------------
    def do_start() -> None:
        if running():
            logline("همین حالا در حال اجراست.", "ok")
            return
        try:
            port = read_port()
        except ValueError as exc:
            messagebox.showerror(fa("پورت نامعتبر"), fa(str(exc)))
            return
        host = "0.0.0.0" if lan_var.get() else "127.0.0.1"

        if INPROC:                                # fat exe: no interpreter to find
            if not port_free(port, host):
                messagebox.showerror(fa("پورت اشغال است"),
                                     fa(f"پورت {port} همین حالا توسط برنامه دیگری استفاده می‌شود.\n"
                                        "یک پورت دیگر (مثلاً 8090) انتخاب کنید."))
                return
            cfg.update({"port": port, "lan": bool(lan_var.get()),
                        "provider": current_provider(), "open_browser": bool(ob_var.get())})
            save_config(cfg)
            os.environ["ALPR_OFFLINE"] = "1"
            os.environ["HF_HUB_OFFLINE"] = "1"
            prov = current_provider()
            if prov != "auto":
                os.environ["ALPR_PROVIDER"] = prov
            else:
                os.environ.pop("ALPR_PROVIDER", None)
            # data must live next to the exe, not inside the frozen bundle
            os.makedirs(os.path.join(ROOT, "data"), exist_ok=True)
            os.environ.setdefault("ALPR_DB", os.path.join(ROOT, "data", "alpr.db"))
            os.environ.setdefault("ALPR_SNAPSHOTS", os.path.join(ROOT, "data", "snapshots"))
            if os.path.isdir(os.path.join(ROOT, "models")):
                os.environ["ALPR_MODELS"] = os.path.join(ROOT, "models")
            logline("")
            logline(f"$ uvicorn backend.main:app --host {host} --port {port}   (in-process)", "ok")
            state["healthy"] = False
            state["stopping"] = False
            set_status("در حال راه‌اندازی…", "#f59e0b")
            url_var.set(f"http://127.0.0.1:{port}/")
            th = threading.Thread(target=work_inprocess, args=(port, host), daemon=True)
            state["thread"] = th
            th.start()
            threading.Thread(target=work_health, args=(port,), daemon=True).start()
            return

        py = server_python()
        if not py:
            logline("محیط اجرا ساخته نشده — ابتدا «آماده‌سازی» را بزنید.", "err")
            do_setup()
            return
        if not app_ready(py):
            logline("پکیج‌های لازم نصب نیستند — «آماده‌سازی» را می‌زنم…", "err")
            do_setup()
            return
        if not port_free(port, host):
            messagebox.showerror(fa("پورت اشغال است"),
                                 fa(f"پورت {port} همین حالا توسط برنامه دیگری استفاده می‌شود.\n"
                                    "یک پورت دیگر (مثلاً 8090) انتخاب کنید."))
            return

        cfg.update({"port": port, "lan": bool(lan_var.get()), "provider": current_provider(),
                    "open_browser": bool(ob_var.get())})
        save_config(cfg)

        env = dict(os.environ)
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["ALPR_OFFLINE"] = "1"          # هیچ دسترسی شبکه‌ای برای مدل‌ها
        env["HF_HUB_OFFLINE"] = "1"
        prov = current_provider()
        if prov != "auto":
            env["ALPR_PROVIDER"] = prov
        else:
            env.pop("ALPR_PROVIDER", None)

        cmd = [py, "-m", "uvicorn", "backend.main:app", "--host", host, "--port", str(port),
               "--timeout-graceful-shutdown", "3"]
        logline("")
        logline("$ " + " ".join(cmd), "ok")
        try:
            kwargs = {}
            if IS_WIN:
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                    errors="replace", bufsize=1, **kwargs)
        except Exception as exc:
            logline(f"اجرای سرور ناموفق بود: {exc}", "err")
            set_status("خطا در اجرا", "#dc2626")
            return
        state["proc"] = proc
        state["healthy"] = False
        state["stopping"] = False
        set_status("در حال راه‌اندازی…", "#f59e0b")
        url_var.set(f"http://127.0.0.1:{port}/")
        threading.Thread(target=pump, args=(proc,), daemon=True).start()
        threading.Thread(target=work_health, args=(port,), daemon=True).start()

    def do_stop() -> None:
        if INPROC:
            server = state["server"]
            if server is None:
                set_status("متوقف", "#94a3b8")
                return
            state["stopping"] = True
            set_status("در حال توقف…", "#f59e0b")
            logline("توقف سرویس…")
            server.should_exit = True
            return
        proc = state["proc"]
        if not proc:
            set_status("متوقف", "#94a3b8")
            return
        state["stopping"] = True
        set_status("در حال توقف…", "#f59e0b")
        logline("توقف سرویس…")
        kill_tree(proc)
        state["proc"] = None
        set_status("متوقف", "#94a3b8")

    def do_setup() -> None:
        if INPROC:
            messagebox.showinfo(fa("نیازی نیست"),
                                fa("این نسخه پایتون و همه پکیج‌ها را همراه خود دارد."))
            return
        if running():
            messagebox.showinfo(fa("در حال اجرا"), fa("اول سرویس را متوقف کنید."))
            return
        threading.Thread(target=work_setup, daemon=True).start()

    def do_check() -> None:
        threading.Thread(target=work_check, daemon=True).start()

    def do_open() -> None:
        try:
            port = read_port()
        except ValueError:
            port = cfg["port"]
        webbrowser.open(f"http://127.0.0.1:{port}/")

    def do_data() -> None:
        path = os.path.join(ROOT, "data")
        os.makedirs(path, exist_ok=True)
        try:
            if IS_WIN:
                os.startfile(path)          # noqa: S606 - opening a folder is the point
            else:
                subprocess.Popen(["xdg-open", path])
        except Exception as exc:
            logline(f"بازکردن پوشه داده ناموفق: {exc}", "err")

    mkbtn(btns, fa("▶  شروع"), do_start, bgc="#0d9488")
    mkbtn(btns, fa("■  توقف"), do_stop, bgc="#b91c1c")
    mkbtn(btns, fa("بررسی آفلاین"), do_check, fg="#0f172a", bgc="#e2e8f0", w=12)
    mkbtn(btns, fa("داشبورد"), do_open, fg="#0f172a", bgc="#e2e8f0", w=9)
    mkbtn(btns, fa("پوشه داده"), do_data, fg="#0f172a", bgc="#e2e8f0", w=10)
    mkbtn(btns, fa("آماده‌سازی"), do_setup, fg="#0f172a", bgc="#e2e8f0", w=10)

    # ---- queue pump -------------------------------------------------------
    def drain() -> None:
        try:
            while True:
                kind, a, b = q.get_nowait()
                if kind == "log":
                    logline(a or "", b)
                elif kind == "ready":
                    state["healthy"] = True
                    compute = (a or {}).get("compute", {}) or {}
                    sessions = compute.get("sessions") or {}
                    prov = next(iter(sessions.values()), [])
                    engines = ", ".join(sessions.keys()) or "—"
                    set_status("در حال اجرا", "#16a34a")
                    logline(f"سرویس آماده است — مدل‌ها: {engines}", "ok")
                    if prov:
                        logline("اجرا روی: " + ", ".join(prov), "ok")
                    if ob_var.get():
                        do_open()
                elif kind == "exit":
                    code = a
                    if INPROC:
                        state["thread"] = None
                        state["server"] = None
                        if not state["stopping"] and code not in (0, None):
                            set_status("متوقف (خطا)", "#dc2626")
                        else:
                            set_status("متوقف", "#94a3b8")
                    elif not state["stopping"] and running():
                        logline(f"سرویس با کد {code} بسته شد.", "err")
                        set_status("متوقف (خطا)", "#dc2626")
                    elif not running():
                        set_status("متوقف", "#94a3b8")
                elif kind == "setup_done":
                    if a and FROZEN:
                        logline("محیط اجرا آماده شد — «شروع» را بزنید.", "ok")
                        threading.Thread(target=work_check, daemon=True).start()
                    elif a:
                        py = venv_python(windowed=True) or venv_python()
                        if py:
                            logline("راه‌اندازی دوباره با محیط جدید…", "ok")
                            env = dict(os.environ, ALPR_LAUNCHER_IN_VENV="1")
                            try:
                                kwargs = {}
                                if IS_WIN:
                                    kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                                subprocess.Popen([py, os.path.abspath(__file__)], cwd=ROOT, env=env, **kwargs)
                                root.destroy()
                            except Exception as exc:
                                logline(f"اجرای دوباره ناموفق: {exc}", "err")
        except queue.Empty:
            pass
        root.after(150, drain)

    def on_close() -> None:
        if running():
            if not messagebox.askokcancel(fa("خروج"), fa("سرویس در حال اجراست. متوقف شود و بسته شود؟")):
                return
            do_stop()
        save_config({"port": cfg.get("port", 8088), "lan": bool(lan_var.get()),
                     "provider": current_provider(), "open_browser": bool(ob_var.get())})
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    sp.bind("<Return>", lambda _e: do_start())

    logline("راه‌انداز آماده است.", "ok")
    if INPROC:
        logline("نسخه کامل: پایتون و همه پکیج‌ها داخل خود برنامه هستند.", "ok")
        logline("پورت را انتخاب کنید و «شروع» را بزنید.")
        threading.Thread(target=work_check, daemon=True).start()
        root.after(150, drain)
        root.mainloop()
        return 0
    py = server_python()
    if not py or not app_ready(py):
        logline("اولین اجرا: محیط اجرا ساخته/کامل می‌شود — کاملاً آفلاین از پوشه wheels.")
        root.after(600, do_setup)
    else:
        logline("محیط اجرا آماده است. پورت را انتخاب کنید و «شروع» را بزنید.")
        threading.Thread(target=work_check, daemon=True).start()
    root.after(150, drain)
    root.mainloop()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException:                   # pythonw has no console: keep the traceback
        import traceback

        tb = traceback.format_exc()
        try:
            os.makedirs(os.path.join(ROOT, "data"), exist_ok=True)
            with open(os.path.join(ROOT, "data", "launcher.log"), "a", encoding="utf-8") as f:
                f.write(time.strftime("=== %Y-%m-%d %H:%M:%S ===\n") + tb + "\n")
        except Exception:
            pass
        try:
            import tkinter.messagebox as mb

            mb.showerror("ALPR launcher error", tb[-1500:] + "\n\n(data/launcher.log)")
        except Exception:
            print(tb, file=sys.stderr)
        raise SystemExit(1)
