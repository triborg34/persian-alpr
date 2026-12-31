# Windows executable — build once, run without Python

This is the two-executable build made by `build_windows.bat` in the project root:

* `PersianALPRLauncher.exe` — the launcher window (double-click this one),
* `PersianALPR.exe` — the server: engine + API + dashboard, started by the launcher.

Everything the program needs (Python, FastAPI/uvicorn, ONNX Runtime, OpenCV, the
built React dashboard and the ONNX weights) is inside the `dist\PersianALPR\`
folder. You can copy that folder to a gate PC that has **no Python, no pip, no
internet, no Node.js** and double-click the launcher.

---

## 1. Build it (once, on a PC with internet)

Requirements on the **build** machine only:

| What | Why |
| --- | --- |
| Windows 10/11 x64 | PyInstaller does not cross-compile |
| Python 3.11–3.13 (64-bit) on `PATH` | `build_windows.bat` creates `.venv` from it |
| internet | to install `pyinstaller` + `requirements.txt` once |
| Node 20+ | optional — builds `frontend\dist`; without it an existing `frontend\dist` is used |
| ~2 GB free disk | build cache + `dist\PersianALPR\` (≈ 330 MB) |

Double-click **`build_windows.bat`** in the project folder. It prints seven steps:

```
[1/7] creating .venv ...
[2/7] installing the build requirements ...
[3/7] checking the ONNX model weights ...      (runs scripts\fetch_models.py if missing)
[4/7] building the web UI ...                  (npm ci && npm run build)
[5/7] building the server executable ...       (build_exe.spec   -> PersianALPR.exe)
[6/7] building the launcher executable ...     (launcher_exe.spec -> PersianALPRLauncher.exe)
[7/7] copying the launcher, the models and the rest of the project ...
```

Afterwards the folder looks like this (Explorer opens it automatically):

```
dist\PersianALPR\
  PersianALPRLauncher.exe   <- double-click this one (~11 MB)
  PersianALPR.exe           <- the server (started by the launcher)
  _internal\                <- python + fastapi/uvicorn + onnxruntime + opencv
                               + the built dashboard + a bundled copy of models\
  models\                   <- the ONNX weights (plate_yolo.onnx, ocr_crnn.onnx, ...)
  frontend\dist\            <- the built dashboard
  fonts\  assets\  samples\
  data\                     <- created on the first start (database, snapshots, launcher.json)
```

Copy the whole `dist\PersianALPR\` folder to the target PC. That folder *is* the
program — no installer, no registry entries, nothing else to install.

> `models\` next to the exe is what the engine reads. To change the weights
> later, replace files there — no rebuild needed. Do not edit `_internal\`.

---

## 2. Run it (target PC)

Double-click **`PersianALPRLauncher.exe`**. The window has:

| Control | Meaning |
| --- | --- |
| **Port** | any port, default `8088` → the dashboard is `http://127.0.0.1:8088/` |
| **Host** | `127.0.0.1` = this PC only; `0.0.0.0` = reachable from the LAN (Windows Firewall asks once — Allow) |
| **Compute** | execution provider: `auto` (try CUDA/TensorRT/OpenVINO then CPU), `cpu`, `cuda`, `tensorrt`, `openvino` |
| **Open the browser when the server is ready** | opens the dashboard after `/api/health` answers |
| **Start the server automatically when this window opens** | for a gate PC that should just start |
| **Start (F5)** | checks the port, starts `PersianALPR.exe`, waits for `/api/health` |
| **Stop (Esc)** | stops the server and its child processes |
| **Save settings** | writes `data\launcher.json` (port, host, compute, checkboxes) |
| **Offline check** | runs `PersianALPR.exe --check` and prints the result in the log |
| **Open in browser** | opens the dashboard URL |

While it runs the status line shows the health of the server, e.g.

```
● Running - engine loaded, cameras running: 0
```

and the log shows what loaded on which provider:

```
plate_yolo.onnx: CPUExecutionProvider
plate_yolo_fallback.onnx: CPUExecutionProvider
ocr_crnn.onnx: CPUExecutionProvider
```

