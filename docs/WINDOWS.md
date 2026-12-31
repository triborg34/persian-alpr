# Running on Windows

> **Want a single folder with no Python on the target PC?** Run
> `build_windows.bat` once on a machine with internet: it builds
> `dist\PersianALPR\` with `PersianALPR.exe` (server) and
> `PersianALPRLauncher.exe` (window). Details: [EXE_WINDOWS.md](EXE_WINDOWS.md).
>
> **No internet on this PC?** Use the graphical launcher instead of the steps below:
> double-click **`RUN.bat`** — it builds `.venv` from the local `wheels/` folder and opens a
> window where you pick the port. Details: [OFFLINE_WINDOWS.md](OFFLINE_WINDOWS.md).
> The `run.ps1` route below fetches the model weights from the Hub on first start.

Two goals: start the system, and optionally put a GPU behind it.

## 1. Start it (CPU)

```powershell
git clone https://github.com/triborg34/persian-alpr.git
cd persian-alpr
py -m venv .venv
.\.venv\Scripts\Activate.ps1          # first time: Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
pip install -r requirements.txt
.\run.ps1                              # installs/fetches what is missing, builds the UI, serves :8088
```

`.\run.ps1` is the Windows twin of `run.sh`: it picks the venv interpreter, checks packages, fetches the
ONNX weights, builds `frontend/dist` if needed, then starts uvicorn on <http://localhost:8088>.
Options: `-Port 9000`, `-Dev` (vite on :5173), `-Gpu`, `-Provider cuda|tensorrt|auto|cpu`.

## 2. Use the GPU

The engine talks to ONNX Runtime, so "using the GPU" = giving ONNX Runtime a GPU build plus the CUDA
libraries. Four steps, once:

```powershell
# a) GPU build of ONNX Runtime — REMOVE BOTH FIRST, they share the `onnxruntime`
#    package. Keeping onnxruntime (CPU) next to onnxruntime-gpu overwrites the
#    GPU DLLs, and the EPs then fail to initialise.
pip uninstall -y onnxruntime onnxruntime-gpu
pip install "onnxruntime-gpu[cuda,cudnn]"

# b) CUDA + cuDNN. Which ones depends on the ONNX Runtime version:
#      ORT <= 1.26 : CUDA 12.8, cuDNN 9.x
#      ORT >= 1.27 : CUDA 13.0, cuDNN 9.x   (the PyPI wheel is a cu13 build)
#    The [cuda,cudnn] extra above pulls the nvidia-* wheels (cu13 runtime, cuDNN
#    9) into site-packages; ORT loads them itself on Windows, so nothing has to
#    go on PATH. To use a full NVIDIA install instead, unset the extra and point
#    PATH at it (System Properties -> Environment Variables -> Path):
#      C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v13.x\bin
#      C:\Program Files\NVIDIA\CUDNN\v9.x\bin
$env:PATH = "C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v13.0\bin;C:\Program Files\NVIDIA\CUDNN\v9.10\bin;" + $env:PATH
#    A 13.x driver (CUDA UMD 13.x) runs a 13.0 build; a 12.8 build needs a driver
#    that supports CUDA 12.8. Set ALPR_PRELOAD_DLLS=0 to stop the automatic
#    nvidia-wheel preload and manage the DLLs yourself.

# c) optional but fastest: TensorRT 10.x — unzip, then point TRT_ROOT at it
$env:TRT_ROOT = "C:\TensorRT-10.7.0"
$env:PATH = "$env:TRT_ROOT\lib;" + $env:PATH

