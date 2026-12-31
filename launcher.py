#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Persian ALPR - graphical launcher and the entry point of the .exe.

Two ways to use it:

* from the source folder: ``RUN.bat`` (or ``python launcher.py``) starts the
  server as a child process of the project venv,
* as a packaged executable (``pyinstaller launcher_exe.spec``): the window starts
  ``PersianALPR.exe`` (built by ``build_exe.spec``, sitting next to it) as a
  child process.

Pick a port and press Start; everything is served from local files, so no
internet is needed.

The window is intentionally in English: Tk has no right-to-left text support, so
Persian labels would be rendered in reverse. The web UI (opened in the browser)
is the proper Persian/RTL interface.
"""
from __future__ import annotations

import queue
import sys
import threading
import webbrowser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import tkinter as tk  # noqa: E402
from tkinter import messagebox, ttk  # noqa: E402

import launcher_core as core  # noqa: E402

HOSTS = ("127.0.0.1", "0.0.0.0")
PROVIDERS = core.PROVIDERS          # onnxruntime EP: auto / cpu / cuda / openvino
TORCH_DEVICES = core.TORCH_DEVICES  # device for the .pt (PyTorch) models
RUNTIME_LABELS = [label for _id, label in core.RUNTIMES]
DET_LABELS = [label for _id, label in core.DET_MODELS]
OCR_LABELS = [label for _id, label in core.OCR_MODELS]


def _id_of(pairs, label: str) -> str:
    """Model/runtime id for the label shown in a combobox."""
    for item_id, item_label in pairs:
        if item_label == label:
            return item_id
    return ""


def _label_of(pairs, value: str) -> str:
    """Label to show for an id (falls back to the 'auto' entry)."""
    for item_id, item_label in pairs:
        if item_id == value:
            return item_label
    return pairs[0][1] if pairs else ""
COLORS = {
    "idle": "#6b7280",
    "starting": "#d97706",
    "running": "#16a34a",
    "error": "#dc2626",
    "stopping": "#d97706",
}


class LauncherApp:
    """Main window: port / host / provider, live status and the server log."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.settings = core.load_settings()
        self.server: core.ServerRunner | None = None
        self.server_exe: Path | None = core.find_server_exe()
        self.stopping = threading.Event()
        self.health: dict | None = None
        # worker threads never touch Tk directly: they post events here and the
        # main thread drains them (Tk is not thread safe)
        self.events: queue.Queue = queue.Queue()

        root.title("Persian ALPR")
        root.minsize(760, 480)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        # the dashboard settings (SQLite) are the source of truth; the launcher shows
        # them and writes its own choice back (data/runtime.json -> settings on start)
        current = core.read_db_settings()
        runtime_id = core.derive_runtime(current) if current else str(self.settings.get("runtime", "auto"))
        det_id = str(current.get("det_model", "")) if current else str(self.settings.get("det_model", ""))
        ocr_id = str(current.get("ocr_model", "")) if current else str(self.settings.get("ocr_model", ""))
        torch_dev = str(current.get("torch_device", "auto")) if current else str(self.settings.get("torch_device", "auto"))

        self.port_var = tk.StringVar(value=str(self.settings.get("port", 8088)))
        self.host_var = tk.StringVar(value=str(self.settings.get("host", "127.0.0.1")))
        self.runtime_var = tk.StringVar(value=_label_of(core.RUNTIMES, runtime_id))
        self.det_var = tk.StringVar(value=_label_of(core.DET_MODELS, det_id))
        self.ocr_var = tk.StringVar(value=_label_of(core.OCR_MODELS, ocr_id))
        self.torch_device_var = tk.StringVar(value=torch_dev if torch_dev in TORCH_DEVICES else "auto")
        self.browser_var = tk.BooleanVar(value=bool(self.settings.get("open_browser", True)))
        self.auto_start_var = tk.BooleanVar(value=bool(self.settings.get("auto_start", False)))
        self.status_var = tk.StringVar(value="Ready")

        self._build_widgets()
        self._refresh_url()
        self.root.after(100, self._drain_events)
        self._apply_status("idle", "Ready - choose a port and press Start")
        if self.server_exe is not None:
            self.log("launcher: " + str(Path(sys.executable).resolve()))
            self.log("server  : " + str(self.server_exe))
        elif core.FROZEN:
            self.log("mode: launcher only - PersianALPR.exe was not found next to it")
            self.log("note: build it with build_windows.bat (it comes in the same folder)")
        else:
            self.log("mode: source folder")
            self.log("python: " + str(core.project_python()))

    # -- widgets ---------------------------------------------------------
    def _build_widgets(self) -> None:
        outer = ttk.Frame(self.root, padding=12)
        outer.pack(fill="both", expand=True)

        form = ttk.LabelFrame(outer, text="Run settings", padding=10)
        form.pack(fill="x")

        ttk.Label(form, text="Port").grid(row=0, column=0, sticky="w", padx=(0, 6))
        self.port_entry = ttk.Spinbox(form, from_=1, to=65535, width=8, textvariable=self.port_var)
        self.port_entry.grid(row=0, column=1, sticky="w")
        self.port_var.trace_add("write", lambda *_: self._refresh_url())

        ttk.Label(form, text="Host").grid(row=0, column=2, sticky="w", padx=(16, 6))
        self.host_box = ttk.Combobox(form, values=HOSTS, textvariable=self.host_var, width=14)
        self.host_box.grid(row=0, column=3, sticky="w")
        self.host_var.trace_add("write", lambda *_: self._refresh_url())

        ttk.Label(form, text="Torch device").grid(row=0, column=4, sticky="w", padx=(16, 6))
        ttk.Combobox(form, values=TORCH_DEVICES, textvariable=self.torch_device_var, width=8,
                     state="readonly").grid(row=0, column=5, sticky="w")

        ttk.Label(form, text="Runtime").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.runtime_box = ttk.Combobox(form, values=RUNTIME_LABELS, textvariable=self.runtime_var,
                                        width=16, state="readonly")
        self.runtime_box.grid(row=1, column=1, sticky="w", pady=(8, 0))
        self.runtime_var.trace_add("write", lambda *_: self._on_runtime_change())

        ttk.Label(form, text="Detector").grid(row=1, column=2, sticky="w", padx=(12, 6), pady=(8, 0))
        ttk.Combobox(form, values=DET_LABELS, textvariable=self.det_var, width=25,
                     state="readonly").grid(row=1, column=3, columnspan=2, sticky="w", pady=(8, 0))

        ttk.Label(form, text="Reader").grid(row=2, column=0, sticky="w", pady=(6, 0))
        ttk.Combobox(form, values=OCR_LABELS, textvariable=self.ocr_var, width=25,
                     state="readonly").grid(row=2, column=1, columnspan=3, sticky="w", pady=(6, 0))

        ttk.Checkbutton(form, text="Open the browser when the server is ready",
                        variable=self.browser_var).grid(
            row=3, column=0, columnspan=6, sticky="w", pady=(8, 0)
        )
        ttk.Checkbutton(form,
                        text="Start the server automatically when this window opens",
                        variable=self.auto_start_var).grid(
            row=4, column=0, columnspan=6, sticky="w", pady=(4, 0)
        )

        ttk.Label(form, text="Server file").grid(row=5, column=0, sticky="w", pady=(10, 0))
        self.server_label = ttk.Label(form, text="-", foreground="#2563eb")
        self.server_label.grid(row=5, column=1, columnspan=5, sticky="w", pady=(10, 0))
        self._refresh_server_label()

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", pady=10)
        self.start_button = ttk.Button(buttons, text="Start  (F5)", command=self.start)
        self.start_button.pack(side="left")
        self.stop_button = ttk.Button(buttons, text="Stop  (Esc)", command=self.stop, state="disabled")
        self.stop_button.pack(side="left", padx=6)
        ttk.Button(buttons, text="Save settings", command=self.save_settings).pack(side="left", padx=6)
        ttk.Button(buttons, text="Offline check", command=self.run_offline_check).pack(side="left", padx=6)
        ttk.Button(buttons, text="Open in browser", command=self.open_browser).pack(side="left")

        status_row = ttk.Frame(outer)
        status_row.pack(fill="x")
        self.dot = tk.Canvas(status_row, width=14, height=14, highlightthickness=0)
        self.dot.pack(side="left")
        self.dot_circle = self.dot.create_oval(2, 2, 12, 12, fill=COLORS["idle"], outline="")
        ttk.Label(status_row, textvariable=self.status_var).pack(side="left", padx=8)
        self.url_label = ttk.Label(status_row, text="", foreground="#2563eb")
        self.url_label.pack(side="right")

        log_frame = ttk.LabelFrame(outer, text="Server log", padding=6)
        log_frame.pack(fill="both", expand=True, pady=(10, 0))
        self.log_text = tk.Text(
            log_frame,
            height=14,
            wrap="none",
            background="#111114",
            foreground="#e5e7eb",
            insertbackground="#e5e7eb",
            relief="flat",
            font=("Consolas", 9),
        )
        scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log_text.pack(side="left", fill="both", expand=True)
        self.log_text.configure(state="disabled")

        self._ready = True                 # runtime trace may reset the model pickers now
        self.port_entry.focus_set()
        if self.auto_start_var.get():
            self.log("- auto start is enabled, starting the server ...")
            self.root.after(600, lambda: self.start(auto=True))
        self.root.bind("<F5>", lambda _event: self.start())  # noqa: E731
        self.root.bind("<Escape>", lambda _event: self.stop())

    # -- helpers ---------------------------------------------------------
    def _apply_status(self, state: str, text: str) -> None:
        self.status_var.set(text)
        self.dot.itemconfigure(self.dot_circle, fill=COLORS.get(state, COLORS["idle"]))

    def set_status(self, state: str, text: str) -> None:
        """Safe to call from any thread."""
        if threading.current_thread() is threading.main_thread():
            self._apply_status(state, text)
        else:
            self.events.put(("status", state, text))

    def _drain_events(self) -> None:
        """Apply everything the worker threads posted, in the main thread."""
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]
                if kind == "log":
                    self._append(event[1])
                elif kind == "status":
                    self._apply_status(event[1], event[2])
                elif kind == "health":
                    self._on_health(event[1])
                elif kind == "exit":
                    self._after_exit(event[1])
        except queue.Empty:
            pass
        if self.root.winfo_exists():
            self.root.after(100, self._drain_events)

    def _url(self) -> str:
        host = "127.0.0.1" if self.host_var.get() in ("0.0.0.0", "") else self.host_var.get()
        port = self.port_var.get().strip() or "8088"
        return f"http://{host}:{port}"

    def _refresh_url(self) -> None:
        self.url_label.configure(text=self._url())

    def _on_runtime_change(self) -> None:
        """A new runtime resets the two model pickers to 'auto (runtime default)'."""
        if getattr(self, "_ready", False):
            self.det_var.set(DET_LABELS[0])
            self.ocr_var.set(OCR_LABELS[0])

    def runtime_ids(self) -> tuple[str, str, str]:
        """(runtime, det_model, ocr_model) from the combobox labels ('' = auto)."""
        return (
            _id_of(core.RUNTIMES, self.runtime_var.get()) or "auto",
            _id_of(core.DET_MODELS, self.det_var.get()),
            _id_of(core.OCR_MODELS, self.ocr_var.get()),
        )

    def _refresh_server_label(self) -> None:
        if self.server_exe is not None:
            text = str(self.server_exe)
        elif core.FROZEN:
            text = "not found - put PersianALPR.exe next to this launcher"
        else:
            text = "source mode - starts uvicorn from the project python"
        self.server_label.configure(text=text)

    def log(self, line: str) -> None:
        """Safe to call from any thread."""
        if threading.current_thread() is threading.main_thread():
            self._append(line)
        else:
            self.events.put(("log", line))

    def _append(self, line: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", line + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _port(self) -> int | None:
        try:
            port = int(self.port_var.get().strip())
        except ValueError:
            messagebox.showerror("Invalid port", "The port must be a number between 1 and 65535.")
            return None
        if not 1 <= port <= 65535:
            messagebox.showerror("Invalid port", "The port must be between 1 and 65535.")
            return None
        return port

    def collect_settings(self) -> dict:
        """Current values of every field in the window."""
        settings = dict(self.settings)
        try:
            settings["port"] = int(self.port_var.get().strip())
        except ValueError:
            settings["port"] = self.settings.get("port", 8088)
        runtime, det_model, ocr_model = self.runtime_ids()
        settings.update(
            host=self.host_var.get() or "127.0.0.1",
            runtime=runtime,
            det_model=det_model,
            ocr_model=ocr_model,
            torch_device=self.torch_device_var.get() or "auto",
            open_browser=bool(self.browser_var.get()),
            auto_start=bool(self.auto_start_var.get()),
        )
        return settings

    def save_settings(self) -> None:
        """Save the window state so the next start uses it."""
        self.settings = self.collect_settings()
        core.save_settings(self.settings)
        self.log(f"- settings saved to {core.settings_path()}")
        parts = [
            f"port {self.settings['port']}",
            f"host {self.settings['host']}",
            f"runtime {self.settings.get('runtime', 'auto')}",
            f"torch {self.settings.get('torch_device', 'auto')}",
            "auto start on" if self.settings["auto_start"] else "auto start off",
            "browser on open" if self.settings["open_browser"] else "browser manual",
        ]
        self._apply_status("idle", "Settings saved - " + ", ".join(parts))

    # -- run -------------------------------------------------------------
    def _warn(self, auto: bool, title: str, message: str) -> None:
        """A dialog for a click, a log line for the automatic start."""
        if auto:
            self.log("! " + message.replace("\n", " "))
        else:
            messagebox.showerror(title, message)

    def start(self, auto: bool = False) -> None:
        if self.server is not None and self.server.running:
            return
        port = self._port()
        if port is None:
            return
        host = self.host_var.get() or "127.0.0.1"
        runtime, det_model, ocr_model = self.runtime_ids()
        torch_device = self.torch_device_var.get() or "auto"
        # runtime + models -> the server settings the dashboard will show
        chosen = core.launcher_runtime_settings(runtime, det_model, ocr_model, torch_device)
        provider = chosen.get("ort_provider", "auto")

        if not core.port_is_free(host, port):
            self.set_status("error", f"Port {port} is already used")
            self._warn(auto, "Port in use", f"Port {port} is already used. Pick another one.")
            return

        if core.FROZEN and self.server_exe is None:
            self.set_status("error", "PersianALPR.exe was not found")
            self._warn(
                auto,
                "PersianALPR.exe not found",
                "Put PersianALPR.exe (and its _internal folder) next to this launcher,\n"
                "or build both with build_windows.bat on a machine with internet.",
            )
            return

        python = core.project_python()
        if self.server_exe is None:
            self.set_status("starting", "Checking the Python packages ...")
            self.root.update_idletasks()
            missing = core.missing_modules(python)
            if missing:
                self.set_status("error", "Dependencies are missing")
                self.log("missing packages: " + ", ".join(missing))
                self._warn(
                    auto,
                    "Dependencies are missing",
                    "These packages could not be imported:\n\n  " + "\n  ".join(missing)
                    + "\n\nInstall them with:\n  .venv\\Scripts\\pip install -r requirements.txt",
                )
                return

        cmd, cwd = core.server_command(self.server_exe, python, host, port, provider)
        env = core.server_environment(provider, torch_device=torch_device)
        # written to data/runtime.json: the server adopts it into the settings (DB)
        # at startup, so the dashboard shows exactly what was launched
        core.write_runtime_config(provider, torch_device,
                                  chosen.get("det_model"), chosen.get("ocr_model"))
        self.stopping.clear()
        self.server = core.ServerRunner(
            cmd=cmd, cwd=cwd, env=env, on_line=self.log, on_exit=self._on_exit
        )
        try:
            self.server.start()
        except OSError as exc:
            self.set_status("error", "Could not start")
            self.log("start failed: " + str(exc))
            self._warn(auto, "Could not start", str(exc))
            return

        self.settings = self.collect_settings()
        core.save_settings(self.settings)
        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.port_entry.configure(state="disabled")
        self.set_status("starting", "Starting the server ...")
        how = str(self.server_exe) if self.server_exe is not None else "uvicorn (project python)"
        self.log(f"$ {' '.join(cmd)}")
        self.log(f"starting {how} on {self._url()} (runtime: {runtime}, onnx: {provider}, "
                 f"torch: {torch_device}, det: {chosen.get('det_model', '-')}, "
                 f"ocr: {chosen.get('ocr_model', '-')})")
        threading.Thread(
            target=self._await_health, args=(self._url(),), name="health", daemon=True
        ).start()

    def _await_health(self, url: str) -> None:
        # NOTE: no Tk access here - the url was read in the main thread
        health = core.wait_for_health(url, timeout=180.0, stop_flag=self.stopping.is_set)
        if self.stopping.is_set():
            return
        if health is None:
            self.set_status("error", "The server did not answer (see the log)")
            return
        self.events.put(("health", health))

    def _on_health(self, health: dict) -> None:
        """Main thread: report what /api/health says."""
        self.health = health
        engine = "loaded" if health.get("engine") else "not loaded"
        running = health.get("cameras_running", 0)
        self._apply_status("running", f"Running - engine {engine}, cameras running: {running}")
        self._append(f"server ready: {self._url()}  |  engine {engine}")
        compute = health.get("compute") or {}
        sessions = compute.get("sessions") or {}
        for model, providers in sessions.items():
            self._append(f"  {model}: " + ", ".join(providers))
        if not health.get("engine"):
            self._append("warning: the engine did not load - run the Offline check")
        if self.browser_var.get():
            self._apply_browser()

    def _apply_browser(self) -> None:
        webbrowser.open(self._url())

    def _on_exit(self, code: int) -> None:
        self.events.put(("exit", code))

    def _after_exit(self, code: int) -> None:
        self.start_button.configure(state="normal")
        self.stop_button.configure(state="disabled")
        self.port_entry.configure(state="normal")
        if self.stopping.is_set() or code == 0:
            self._apply_status("idle", "Stopped")
        else:
            self._apply_status("error", f"The server exited with code {code}")
        self._append(f"- server stopped (code {code})")

    def stop(self) -> None:
        if self.server is None or not self.server.running:
            return
        self.stopping.set()
        self.set_status("stopping", "Stopping ...")
        self.log("- asking the server to stop ...")
        threading.Thread(target=self._stop_worker, name="stop", daemon=True).start()

    def _stop_worker(self) -> None:
        code = self.server.stop() if self.server else 0
        self.log(f"- clean shutdown finished (code {code})")

    # -- tools -----------------------------------------------------------
    def open_browser(self) -> None:
        self._apply_browser()

    def run_offline_check(self) -> None:
        self.log("- running the offline check ...")
        python = core.project_python()
        threading.Thread(target=self._offline_worker, args=(python,),
                         name="offline", daemon=True).start()

    def _offline_worker(self, python: Path) -> None:
        lines = core.offline_check(self.server_exe, python, core.FROZEN)
        for line in lines:
            self.log("  " + line)
        if not any(line.startswith("[FAIL]") for line in lines):
            self.log("offline check: all good")
        else:
            self.log("offline check: some checks failed (see above)")

    # -- close -----------------------------------------------------------
    def on_close(self) -> None:
        if self.server is not None and self.server.running:
            if not messagebox.askyesno("Close", "The server is running. Stop it and close the window?"):
                return
            self.stopping.set()
            self.server.stop()
        self.root.destroy()


def main() -> int:
    try:
        root = tk.Tk()
    except tk.TclError as exc:  # no display / broken Tk
        print("Tk is not available:", exc, file=sys.stderr)
        print("Run headless instead: python server_main.py --host 127.0.0.1 --port 8088",
              file=sys.stderr)
        return 2
    LauncherApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
