# پلاک‌خوان فارسی — Persian ALPR (Iranian plates) for CCTV

[![ci](https://github.com/triborg34/persian-alpr/actions/workflows/ci.yml/badge.svg)](https://github.com/triborg34/persian-alpr/actions/workflows/ci.yml)
[![licence: MIT](https://img.shields.io/badge/licence-MIT-14b8a6.svg)](#8-limitations--attribution)

![داشبورد](docs/screenshot-dashboard.png)

> **[docs/REPORT.md](docs/REPORT.md)** — single-page project report: what was built, measured numbers,
> every bug found and fixed, and the known limitations.

A complete, self-hosted **Automatic Number Plate Recognition** system for **Iranian (Persian) license
plates**: a deep-learning engine, an HTTP/WebSocket backend with SQLite storage, and a React dashboard —
built to sit in front of any RTSP camera.

No cloud, no external calls at runtime: footage, plates and snapshots never leave your machine.

```
CCTV / RTSP ──► Camera worker ──► Plate detector (YOLOv8 ONNX)
                                     │  crop + enhance (CLAHE, unsharp, normalise)
                                     ▼
                               CRNN + CTC reader (ONNX) ──► "55د63213"
                                     │  decode: 55 · د · 632 · ایران 13 → اصفهان / شخصی
                                     ▼
                        SQLite + snapshots + WebSocket ──► React dashboard
```

---

## 1. Engine — what actually reads the plate

After surveying the open-source options for Iranian plates (YOLOv7/YOLOv8 char-detection pipelines,
CRNN+CTC papers, various Flask demos), the engine uses the **Platrix** model set because it is the only
one that is (a) ONNX-only — no PyTorch, no TensorFlow, so it runs on a plain CPU box, and (b) tuned on
**real grayscale gate/road surveillance frames** rather than staged photos.

| File | Role | Input | Output |
| --- | --- | --- | --- |
| `plate_yolo.onnx` | plate detector (YOLOv8, 1 class) | 640×640 RGB, letterboxed, `/255` | `(1,5,N)` → cx, cy, w, h, conf |
| `plate_yolo_fallback.onnx` | second detector, runs only when the first finds nothing (trucks, night, small/distant plates) | 640×640 | same |
| `ocr_crnn.onnx` | whole-plate reader (CRNN + CTC), segmentation-free | `(1,1,32,128)` grayscale `/255` | `(1,31,33)` logits, blank = 32 |
| `ocr_crnn.labels.json` | 32 classes: digits `0-9` + letters `ا ب ت ث ج ح د ز س ش ص ط ع ق ل م ن ه و پ ژ ی` | | |

Why a whole-plate CRNN instead of character detection: no fragile character splitting, no per-character
NMS, and it survives the broken/tilted plates that character detectors drop.

Published figures for these weights: detector mAP@0.5 ≈ 0.99 on held-out real frames, reader 93 %
whole-plate in training / 98 % on real photos, 95.9 % → 97.7 % end-to-end with the fallback detector.
Measured on this build (4 vCPU, no GPU): **35–120 ms per frame**, ~20–28 fps on a 640×480 gate frame —
**twice that with the OpenVINO EP** (median 64 ms, see §6).

**Engine modules** (`engine/`)

| Module | Purpose |
| --- | --- |
| `detector.py` | ONNX YOLOv8 inference, letterbox, NMS, fallback detector, crop with padding |
| `enhance.py` | grayscale, 6× upscale of small crops, CLAHE local contrast, unsharp mask, mean/std normalisation |
| `reader.py` | CRNN inference, CTC greedy decode + per-character confidence, plate string normalisation |
| `plate_format.py` | Iranian layout `DD L DDD RR` parser, **31-province region-code table**, middle-letter usage table |
| `pipeline.py` | `ALPREngine.process_frame()`, annotated frame rendering (Persian labels via Pillow) |
| `ort_providers.py` | execution-provider chain: **TensorRT → CUDA → CPU**, engine cache, warm-up |
| `safe_io.py` | ASCII-only snapshot filenames + encoding-safe JPEG write (see §9) |

Plate decoding is a first-class feature, not an afterthought: every read is split into
`part1 · letter · part2 · region`, the 2-digit region code is mapped to its province (10–99), and the
middle letter is mapped to the vehicle class (شخصی / تاکسی / انتظامی / سپاه / ارتش / دولتی / معلولین …).

---

## 2. Backend — `backend/`

FastAPI + SQLite (WAL). One **worker thread per camera** with automatic reconnect and backoff, frame
striding, an FPS cap, duplicate suppression (default 45 s per plate per camera), JPEG snapshot per read
and live WebSocket fan-out.

Frame capture uses `backend/grabber.py` — a threaded **freshest-frame** reader adapted from
`engine/camera.py` in [triborg34/Persian-Anpr-Engine](https://github.com/triborg34/Persian-Anpr-Engine).
A background thread drains the RTSP socket continuously and always exposes the newest frame, so the
detector never works on a stale buffer (OpenCV's default buffering makes live RTSP lag by seconds).
File sources are paced at their native FPS instead of being drained, and EOF rewinds for looped demos.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | engine/camera/config status |
| `POST` | `/api/recognize?save=true` | read a plate from an uploaded image |
| `POST` | `/api/recognize/annotated` | same, returns the image with boxes |
| `GET` | `/api/cameras` | cameras + live worker state (status, frames, plates) |
| `POST/PUT/DELETE` | `/api/cameras[/{id}]` | camera CRUD (RTSP/HTTP/webcam index/file) |
| `POST` | `/api/cameras/{id}/start\|stop` | control the worker |
| `GET` | `/api/preview/{id}` | MJPEG live preview with boxes drawn |
| `GET` | `/api/preview/{id}/frame` | single annotated JPEG |
| `GET` | `/api/detections` | filter by plate, camera, province, list, date range |
| `GET` | `/api/detections/{id}` | one read: crop + **full frame**, decoded fields, plate history, cameras seen |
| `GET` | `/api/snapshots/{name}` | plate crop or full frame JPEG (legacy Persian filenames still resolve) |
| `GET` | `/api/detections/export.csv` | CSV export (UTF-8 BOM, opens in Excel) |
| `GET` | `/api/detections/pdf` | the same history as a printable A4 PDF (same filters; Jalali dates in the header) |
| `GET` | `/api/backup` | one JSON file: settings, cameras with their regions, white/black list (`?with_detections=1` adds the reads) |
| `POST` | `/api/backup/restore` | put a backup back; `?mode=merge` keeps current data, `replace` clears first |
| `GET` | `/api/stats` | totals, hourly histogram, top provinces |
| `GET` | `/api/frames` | recent full-frame snapshots for the gallery grid |
| `GET` | `/api/system` | CPU/RAM/disk/temps/GPU/process health for the dashboard |
| `GET/PUT` | `/api/settings` | runtime thresholds (see §6) |
| `GET/POST/DELETE` | `/api/watchlist[/{id}]` | white/black list |
| `WS` | `/api/ws` | live detection events |

Set `ALPR_API_KEY` to require `X-API-Key` on API calls (the dashboard reads it from `VITE_API_KEY`).

All other API calls need a signed-in user (`Authorization: Bearer <token>`, see §12b); the login
screen itself uses `/api/auth/status`, `/api/auth/login` and — on a fresh install — `/api/auth/setup`.

| `GET/POST` | `/api/auth/{status,login,setup,me,logout,password}` | sign in and manage your own password |
| `GET/POST/PATCH/DELETE` | `/api/users[/{id}]` | user list and roles (admin only) |

---

## 3. Dashboard — `frontend/`

React 18 + Vite, fully RTL Persian, dark theme, no UI framework.

* **داشبورد** — today's count, unique plates, blacklist hits, camera count, hourly histogram, province
  ranking, latest reads, live event feed (WebSocket).
* **پایش زنده** — camera cards with live MJPEG preview and detection boxes, click to enlarge, per-camera
  frame/plate counters, start/stop, live events table.
* **تاریخچه تردد** — plate/camera/province/list/date filters, snapshot thumbnails, CSV export.
* **دوربین‌ها** — add/edit/delete cameras, RTSP presets, FPS and confidence per camera.
* **لیست سفید / سیاه** — watchlists; matches are flagged on every read and in the live feed.
* **گالری قاب کامل** — responsive grid of every stored full frame, with plate chip, time, camera,
  list badge and a zoom view; click a tile to open its detail page.
* **وضعیت سیستم** (dashboard) — live CPU % with per-core bars and sparkline, RAM/swap, disk, service RSS
  and CPU, thread/camera counts, NVMe temperature, and GPU utilisation when an NVIDIA card is present
  (`GET /api/system`, psutil based, polled every 3 s).
* **آزمایش تصویر** — drag & drop an image, get the annotated result and the decoded plate fields.
* **جزئیات پلاک** (`/detection/:id`) — opens from any plate chip: the full annotated frame of that
  moment (zoomable), the enlarged plate crop, every decoded field with confidences and bbox, sightings
  of that plate, and which cameras saw it.

Plates are shown in the compact Iranian form **`14ق34214`** (2 digits · letter · 3 digits · region code)
with the letter tinted teal, rendered with `unicode-bidi: isolate-override` so Persian/RTL bidi
reordering can't scramble the glyph order.

---

## 4. Run it

### Local (CPU)

```bash
git clone https://github.com/triborg34/persian-alpr.git
cd persian-alpr
./run.sh              # installs deps, fetches models, builds UI, serves :8088
./run.sh dev          # vite :5173 + uvicorn :8088 --reload
```

**Python version:** 3.10–3.13 is the stack this project was measured on; **3.14 also installs** —
`requirements.txt` carries markers that swap in ONNX Runtime 1.24+, numpy 2.3+ and Pillow 11.3+ (the first
releases with cp314 wheels). One caveat: the **OpenVINO speed-up needs 3.13 or older** (§6), because Intel
stops at cp313. Nothing else cares about the version.

Manual:

```bash
pip install -r requirements.txt
python scripts/fetch_models.py
# one-link alternative (no Hugging Face needed):
python scripts/fetch_models.py --with-zip
cd frontend && npm install && npm run build && cd ..
python -m uvicorn backend.main:app --host 0.0.0.0 --port 8088
```

Open **http://localhost:8088**.

### Docker

```bash
docker compose up --build -d      # http://localhost:8088
```

### Add a camera

Dashboard → **دوربین‌ها** → «افزودن دوربین», or:

```bash
curl -X POST localhost:8088/api/cameras -H 'content-type: application/json' -d '{
  "name": "دوربین ورودی گیت شمالی",
  "url": "rtsp://admin:pass@192.168.1.108:554/cam/realmonitor?channel=1&subtype=1",
  "direction": "entry",
  "fps_limit": 4
}'
```

Accepted sources: `rtsp://…`, `http(s)://…/snapshot.jpg`, a webcam index (`0`), or a file path
(`/data/plate.mp4`) — the last two are handy for testing. `direction` is `entry`, `exit` or `both`.

### Batch CLI

```bash
python cli.py image shots/ --json out.json
python cli.py video data/demo_gate.mp4 --stride 5 --csv out.csv --save-annotated out/
python cli.py stream rtsp://admin:pass@192.168.1.108:554/stream1 --seconds 30
python cli.py image plate.jpg --zone arvand --ocr-model chars_v26   # two-line free-zone plate
```

---

## 5. OCR models — switching at runtime

The character reader is pluggable; pick one in **تنظیمات → مدل خواندن حروف (OCR)** and the engine swaps
it live (no restart, running cameras keep going). `GET /api/models` lists the catalog with availability.

| id | model | runtime | measured | notes |
| --- | --- | --- | --- | --- |
| `platrix` | Dibachain/Platrix CRNN (ONNX) | onnxruntime | **10/10** valid, ~55 ms/img | default, no PyTorch |
| `chars_v26` | `models/chars_best_v26.onnx` (YOLO character detector) | onnxruntime | **10/10** valid, ~40-60 ms/crop | reads a plate crop, see §5.1 |
| `hezar_plate` | `hezarai/crnn-fa-license-plate-recognition-v2` | torch + hezar | **10/10** valid, ~85 ms/img | needs ~1 GB of wheels |
| `hezar_base` | `hezarai/crnn-base-fa-v2` | torch + hezar | 0/10 on plates | general printed text, experiments only |

Measured on the ten reference frames in `samples/img-test/` (valid = the string decodes to a legal
Iranian layout). Install the optional models with `pip install -r requirements-hezar.txt` (or build the
image with `--build-arg WITH_HEZAR=1`); without them the options simply show as *unavailable* and the
engine keeps the ONNX reader.

### 5.1 Character-detector models (`chars_v26`)

`models/chars_best_v26.onnx` is a **YOLO character detector**: given a plate crop it returns one box and
class per character (300 queries of `x1,y1,x2,y2,score,class`), and decoding is just "sort by x, join the
classes" — the same thing the training pipeline did. The class list lives next to the model in
`models/chars_v26.labels.json` (39 entries: `0-9`, `D`, `S`, `الف` … `ی`; index 32 is `ه` with a ZWNJ).

Input handling must match Ultralytics `predict`, i.e. a **letterbox on the crop** (aspect-preserving
resize + grey pad to a square). Two plausible-looking alternatives were measured and are wrong:

| input | result |
| --- | --- |
| letterboxed **crop** (416 px) | **10/10**, ~62 ms |
| letterboxed crop (320 px) | 9/10, ~39 ms |
| crop stretched to a square | 3-4/10 (aspect destroyed) |
| whole frame instead of the crop | 4/10 at 340 ms (glyphs too small) |

The reader tries 416 first, then 320 and 640 until the decoded string parses as a legal Iranian layout,
so a marginal plate gets a second opinion instead of a silent bad read.

`chars_v26` is as accurate as the Platrix CRNN (10/10) but ~1.8× slower end to end (~270 ms/frame vs
~145 ms); keep Platrix as the default and use this when a different opinion is useful.

### 5.2 Plate detectors — also switchable

`تنظیمات → مدل تشخیص محل پلاک` picks how plate **boxes** are found:

| id | model | notes |
| --- | --- | --- |
| `platrix_yolo8` | `models/plate_yolo.onnx` + `plate_yolo_fallback.onnx` | default, keeps the night/truck fallback |
| `yolo11_plate` | `models/plate_det_model.onnx` (Ultralytics YOLO11n, 1 class) | tighter boxes on small plates, no fallback |

`GET /api/models` returns both catalogs (`items`, `detectors`) and the active ids; a missing file shows
the entry as *unavailable* in Settings instead of breaking the running engine.

### 5.3 Reference data — `models/plate_data.json`

When present, province, sub-region (e.g. «شاهین‌شهر و میمه») and the plate type with its badge colours
come from this file (31 provinces, 90 region codes, letter lists per code). `engine/province_data.py`
indexes it once and `decode_full()` attaches `area`, `plate_type_id`, `plate_bg`, `plate_fg` to every
detection; the API returns `area` and `plate_color` too. Without the file everything falls back to the
static tables in `engine/plate_format.py`.

### 5.4 Small, distant and fast plates

Three optional stages attack the frame where a single pass fails. All are off-by-default-safe and
measurable per camera; numbers below are the 10 reference frames, CPU.

| stage | what it does | measured (10 frames) |
| --- | --- | --- |
| **refine** (`refine`, on by default) | when a plate box is narrower than `refine_below_px`, run the plate detector again on a native-resolution crop around it and keep the better box | 10/10 · 148 ms → 228 ms |
| **vehicle gate** (`vehicle_gate`, off by default) | `yolov8n_vehicles.onnx` (COCO: car/bus/truck) finds the vehicle first, then the plate is searched inside that native-resolution crop | 10/10 · 148 ms → 395 ms (with fallback) · **6/10 without fallback** |
| **tracker + voting** (`use_tracker`, on by default) | one track per plate per camera; the report keeps the most confident read of the pass | **4/10 on the last frame of a blurred pass → 10/10 voted** |

Why the gate needs `gate_fallback` on: if the vehicle detector misses a car (motorcycle, a car half out
of frame, night silhouette) the plate is lost entirely — 4 frames of the reference set. With the fallback
the gate only *prioritises* vehicles, so it cannot lose a plate, it only costs time. Enable it when your
cameras are 1080p or better, where the single-stage pass throws away most of the plate's pixels.

The winner of a track is the read with the best **OCR confidence × crop sharpness** (Laplacian
variance). Both simpler rules were measured and are wrong on a 2-sharp/3-blurred pass:

| vote rule | result |
| --- | --- |
| most votes | 4/10 — once a car blurs, every later frame repeats the *same* wrong string, so the blur wins the majority |
| highest OCR confidence | 9/10 — blur can make the reader *more* confident (`س` read as `ص` at 0.98 vs the sharp frame's 0.91) |
| confidence × sharpness | **10/10** — the blurry crop scored 907 against 5 322 for the sharp one |

`vote_min` (default 1) can hold a plate back until it has been read on *n* frames — 2 or 3 removes
one-frame flukes at the cost of dropping very fast cars.

CLI equivalents: `--vehicle-gate`, `--veh-conf`, `--no-refine`, `--no-track`, and `--zone <id>` for
free-zone plates (see §11).

### Running fully offline (air-gapped)

```bash
pip install -r requirements-hezar.txt          # torch + hezar (once, with internet)
python scripts/fetch_models.py --with-hezar    # ONNX weights + Hezar checkpoints -> ./models
python scripts/fetch_models.py --with-zip      # OR: everything (weights + Hezar) from one models.zip
python scripts/fetch_hezar.py --check          # what is on disk
python scripts/fetch_hezar.py --verify         # load each model with the network switched off
ALPR_OFFLINE=1 ./run.sh                        # engine never touches the network
```

`scripts/fetch_hezar.py` copies each checkpoint (weights, `model_config.yaml`, preprocessor config)
into `models/hezar/<model_id>` plus a `hezar_manifest.json` (repo, revision, file list, size). The
registry is **local-first**: when that directory exists the reader loads it with
`Model.load(path, load_locally=True)` and never contacts the Hub (~0.1 s cold start). With
`ALPR_OFFLINE=1` (or `HF_HUB_OFFLINE=1`) any model that was not fetched is reported as unavailable
instead of silently trying the network. The Settings page marks each model
«روی دیسک — آفلاین» or «از اینترنت لود میشود». Downloads are gitignored (`models/hezar/`).

Both readers emit the same **canonical** plate string (Latin digits, e.g. `81ی32244`) so the database,
dedupe, search and watchlists behave identically whichever model is active; the UI always renders
Persian digits.

### Per-camera region (ROI)

A camera can be limited to a polygon — the gate lane, one direction of the road — and only plates whose box
falls inside it are read and stored. Everything outside is ignored, which removes most false hits on
number plates from other lanes, signs and parked cars.

* **UI:** دوربین‌ها → ویرایش → «ناحیه تشخیص (ROI)». The still frame is shown; click to add points,
  «کل قاب مستطیلی» fills the frame as a starting rectangle, «پاک کردن ناحیه» goes back to the whole frame.
  The live preview dims everything outside the region so you can see what is being watched.
* **API:** `region` on `POST/PUT /api/cameras` as normalised points `[[0.1,0.2],[0.6,0.2],[0.6,0.9]]`
  (3–64 points, each 0..1, clamped). `null`/`[]` = whole frame. Invalid polygons are rejected with 400.
  `DELETE /api/cameras/{id}/region` clears it.
* **CLI:** `--region "0.1,0.2 0.6,0.2 0.6,0.9"` (JSON also accepted).

Coordinates are **normalised**, so the region keeps working if you switch from the main to the sub stream
or change resolution. A box counts as inside when its centre is inside, or at least half of eight sampled
points are — a plate straddling the line is not dropped by a single-pixel miss. With the vehicle gate on,
vehicles outside the region are skipped too, which is where the time saving comes from.

### Stopping the server

One `Ctrl+C` is enough: the MJPEG preview and the WebSocket poll a shutdown flag that the SIGINT/SIGTERM
handler sets, so they end immediately (measured 0.4-0.6 s with a preview stream *and* a websocket open,
against 20 s and a "Waiting for connections to close" prompt before). The launchers also pass
`--timeout-graceful-shutdown 3` as a backstop.

If it ever does hang — a browser tab holding `/api/preview` open is the usual reason — press `Ctrl+C`
once more (uvicorn says so), or `pkill -f uvicorn`.

## 6. GPU / TensorRT

Everything goes through `engine/ort_providers.py`, so switching to a GPU box needs no code change:

```bash
pip uninstall -y onnxruntime && pip install onnxruntime-gpu   # + CUDA, cuDNN, TensorRT libs
python scripts/trt_build.py                                   # builds & caches TRT engines, prints latency
ALPR_PROVIDER=tensorrt ./run.sh                               # or: ALPR_PROVIDER=auto
```

Leave `onnxruntime-gpu` unpinned: the wheel follows the interpreter (cp314 builds exist from 1.24.1 on, so
Python 3.14 is fine here — unlike the OpenVINO EP below). What does *not* exist is a CUDA 11 build for
Python 3.14; that combination needs 3.13.

Two things bite on Windows: **never keep `onnxruntime` and `onnxruntime-gpu` in the same environment**
(they share the `onnxruntime` package, so the CPU wheel's DLLs overwrite the GPU ones and every session
lands on CPU while the EP is still advertised), and ORT **1.27+ is a CUDA 13.0 / cuDNN 9 build**
(`1.32.0` needs CUDA 13). The shortest path:

```bash
pip uninstall -y onnxruntime onnxruntime-gpu
pip install "onnxruntime-gpu[cuda,cudnn]"   # pulls the cu13 runtime + cuDNN 9 wheels
python scripts/trt_build.py                 # per-model table: the EP each session really got
```

`scripts/trt_build.py` prints the chain, then one row per model with the provider its session actually
got — a fallback after a DLL problem shows up there, with `make_session()` printing the failed EP and the
reason above the table. `ALPR_PRELOAD_DLLS=0` turns off the automatic nvidia-wheel preload.

`auto` (the default) picks TensorRT if the EP is present, else CUDA, else OpenVINO, else CPU — a broken
GPU/OpenVINO install can never take the service down, it just falls back and says so on stdout. TensorRT engines are compiled once per model+shape
and cached in `ALPR_TRT_CACHE` (`data/trt-cache`), FP16 by default (`ALPR_TRT_FP16=0` for FP32).
`GET /api/health` reports `compute.sessions`, i.e. exactly which provider each model is running on.

Docker with a GPU: `docker compose -f docker-compose.yml -f docker-compose.gpu.yml up --build`
(needs the NVIDIA driver + nvidia-container-toolkit on the host).

**Windows:** full walkthrough (venv, `onnxruntime-gpu`, CUDA/cuDNN/TensorRT paths, `run.ps1 -Gpu`,
engine warm-up, troubleshooting table) in **[docs/WINDOWS.md](docs/WINDOWS.md)**.
Packaged build with no Python on the target PC: run `build_windows.bat` → `dist\PersianALPR\`
(`PersianALPR.exe` server + `PersianALPRLauncher.exe` window) — see
**[docs/EXE_WINDOWS.md](docs/EXE_WINDOWS.md)**.

Model format and device (`.pt` on torch cuda/cpu, `.onnx` on onnxruntime
cpu/cuda/openvino) — dashboard setting + launcher, synced through
`data/runtime.json` — see **[docs/RUNTIMES.md](docs/RUNTIMES.md)**.

```powershell
python scripts/check_gpu.py     # what can this machine actually do?
.\run.ps1 -Gpu                  # ALPR_PROVIDER=auto for that process, then start
```

### OpenVINO — CPU speed-up without a GPU

A plain Intel/AMD desktop CPU runs the plates models through the stock ONNX Runtime CPU kernel. The
**OpenVINO EP** compiles the same ONNX graphs for the Intel CPU and needs no model conversion:

```bash
pip install -r requirements.txt
pip uninstall -y onnxruntime && pip install -r requirements-openvino.txt   # REPLACES the cpu wheel
python scripts/check_gpu.py                  # shows the EP and the device it will use
python scripts/bench_providers.py            # cpu vs openvino, one process each
ALPR_PROVIDER=openvino ./run.sh              # or leave it unset — `auto` uses the EP when present
```

**If `pip install` says `No matching distribution found for onnxruntime-openvino`**, the box has no
compatible wheel — there is no macOS or ARM build, and 1.20.0 stops at Python 3.12:

| Your machine | Do this |
| --- | --- |
| Python **3.13** | works: `pip install -r requirements-openvino.txt` (resolves to the 1.24.x EP) |
| Python **3.14+** | **no OpenVINO EP exists** — Intel's newest (1.24.1) stops at cp313. The app itself runs on 3.14 via `requirements.txt` (CPU EP); use a 3.13 venv for the 2x |
| macOS (Intel or Apple Silicon), ARM/Raspberry Pi, 32-bit | no OpenVINO EP exists — stay on `requirements.txt` and the CPU EP |
| Linux x86_64, Python 3.10-3.12, still no match | glibc < 2.28 (CentOS 7 / Ubuntu 18.04) — upgrade the distro or use the CPU EP |

Check the three things pip looks at with
`python -c "import sys,platform;print(sys.version.split()[0], platform.system(), platform.machine())"`.

Measured on this repo's 10 reference frames (**4 vCPU, no GPU**):

| provider | median | min | p95 | throughput | speed-up |
| --- | --- | --- | --- | --- | --- |
| CPU EP (`onnxruntime`) | 133–140 ms | 110 ms | 213–223 ms | ~7.2–7.5 fps | — |
| OpenVINO EP, `ALPR_OV_DEVICE=CPU` | **64 ms** | 61 ms | 117 ms | **15.6 fps** | **2.1×** |

(Run with OpenVINO EP 1.20.0; 1.23.0 measured the same on this host — 62 ms median, 16.0 fps — and both
versions pass `tests/smoke.py`, so the requirements range is safe.)

Plate reads are identical (same weights, same decode); `tests/smoke.py` passes on both. Two notes from
the measurements: `ALPR_OV_THREADS` made no difference at 4 vCPU (leave it unset), and
`ALPR_OV_STREAMS=2` made it **slower** (117 ms) — don't set it for this workload. `ALPR_OV_STATIC_SHAPES=1`
is within noise (64.0 vs 64.3 ms) even though two of the graphs have symbolic shapes.

The EP also reaches an **Intel iGPU or NPU** (`ALPR_OV_DEVICE=GPU.0` / `NPU` / `AUTO:GPU,CPU`), which is a
cheap upgrade on a mini-PC — but measure it: the graphs are small and iGPU launch overhead can eat the win.

Docker: `docker compose -f docker-compose.yml -f docker-compose.openvino.yml up --build` (the Dockerfile
already swaps the wheel through `ORT_PACKAGE`), no extra CUDA layers. An iGPU needs `/dev/dri` mapped —
see the comments in that compose file.

| Env var | Default | Meaning |
| --- | --- | --- |
| `ALPR_PROVIDER` | `auto` | `auto` \| `tensorrt` \| `cuda` \| `openvino` \| `cpu` (`ov`/`intel` are aliases) |
| `ALPR_OV_DEVICE` | `CPU` | OpenVINO target: `CPU` \| `GPU`/`GPU.0` \| `NPU` \| `AUTO:GPU,CPU` \| `HETERO:GPU,CPU` |
| `ALPR_OV_CACHE` | `data/ov-cache` | compiled-graph cache (restart does not recompile) |
| `ALPR_OV_THREADS` | OpenVINO default | inference threads (unset is fastest here) |
| `ALPR_OV_STREAMS` | OpenVINO default | parallel streams — throughput, but 2 was slower in our runs |
| `ALPR_OV_PRECISION` | OpenVINO default | `FP32` \| `FP16` \| `ACCURACY` |
| `ALPR_OV_STATIC_SHAPES` | `0` | `1` = `disable_dynamic_shapes` for fully static graphs |
| `ALPR_OV_CONFIG` | — | raw OpenVINO properties as a JSON string, passed as `load_config` |
| `ALPR_TRT_CACHE` | `data/trt-cache` | engine/plan cache directory |
| `ALPR_TRT_FP16` | `1` | half precision TensorRT engines |
| `ALPR_TRT_WORKSPACE_GB` | `2` | TensorRT builder workspace |
| `ALPR_WARMUP` | `1` | run one dummy frame per model at startup |
| `ALPR_OFFLINE` | `0` | never touch the network; only locally fetched models are offered |

`GET /api/health` → `compute` reports `openvino` and `openvino_device` next to the GPU flags, so the
dashboard/API tells you which engine is really running.

## 7. Settings (thresholds) — تنظیمات

The dashboard has a **تنظیمات** page that edits the runtime thresholds; they are stored in SQLite,
applied to every running camera immediately (no restart) and survive restarts.

| Setting | Default | Meaning |
| --- | --- | --- |
| `service_zone` | `national` | national plates, or a free trade zone (اروند، کیش، قشم…) — see §10 |
| `det_conf` | 0.35 | plate-detector confidence — lower finds more/distant plates, more false boxes |
| `ocr_conf` | 0.45 | mean character probability from the CRNN — lower reads blurrier plates, more char errors |
| `min_plate_px` | 40 | ignore plates narrower than this (distant cars) |
| `max_plates` | 6 | plates processed per frame |
| `use_fallback` | on | run the secondary detector when the primary finds nothing (trucks/night) |
| `dedupe_s` | 45 | don't log the same plate from the same camera twice within N seconds |
| `save_frames` | on | store the full annotated frame for the detail page |
| `frame_width` | 1280 | stored frame width (disk usage) |
| `gate_*` | off | relay barrier for whitelisted plates — see §8.7 |
| `notify_*`, `alarm_*` | on | white/black list alerts and the alarm — see §8.7 |

```
GET  /api/settings          -> values + defaults + spec (min/max/label/help)
PUT  /api/settings          -> partial update, validated and applied live
POST /api/settings/reset    -> restore defaults
```

A camera can still override the detection threshold: `conf: 0` (default) follows the global setting,
any value above 0 pins that camera. Engine call sites take the same numbers as keyword arguments
(`engine.process_frame(frame, det_conf=..., ocr_conf=..., min_plate_px=..., use_fallback=...)`), so the
CLI can override them per run too.

## 8. Tuning

| Env var | Default | Meaning |
| --- | --- | --- |
| `ALPR_DET_CONF` | `0.35` | *initial* detector threshold (the settings page overrides it at runtime) |
| `ALPR_OCR_CONF` | `0.45` | *initial* OCR threshold (ditto) |
| `ALPR_DEDUPE_S` | `45` | *initial* duplicate cooldown (ditto) |
| `ALPR_API_KEY` | *(empty)* | a machine client's `X-API-Key`, accepted alongside user logins |
| `ALPR_JWT_SECRET` | random key in `data/jwt.key` | signs the login tokens (set it to keep sessions across containers) |
| `ALPR_TOKEN_TTL` | `43200` | how long a normal login lasts, in seconds |
| `ALPR_REMEMBER_TTL` | `2592000` | how long «مرا به خاطر بسپار» lasts (30 days) |
| `ALPR_MIN_PASSWORD` | `8` | minimum password length |
| `ALPR_DB` / `ALPR_SNAPSHOTS` | `data/alpr.db`, `data/snapshots` | storage paths |
| `ALPR_MODELS` | `./models` | model directory |
| `ALPR_MODEL_ZIP` | uupload `models.zip` bundle | URL used by `fetch_models.py --with-zip` |
| `ALPR_FETCH_ZIP` | `0` | `1` makes `run.sh` / `run.ps1` fetch that bundle |
| `ALPR_LABEL_FONT` | `./fonts/Vazirmatn-Bold.ttf` | font used for Persian overlay text |
| `ALPR_DEV` | `1` | `0` turns the whole `/dev` console off |
| `ALPR_DEV_PASSWORD` | *(built-in)* | replaces the hard-coded `/dev` password |
| `ALPR_DEV_TTL` | `28800` | how long a `/dev` session lasts, in seconds |

Per camera: `fps_limit` (2–4 is plenty for gates; raise for fast highway traffic) and `conf`.

Practical notes: plate width below ~60 px is where accuracy falls off — aim to frame the plate so it is
at least 80–100 px wide in the video. Slight downward tilt (10–20°) is fine; heavy motion blur at night
is the main failure mode.

---

## 8.6 People on the white / black list

لیست سفید/سیاه is a list of **people**, not just plates. One «+ افزودن فرد» button opens a form with
نام, نام خانوادگی, شماره پلاک (the same 2-digit + letter + rest picker as the report screen), نوع خودرو,
وضعیت (مجاز / غیرمجاز) and an optional note.

Wherever that plate appears the person is shown next to it: the «شخص» column in تاریخچه تردد, a tag on the
plate detail page (`علی رضایی — سواری`), and the live feed events. The stored fields are `first_name`,
`family`, `vehicle` on `watchlist`; `name` is still written as the full name so older rows and callers keep
working. `GET /api/detections` and `/api/frames` attach a `person` object per row (only for listed plates),
and camera workers put the same object on the WebSocket event.

## 8.7 Gate control and white/black list alerts — گیت و اعلان

A whitelisted plate can open a boom barrier, and every white/black list hit can ring a bell (and, for the
blacklist, an alarm). Both are off/on per setting, so the recognition engine keeps working with no gate
hardware attached.

```
camera worker ──▶ detection stored ──▶ notify.on_detection()
                                          ├─▶ relay.open_gate()  (whitelist only, own worker thread)
                                          ├─▶ notifications table + {"type":"notify"} on /api/ws
                                          └─▶ alarm.mp3 (browser now, server speaker optionally)
```

**The relay.** `backend/nrc_device.py` talks to an NRC network relay using the `nrcpy` client
(<https://github.com/Rebox98/nrcpy>): login, then a `%RCT<relay>:<ms>` pulse that closes the relay for
`relay_pulse_ms`. `nrcpy` has no dependencies, so a protocol-compatible copy ships in the same file and is
used when the package is not installed — `GET /api/gate/status` reports which one is in use (`client`).
The socket gets a timeout, and every pulse runs on one worker thread (`backend/relay.py`): a controller
that is switched off can never stall a camera thread, and two cars arriving together cannot interleave
logins on a socket that serves one session at a time.

| Setting | Default | Meaning |
| --- | --- | --- |
| `gate_enabled` | off | open the gate for whitelisted plates |
| `relay_ip` / `relay_port` | `192.168.1.200` / `23` | controller address (telnet port) |
| `relay_user` / `relay_pass` | `admin` / *(empty)* | controller login |
| `relay_number` | 1 | which relay the barrier is wired to |
| `relay_pulse_ms` | 300 | how long the relay stays closed |
| `gate_cooldown_s` | 10 | no second pulse for the same plate inside this window |
| `notify_whitelist` / `notify_blacklist` | on | show the hit in the bell |
| `alarm_enabled` | on | ring the alarm for blacklisted plates |
| `alarm_local` | off | also play it on the **server's** speakers |
| `alarm_file` | `assets/alarm.mp3` | the sound that is played |

```
GET  /api/gate/status    -> relay config + opens/fails/last error (admin)
POST /api/gate/test      -> pulse the relay now, report what the controller said (admin)
POST /api/gate/open      -> manual open from the UI (admin)
GET  /api/notifications  -> the alert feed + unread counter (any signed-in user)
POST /api/notifications/seen | /clear
POST /api/notify/test    -> fake white/black alert: shows the toast, rings the alarm
GET  /api/alarm.mp3      -> the sound itself (the session rides in ?auth=)
```

Failures are never silent: a pulse that cannot reach the controller logs the reason, appears as a red
«گیت باز نشد» toast in every open dashboard, and is shown on the settings page (`تست رله`, last error).

**In the UI** the bell in the header counts unread alerts and opens the feed (plate, person, camera, time,
`گیت باز شد` / `آژیر` tags, click through to the detection). Alerts also arrive as toasts — green for the
whitelist, red for the blacklist — and the blacklist plays `alarm.mp3` (six seconds, muting per browser via
«خاموش کردن صدا»). Browsers block audio until the first click, so the panel offers «برای پخش آژیر کلیک
کنید» when that happens. Alerts are stored in SQLite (`notifications`, newest 2000 kept) and are handled by
any signed-in user, including operators.

> An alarm with the blacklist bell switched off still records the alert: an alarm that leaves no trace in
the panel is worse than no alarm at all.

## 8.8 Developer mode — `/dev`

`http://<host>:8088/dev` is a console that works on the SQLite file **directly**: browse any table, add /
edit / duplicate / delete a row, run raw SQL, clear a table, `VACUUM`, download and restore a backup. It
is separate from the user sign-in on purpose:

* it opens with its own password (one hard-coded value, `gun.gun0914` by default) — a normal admin login is
  not accepted there, and a dev token is not accepted anywhere else;
* a successful login mints a short-lived token (`ALPR_DEV_TTL`, 8 h) kept in `sessionStorage`; it dies with
  the tab;
* six wrong passwords per ten minutes from one address are refused (HTTP 429);
* the page sits outside the app shell and outside the sidebar, so it is never one mis-click away from the
  dashboard.

```
POST /api/dev/login {password}  -> {token, expires_in}
GET  /api/dev/session | /info | /tables
GET  /api/dev/table/{table}?limit&offset      POST /api/dev/table/{table}
PATCH /api/dev/table/{table}/{rowid}          DELETE /api/dev/table/{table}/{rowid}
POST /api/dev/table/{table}/{rowid}/duplicate  -> copy, new rowid
POST /api/dev/sql {sql} | /clear {table} | /vacuum
GET  /api/dev/backup?with_detections=1        POST /api/dev/restore?mode=merge|replace
```

تکثیر (duplicate) copies a row without its integer primary key. When a UNIQUE column blocks the copy
— a plate already on the watchlist, an existing settings key — the API answers 400 with the reason and
the console opens the editor with those values, so the collision can be fixed before saving.

Every route except `/login` needs the dev token in `X-Dev-Token`; table and column names are checked
against `sqlite_master` before they reach a statement, so the only thing that can be injected is SQL you
type into the SQL tab yourself. A NOT NULL or UNIQUE violation comes back as a readable 400 instead of a
stack trace.

> **The password is in the source, so anyone who can read this repository knows it.** Before exposing a
gate machine to a network, either set `ALPR_DEV_PASSWORD` (the built-in value then stops working) or
turn the console off completely with `ALPR_DEV=0`. Changing the password needs a restart; the settings
page reports which of the two is in use.

## 9. Tests

```bash
python tests/smoke.py        # parser + province/usage tables + engine accuracy/latency on real samples
python tests/gate_notify.py  # gate + alerts against a fake NRC controller on a local socket
python tests/dev_mode.py     # /dev console: password, token isolation, CRUD, SQL, vacuum, backup
```

The suite also covers the switchers and the reference data: model catalog + detector catalog, the
`chars_v26` class list (39 entries, digits, yeh, ZWNJ heh), and `plate_data.json` (31 provinces, 90
codes, sub-region + plate-type lookups). Optional items skip cleanly when their file is absent.

Sample frames used for verification live in `samples/img-test/` (models + samples both from the
`Dibachain/Platrix` release).

---

## 10. Project layout

```
alpr-persian/
├── engine/          detection, enhancement, readers (CRNN + character detector), plate format,
│                    province_data (plate_data.json), free zones, pipeline,
│                    ort_providers (TensorRT/CUDA/CPU), safe_io (ASCII snapshots)
├── backend/         FastAPI app, SQLite layer, camera workers, grabber, event bus,
│                    relay (gate worker), nrc_device (NRC relay client), notify (alerts + alarm),
│                    devtools (/dev console: direct SQL, CRUD, vacuum, backup)
├── frontend/        React + Vite dashboard (RTL Persian), alert bell in components/Notifications.jsx,
│                    /dev console in pages/Dev.jsx
├── models/          ONNX weights (downloaded) + chars_v26.labels.json + plate_data.json
├── data/            alpr.db, snapshots/, demo_gate.mp4
├── assets/          alarm.mp3 (served at /api/alarm.mp3)
├── samples/         reference frames
├── scripts/         fetch_models.py, fetch_hezar.py, trt_build.py
├── tests/           smoke.py, gate_notify.py
├── cli.py           batch image/video/stream CLI
├── Dockerfile, docker-compose.yml, docker-compose.gpu.yml, run.sh, requirements.txt
```

## 11. Free trade-zone plates (مناطق آزاد — e.g. Arvand)

Free-zone plates keep the **national layout** — two digits, a middle letter, three digits, and a
two-digit zone code — but the code belongs to the zone, and the plate is printed on **two lines**
(Persian digits above, the same serial in Latin digits below) with the zone code in a box, on a
square-ish plate. A real Arvand plate reads `۷۷ ب ۵۹۳` with box `۳۳` → `77ب59333`, and the CRNN
sometimes returns it without the letter (`7759333`); both shapes are accepted.

**Two-line reading.** A whole-plate read of a two-line plate interleaves the lines and inserts a stray
letter where it confused a glyph (`7759333` → `77ع59333`) or drops a digit. So the engine reads the
crop once, and when that read is not a legal layout (or a zone is selected) it cuts the crop in half
and reads each line on its own, keeping the best decode: a clean 5-digit serial + zone code wins over
the whole-crop read. The strips overlap by 10 % so a character sitting on the cut survives, and the
plate's own black border is trimmed first — `plate_det_model` keeps one border pixel that `plate_yolo`
drops, and the CRNN reads that edge as a `1` (`17759333` / `77593331`) — so the result no longer
depends on which detector cropped the plate. This is automatic, no setting; the crop only has to be
two-line shaped (aspect ≤ 3.4, a national strip is ~4.5:1). On the sample below both detectors give
exactly `7759333` with `chars_v26`. With the default Platrix CRNN the same 100 px-wide thumbnail
loses one digit on the top line itself (`77د9333`), so a clean read needs either a sharper frame or
**تنظیمات → مدل خواندن حروف (OCR) = CharsV26**.
Arvand (اروند) uses the published codes:

| Code | Type |
| --- | --- |
| ۳۳ | شخصی ۱ |
| ۳۴ | عمومی |
| ۳۵ | دولتی |
| ۳۶ | شخصی ۲ |
| ۳۷ | گذر موقت |

So `4567336` = serial `45673` + Arvand code `36` → «منطقه آزاد اروند · شخصی ۲», and
`77ب59333` = `77 · ب · 593 · 33` → «منطقه آزاد اروند · شخصی ۱».

Because codes 33–37 also belong to national regions (تهران/خوزستان/آذربایجان…), the system never guesses:
set **تنظیمات → منطقه سرویس** to the zone you operate in (`arvand`, `kish`, `qeshm`, `maku`, `aras`,
`anzali`, `chabahar`). Only then are letter-less reads accepted, and they are tagged
`plate_type=freezone` with the zone name instead of a province. With `national` (the default) a read
without a letter stays **incomplete** and is dropped, exactly as before — so national accuracy is
unchanged. The code table is data in `engine/free_zones.py`; edit it if your zone's numbering differs.

A free-zone read is filed under the **real province and city of the zone** — `province` and `area`
behave exactly like a national plate (so «استان» filters and the dashboard ranking work), while the
zone name stays on the plate itself (`plate_display`, `zone_name`). Arvand → **خوزستان / اهواز**;
Kish·Qeshm → هرمزگان, Maku → آذربایجان غربی, Aras → اردبیل, Anzali → گیلان, Chabahar → سیستان و
بلوچستان. Edit `province`/`city` per zone in `engine/free_zones.py`.

The **vehicle column** carries the zone's short name for these plates («اروند», «کیش», …) instead of
car/bus/truck, so a free-zone plate is recognisable at a glance. A plate read as that zone **always**
files under its province/city: once a zone is selected, a letter-less serial of 5–7 characters is
that zone's plate even when its two-digit code is outside the published table (`4567399` → اروند ·
خوزستان/اهواز · usage نامشخص) or the code did not read at all (`45673`). National-layout reads
(`14ق34214`) keep their own province and get no zone tag.

**No setting needed.** A read with no letter can never be a national plate, so a 5–7 character
letter-less read whose two-digit code a free zone publishes (Arvand 33–37, Kish 21/71/72, Qeshm
25/73, …) is filed as that zone's plate — province, city and «اروند» tag included — while
**منطقه سرویس** is still `national`. On the Arvand photo from the news («اولین ماشین پلاک اروند ترخیص
شد») the test page used to show `2316336 · خراسان رضوی · نامشخص · ناقص`; it now shows `2316336 ·
اروند · خوزستان / اهواز · شخصی ۲`. Turn it off with **تنظیمات → تشخیص خودکار پلاک مناطق آزاد**
(`ALPR_ZONE_AUTO=0`, `--no-auto-zone`). A national plate is never rewritten: its strip is ~4.5:1 and
is not cut in half, so its letter and province stay exactly as read.
Other zones' temporary-import codes (Kish 21, Qeshm 25, Maku 47, Aras 58, Anzali 69, Chabahar 81) come
from the RAHVAR directive and are included.

## 11b. The PDF export (why it is written by hand)

`/api/detections/pdf` renders A4 pages with Pillow and then assembles the PDF itself instead of
letting Pillow write it:

* **Memory.** Pillow's writer needs every page at once. One page is 1240×1754 RGB (~6.5 MB), so a
  5000-row history (167 pages) took 1.6 GB and ended in `MemoryError` — the export answered a bare
  `500`. Pages are now built one at a time and written immediately: peak RSS ~160 MB, 100 pages of
  3000 rows in ~4 s.
* **Size.** Each page is embedded as a JPEG (quality 80) rather than a flate-compressed raw bitmap.
* **No libraqm, no crash.** `draw.text(direction=...)` needs libraqm; without it every page raised
  `direction requires libraqm`. The shaper is detected once: raqm, else `arabic_reshaper` + `bidi`,
  else plain text — an unshaped report instead of an error.
* **Errors are visible.** A failing export logs its traceback and answers
  `{"detail": "ساخت PDF ناموفق بود: <Exception>: <message>"}`.

`/api/system` reports `build.commit`, `build.pdf_report` (`2` = this writer) and `build.pdf_shaper`,
so you can tell whether the instance you are looking at is the one you just updated.

## 12. Snapshot filenames (why they are ASCII)

Files used to be named with the plate itself, e.g. `..._42د61613_1.jpg`. OpenCV's `cv2.imwrite()`
opens the destination with a narrow (non-UTF-8) path on Windows, so the write silently failed and the
dashboard showed a **404** for every snapshot while the row still existed in the database. Fixed by:

* `engine/safe_io.py::safe_filename()` — plate characters are transliterated to ASCII
  (`14ق34214` → `14GH34214`), so paths are portable;
* `imwrite_safe()` — encodes to JPEG in memory and writes through a binary handle, never through
  OpenCV's path handling;
* `resolve_snapshot()` — legacy rows with Persian filenames still resolve, so old databases keep working.

## 12b. Users and sign-in

Every page except the login screen needs a signed-in user. **First run** opens «راه‌اندازی
اولیه» and asks for the administrator (username, name, password ≥ 8); that form disappears the
moment an account exists, so nobody can make themselves an admin later.

* **Roles** — `admin` (مدیر) manages users, cameras, settings and backups; `operator` (اپراتور)
  sees **داشبورد، پایش زنده، گالری و تاریخچه تردد** and nothing that configures the site: the other
  pages are not in the menu, typing their address falls back to the dashboard, and the matching API
  calls answer `403` (settings, users, lists, the image test, backups, starting/stopping cameras).
  The last remaining admin cannot be demoted, deleted or deactivated.
* **Passwords** are stored as `scrypt$n$r$p$salt$hash` (`hashlib.scrypt`, n=2¹⁴) — no plaintext, no
  third-party dependency, so the box stays installable offline.
* **Sessions** are HS256 JWTs (`backend/auth.py`, written by hand with `hmac`) kept in the browser's
  `localStorage` and sent as `Authorization: Bearer`. URLs the browser opens itself (snapshots, CSV,
  PDF, backup) and the WebSocket handshake carry the same session as `?auth=` because they cannot
  set a header. Every token embeds `users.token_ver`: changing a password or deactivating a user
  bumps it and kills every session already handed out.
* `ALPR_JWT_SECRET` (or `data/jwt.key`) signs the tokens; without it a restart logs everybody out.
* **«مرا به خاطر بسپار»** on the login form asks for a longer token: 30 days
  (`ALPR_REMEMBER_TTL`) instead of `ALPR_TOKEN_TTL` (12 h). Only the expiry changes — the token is
  still bound to `token_ver`, so a password change or a deactivation ends it on every device.
* Ten failed logins for one username inside five minutes answer `429` instead of guessing.

Machine clients can keep using the older `X-API-Key: $ALPR_API_KEY` header instead of a login; it is
accepted as an admin for the API only.

## 13. Limitations & attribution

* Plate layouts modelled: national (`DD L DDD RR`) and free-zone (same layout, zone code, or
  letter-less `DDDDD RR`, read line by line on two-line plates). Motorcycle, temporary-export and
  old-style five-digit plates are not modelled.
* Heavy rain/snow, plates <50 px wide and severely motion-blurred night frames will be missed rather than
  misread — the confidence gates are there to avoid false positives.
* Region-code → province mapping follows public regional numbering lists; a few codes were reassigned
  between neighbouring provinces after 2010 splits (32/42/74/78), so tweak
  `engine/plate_format.py::REGION_PROVINCE` to match your local reality.
* Models: `Dibachain/Platrix` on Hugging Face (see the model card for its licence and dataset terms).
  Pipeline, backend and UI here are original code. Font: Vazirmatn (SIL OFL).