# d) verify what this machine can actually do
python scripts/check_gpu.py
```

`check_gpu.py` prints the GPU, the available execution providers and whether the TensorRT DLLs are
reachable — it tells you the missing piece instead of failing on the first frame.

Then restart the service with the provider set:

```powershell
.\run.ps1 -Gpu                       # ALPR_PROVIDER=auto inside the process
# or pick one explicitly
.\run.ps1 -Provider cuda             # needs only CUDA + cuDNN (simplest, ~3-5x CPU)
.\run.ps1 -Provider tensorrt         # fastest, needs TensorRT 10 libs
```

`run.ps1 -Provider ...` sets `$env:ALPR_PROVIDER` **for that process only**, which is the safest option —
no global state to forget about. If you prefer it permanent:

```powershell
setx ALPR_PROVIDER tensorrt          # new shells only; then just run .\run.ps1
```

### Build the engines once (TensorRT)

TensorRT compiles a plan per model+shape; the first run is slow, later runs load the cached plan:

```powershell
python scripts/trt_build.py          # prints first-run vs mean latency per model
python scripts/trt_build.py --bench 50
```

Plans are cached in `ALPR_TRT_CACHE` (default `data\trt-cache`).

### Confirm it worked

Open <http://localhost:8088/api/health> — `compute.sessions` must list the GPU provider:

```json
"compute": { "sessions": { "plate_yolo.onnx": ["TensorrtExecutionProvider", "CUDAExecutionProvider", "CPUExecutionProvider"] } }
```

The dashboard header also shows the state; `python scripts/check_gpu.py` is the quick CLI check.

## 2b. Intel CPU / iGPU speed-up (OpenVINO, no GPU needed)

On a normal Intel desktop or mini-PC the OpenVINO EP roughly halves the frame time (measured here:
133–140 ms -> 64 ms per frame on 4 vCPU). It replaces the ONNX Runtime wheel; there is nothing to build.

```powershell
. .\.venv\Scripts\Activate.ps1
pip uninstall -y onnxruntime                    # never keep both wheels together
pip install -r requirements-openvino.txt        # onnxruntime-openvino
python scripts/check_gpu.py                     # OpenVINOExecutionProvider = available
python scripts/bench_providers.py               # cpu vs openvino on the sample frames
.\run.ps1 -Provider openvino                    # or just .\run.ps1 — `auto` picks the EP up
```

Extra knobs (all optional): `ALPR_OV_DEVICE=GPU.0` for the Intel iGPU, `NPU` for a Core Ultra NPU,
`ALPR_OV_CACHE` to move the compiled-graph cache (default `data\ov-cache`), `ALPR_OV_THREADS`,
`ALPR_OV_STREAMS`, `ALPR_OV_PRECISION=FP16`, `ALPR_OV_CONFIG` for raw OpenVINO properties as JSON.
Do not set `ALPR_OV_STREAMS` unless you measure a win — 2 streams was *slower* in the reference runs.

The compiled graph is cached, so the extra ~0.5 s of session load happens once per model/shape and not on
every start. A GPU box still prefers TensorRT/CUDA: `auto` tries TensorRT, CUDA, OpenVINO, then CPU.

## 3. Common Windows problems

| Symptom | Cause | Fix |
|---|---|---|
| `ModuleNotFoundError: No module named 'onnxruntime'` | the wheel is not installed in the Python you are running — often after `pip uninstall onnxruntime` to try OpenVINO, or because the install failed | `pip install -r requirements.txt` (the same interpreter: `.venv\Scripts\python -m pip ...`); for the OpenVINO EP it is `pip install -r requirements-openvino.txt` — that wheel also provides the `onnxruntime` module. On Python 3.14 there is no OpenVINO wheel: use 3.13 or the CPU EP |
| `DLL load failed while importing onnxruntime_pybind11_state` | CUDA/cuDNN `bin` folders not on PATH | add them (step b), open a **new** shell |
| providers list CUDA but every session runs on CPU | `onnxruntime` (CPU) also installed, or cuDNN/cuBLAS DLLs not loadable | `pip uninstall -y onnxruntime onnxruntime-gpu` then `pip install "onnxruntime-gpu[cuda,cudnn]"`; `make_session()` now prints which EP failed and why |
| `scripts/trt_build.py` says "missing: models\plate_yolo.onnx" | weights not fetched | `python scripts/fetch_models.py` |
| provider list shows only CPU after `pip install onnxruntime-gpu` | both wheels installed / wrong one wins | `pip uninstall -y onnxruntime onnxruntime-gpu` then install only `onnxruntime-gpu` |
| TensorRT silently falls back to CPU | `nvinfer_10*.dll` not found | set `TRT_ROOT` and add `%TRT_ROOT%\lib` to PATH |
| `No matching distribution found for onnxruntime-gpu` | the version is older than the interpreter (or CUDA 11) | install unpinned: cp314 wheels exist from onnxruntime-gpu 1.24.1; CUDA 11 has no 3.14 build |
| `No matching distribution found for onnxruntime-openvino` | Python **3.14+**, 32-bit, or no Intel wheel for the version | 3.14 has **no** OpenVINO wheel (Intel stops at cp313, newest EP 1.24.1) — use a Python 3.13 venv for the speed-up, or the CPU EP. macOS/ARM: CPU EP only |
| `ALPR_PROVIDER=openvino` still logs `-> CPUExecutionProvider` | plain `onnxruntime` wheel installed, or both wheels present | `pip uninstall -y onnxruntime onnxruntime-openvino` then `pip install -r requirements-openvino.txt` |
| OpenVINO slower than CPU | too many streams / threads for the box | unset `ALPR_OV_STREAMS`/`ALPR_OV_THREADS`, re-run `scripts/bench_providers.py` |
| `Activate.ps1 cannot be loaded` | execution policy | `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` |
| snapshots missing on the dashboard | old build wrote Persian filenames (fixed in `a482cf5`) | `pip install -r requirements.txt` is not enough — pull latest `main` |
| camera stays "قطع" | RTSP blocked / wrong sub-stream URL | try `subtype=1`, or test the URL in VLC first |
| `npm` not found during `run.ps1` | Node.js missing (only needed for the first build) | install Node 20+, or copy a prebuilt `frontend\dist` |

The PyTorch/Hezar OCR models use **torch**, not ONNX Runtime: install the CUDA build
(`pip install torch --index-url https://download.pytorch.org/whl/cu124`) if you want those on the GPU too.
