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

Double-click **`build_windows.bat`** in the project folder. First it asks which
runtimes to ship inside the exe:

```
 Which ONNX runtime should be shipped inside the exe?

   [1] onnxruntime            CPU                     (default, ~330 MB)
   [2] onnxruntime-gpu        CUDA - NVIDIA GPU       (needs an NVIDIA driver on the target)
   [3] onnxruntime-openvino   Intel CPU/iGPU speed-up (no wheel for Python 3.14)

 Choose 1-3 [default 1]:

 Ship PyTorch too (.pt models, +2-4 GB)? [y/N]:
```

| Choice | What gets frozen | Notes |
| --- | --- | --- |
| 1 | `onnxruntime` (CPU) | works everywhere; the `.pt`/OpenVINO entries stay unavailable |
| 2 | `onnxruntime-gpu[cuda,cudnn]` | CUDA EP for the ONNX models; the cuBLAS/cuDNN DLLs are bundled into `_internal\`, so the target only needs an NVIDIA driver |
| 3 | `onnxruntime-openvino` | replaces the plain wheel → `ort_provider=openvino` |
| PyTorch y | + `ultralytics` + `torch` | step 3 then asks CUDA 12.x (cu124) or CPU torch; folder +2–4 GB |
| PyTorch n | — | torch/ultralytics are uninstalled from `.venv` so they can't leak in |

Only one ONNX Runtime wheel can exist in `.venv` (they all provide the
`onnxruntime` module) — the script uninstalls the others before installing the
chosen one, and verifies `import onnxruntime` afterwards.

No menu: `build_windows.bat <onnx 1-3> <torch y|n>`, e.g.
`build_windows.bat 2 y` = CUDA ONNX runtime + PyTorch.

Then it prints eight steps:

```
[1/8] creating .venv ...
[2/8] installing the build requirements ...
[3/8] optional runtimes ...                   (the chosen ONNX wheel + torch)
[4/8] checking the ONNX model weights ...    (runs scripts\fetch_models.py if missing)
[5/8] building the web UI ...                (npm ci && npm run build)
[6/8] building the server executable ...     (build_exe.spec   -> PersianALPR.exe)
[7/8] building the launcher executable ...   (launcher_exe.spec -> PersianALPRLauncher.exe)
[8/8] copying the launcher, the models and the rest of the project ...
```

Step 6 prints what is actually frozen, e.g.
`onnxruntime 1.20.1 -> AzureExecutionProvider, CPUExecutionProvider, OpenVINOExecutionProvider`
and the `[build_exe.spec] ship: ... | torch: yes/no | openvino EP: yes/no` line.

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
| **Torch device** | `auto` / `cuda` / `cpu` — the device for the `.pt` (PyTorch) models |
| **Runtime** | `auto (dashboard)` · `onnx - cpu` · `onnx - cuda` · `openvino - IR` · `torch - .pt` — sets the provider and the model family in one go |
| **Detector** / **Reader** | optional model choice for each; `auto (runtime default)` picks the matching one (`platrix*` for onnx, `*_ov` for OpenVINO IR, `*_pt` for torch) |
| **Open the browser when the server is ready** | opens the dashboard after `/api/health` answers |
| **Start the server automatically when this window opens** | for a gate PC that should just start |
| **Start (F5)** | checks the port, starts `PersianALPR.exe`, waits for `/api/health` |
| **Stop (Esc)** | stops the server and its child processes |
| **Save settings** | writes `data\launcher.json` (port, host, runtime, models, checkboxes) |
| **Offline check** | runs `PersianALPR.exe --check` and prints the result in the log |
| **Open in browser** | opens the dashboard URL |

The **Runtime** + **Detector** + **Reader** choice is written to `data\runtime.json` and
adopted into the dashboard settings (SQLite) when the server starts — so the
Settings page shows exactly what was launched, and the next time the launcher
opens it prepopulates those values again. See [RUNTIMES.md](RUNTIMES.md).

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

`build_windows.bat` prints the wheel it is freezing at step 6:

```
[6/8] building the server executable ...
    onnxruntime 1.32.0 -> AzureExecutionProvider, CPUExecutionProvider, CUDAExecutionProvider
```

Then on the gate PC the launcher's **ONNX** list picks it (`auto` prefers
CUDA → OpenVINO → CPU; the TensorRT EP is currently disabled in the engine).
The **Torch** list next to it is the device for the `.pt` models — see
[RUNTIMES.md](RUNTIMES.md) for the full model/device matrix and the
launcher↔dashboard sync.

### The exe runs on CPU although pip freeze shows onnxruntime-gpu

The exe carries **its own copy** of onnxruntime: whichever wheel was installed in
the **build `.venv`** (the one `build_windows.bat` creates). A GPU wheel installed
in your global Python or in another venv is not in the exe.

Check it in this order:

```bat
rem 1) what the exe itself contains - look for CUDAExecutionProvider
PersianALPR.exe --check

rem 2) what the build venv has - must list ONE line: onnxruntime-gpu
.venv\Scripts\python -m pip list | findstr /i onnxruntime

rem 3) what the running server reports
rem    http://127.0.0.1:8088/api/health -> compute.available, compute.chain, compute.gpu
```

| Result | Meaning | Fix |
| --- | --- | --- |
| `--check` lists only `CPUExecutionProvider` | the exe was built from the CPU wheel | install `onnxruntime-gpu[cuda,cudnn]` in `.venv`, rebuild |
| `.venv` lists both `onnxruntime` and `onnxruntime-gpu` | the CPU wheel overwrote the GPU DLLs | `pip uninstall -y onnxruntime onnxruntime-gpu`, then reinstall the GPU one |
| `available` has CUDA but `chain`/`sessions` are CPU | the CUDA EP failed to start (see the launcher log: `… failed (…) — falling back to CPU`) | CUDA/cuDNN runtime missing — see below |
| `compute.requested` is `cpu` | the launcher's **Compute** box is set to `cpu` | set it to `auto` or `cuda` and Save |

ONNX Runtime ≥ 1.27 (e.g. 1.32) is a **CUDA 13** build: it needs a driver with
CUDA 13 support and cuDNN 9. `pip install "onnxruntime-gpu[cuda,cudnn]"` pulls
the cu13 runtime + cuDNN 9 wheels into the build venv — `build_exe.spec` bundles
their DLLs into `_internal\` (CUDA EP is loaded from there), so the target PC
needs only a recent NVIDIA driver, no CUDA toolkit. With a plain
`onnxruntime-gpu` install the box has to provide CUDA 13 + cuDNN 9 on `PATH`
(`TRT_ROOT`/CUDA path details in [WINDOWS.md](WINDOWS.md)).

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