**First time you open the dashboard:** the login page shows *«ساخت مدیر»* —
create the first admin account (username + password, at least 8 characters).
After that the same page is the normal login.

Then add your cameras in the dashboard → **دوربین‌ها**: RTSP URL, the engine reads
frames from there and stores plates in `data\alpr.db` with snapshots in
`data\snapshots\`.

### Without the window (server / service)

`PersianALPR.exe` is a normal console program and can be started directly —
task scheduler, service wrapper, a terminal, whatever you like:

```bat
PersianALPR.exe --host 0.0.0.0 --port 8088 --provider auto
PersianALPR.exe --check
```

`--check` prints the checklist (`[OK  ]` / `[FAIL]` lines: packages, providers,
weights, dashboard) and exits with code 0 only when the install is complete.

Useful environment variables (set them before starting):

| Variable | Effect |
| --- | --- |
| `ALPR_API_KEY` | fixed API key for scripted clients (bypasses the login) |
| `ALPR_PROVIDER` | same as `--provider`: `auto` \| `cpu` \| `cuda` \| `tensorrt` \| `openvino` |
| `ALPR_DB`, `ALPR_SNAPSHOTS` | where the database / snapshots live (default `data\` next to the exe) |
| `ALPR_MODELS` | model folder (default `models\` next to the exe) |
| `ALPR_OV_DEVICE` | `GPU.0` / `NPU` for the OpenVINO EP |
| `ALPR_OFFLINE` | `1` = any hub download is a hard error (the build sets this by default) |

---

## 3. GPU / OpenVINO inside the exe

The provider is part of the frozen packages, so it has to be chosen **before**
the build. In the build folder, with the `.venv` that `build_windows.bat` made:

```bat
rem GPU (NVIDIA): replace the CPU wheel, never keep both
.venv\Scripts\python -m pip uninstall -y onnxruntime onnxruntime-gpu
.venv\Scripts\python -m pip install "onnxruntime-gpu[cuda,cudnn]"

rem or Intel (OpenVINO EP)
.venv\Scripts\python -m pip uninstall -y onnxruntime onnxruntime-openvino
.venv\Scripts\python -m pip install -r requirements-openvino.txt

build_windows.bat
```

Then on the gate PC the launcher's **Compute** list picks it (`auto` prefers
TensorRT → CUDA → OpenVINO → CPU). TensorRT still needs the TensorRT 10 DLLs on
the target machine (`TRT_ROOT`, see [WINDOWS.md](WINDOWS.md)).

---

## 4. Updating

* New code: `git pull` on the build machine and run `build_windows.bat` again.
* Copy `dist\PersianALPR\` over the old folder — **leave `data\` alone**: the
  database, snapshots, users and `launcher.json` live there, not in `_internal\`.

## 5. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Antivirus deletes or blocks the launcher | PyInstaller one-file exes get flagged | add the folder to the exclusions, or run `PersianALPR.exe --port 8088` directly |
| `PersianALPR.exe was not found` | launcher copied without the server | copy the whole folder (`PersianALPR.exe` + `_internal\` must sit next to the launcher) |
| `Port 8088 is already used` | another program took the port | pick another port in the list (e.g. 8090) |
| Status goes red: `The server did not answer` | the server crashed at start | read the log pane, then **Offline check** |
| `[FAIL] no ONNX weights` | `models\` missing next to the exe | copy the `.onnx` weights there (or run `scripts\fetch_models.py` and rebuild) |
| Dashboard shows *"UI not built"* | `frontend\dist` was empty at build time | install Node 20+, run the build again |
| `[FAIL] openvino` / `cuda` not in `providers:` | that wheel is not in the build | see §3 |
| Windows Firewall prompt | first start with Host `0.0.0.0` | Allow — needed for LAN access to the dashboard/cameras |
| Laptop sleeps, cameras stop | the server is a normal process | keep it awake, or run `PersianALPR.exe` as a service |

Related: [WINDOWS.md](WINDOWS.md) (running from source, GPU setup),
[OFFLINE_WINDOWS.md](OFFLINE_WINDOWS.md) (air-gapped `RUN.bat` route),
[REPORT.md](REPORT.md) (what was built and measured).
