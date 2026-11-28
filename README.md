# پلاک‌خوان فارسی — Persian ALPR (Iranian plates) for CCTV

[![ci](https://github.com/triborg34/persian-alpr/actions/workflows/ci.yml/badge.svg)](https://github.com/triborg34/persian-alpr/actions/workflows/ci.yml)
[![licence: MIT](https://img.shields.io/badge/licence-MIT-14b8a6.svg)](#8-limitations--attribution)

![داشبورد](docs/screenshot-dashboard.png)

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
Measured on this build (4 vCPU, no GPU): **35–120 ms per frame**, ~20–28 fps on a 640×480 gate frame.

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
| `GET` | `/api/stats` | totals, hourly histogram, top provinces |
| `GET/POST/DELETE` | `/api/watchlist[/{id}]` | white/black list |
| `WS` | `/api/ws` | live detection events |

Set `ALPR_API_KEY` to require `X-API-Key` on API calls (the dashboard reads it from `VITE_API_KEY`).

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

Manual:

```bash
pip install -r requirements.txt
python scripts/fetch_models.py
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
```

---

## 5. GPU / TensorRT

Everything goes through `engine/ort_providers.py`, so switching to a GPU box needs no code change:

```bash
pip uninstall -y onnxruntime && pip install onnxruntime-gpu   # + CUDA, cuDNN, TensorRT libs
python scripts/trt_build.py                                   # builds & caches TRT engines, prints latency
ALPR_PROVIDER=tensorrt ./run.sh                               # or: ALPR_PROVIDER=auto
```

`auto` (the default) picks TensorRT if the EP is present, else CUDA, else CPU — a broken GPU install
can never take the service down, it just falls back. TensorRT engines are compiled once per model+shape
and cached in `ALPR_TRT_CACHE` (`data/trt-cache`), FP16 by default (`ALPR_TRT_FP16=0` for FP32).
`GET /api/health` reports `compute.sessions`, i.e. exactly which provider each model is running on.

Docker with a GPU: `docker compose -f docker-compose.yml -f docker-compose.gpu.yml up --build`
(needs the NVIDIA driver + nvidia-container-toolkit on the host).

| Env var | Default | Meaning |
| --- | --- | --- |
| `ALPR_PROVIDER` | `auto` | `auto` \| `tensorrt` \| `cuda` \| `cpu` |
| `ALPR_TRT_CACHE` | `data/trt-cache` | engine/plan cache directory |
| `ALPR_TRT_FP16` | `1` | half precision TensorRT engines |
| `ALPR_TRT_WORKSPACE_GB` | `2` | TensorRT builder workspace |
| `ALPR_WARMUP` | `1` | run one dummy frame per model at startup |

## 6. Tuning

| Env var | Default | Meaning |
| --- | --- | --- |
| `ALPR_DET_CONF` | `0.35` | detector confidence threshold |
| `ALPR_OCR_CONF` | `0.45` | minimum mean character probability |
| `ALPR_DEDUPE_S` | `45` | cooldown before the same plate is logged again (per camera) |
| `ALPR_API_KEY` | *(empty)* | require `X-API-Key` on API calls |
| `ALPR_DB` / `ALPR_SNAPSHOTS` | `data/alpr.db`, `data/snapshots` | storage paths |
| `ALPR_MODELS` | `./models` | model directory |
| `ALPR_LABEL_FONT` | `./fonts/Vazirmatn-Bold.ttf` | font used for Persian overlay text |

Per camera: `fps_limit` (2–4 is plenty for gates; raise for fast highway traffic) and `conf`.

Practical notes: plate width below ~60 px is where accuracy falls off — aim to frame the plate so it is
at least 80–100 px wide in the video. Slight downward tilt (10–20°) is fine; heavy motion blur at night
is the main failure mode.

---

## 7. Tests

```bash
python tests/smoke.py     # parser + province/usage tables + engine accuracy/latency on real samples
```

Sample frames used for verification live in `samples/img-test/` (models + samples both from the
`Dibachain/Platrix` release).

---

## 8. Project layout

```
alpr-persian/
├── engine/          detection, enhancement, CRNN reader, plate format, pipeline,
│                    ort_providers (TensorRT/CUDA/CPU), safe_io (ASCII snapshots)
├── backend/         FastAPI app, SQLite layer, camera workers, grabber, event bus
├── frontend/        React + Vite dashboard (RTL Persian)
├── models/          ONNX weights (downloaded)
├── data/            alpr.db, snapshots/, demo_gate.mp4
├── samples/         reference frames
├── scripts/         fetch_models.py, trt_build.py
├── tests/smoke.py
├── cli.py           batch image/video/stream CLI
├── Dockerfile, docker-compose.yml, docker-compose.gpu.yml, run.sh, requirements.txt
```

## 9. Snapshot filenames (why they are ASCII)

Files used to be named with the plate itself, e.g. `..._42د61613_1.jpg`. OpenCV's `cv2.imwrite()`
opens the destination with a narrow (non-UTF-8) path on Windows, so the write silently failed and the
dashboard showed a **404** for every snapshot while the row still existed in the database. Fixed by:

* `engine/safe_io.py::safe_filename()` — plate characters are transliterated to ASCII
  (`14ق34214` → `14GH34214`), so paths are portable;
* `imwrite_safe()` — encodes to JPEG in memory and writes through a binary handle, never through
  OpenCV's path handling;
* `resolve_snapshot()` — legacy rows with Persian filenames still resolve, so old databases keep working.

## 10. Limitations & attribution

* One plate layout (national plates). Motorcycle, temporary-export and old-style plates are not modelled.
* Heavy rain/snow, plates <50 px wide and severely motion-blurred night frames will be missed rather than
  misread — the confidence gates are there to avoid false positives.
* Region-code → province mapping follows public regional numbering lists; a few codes were reassigned
  between neighbouring provinces after 2010 splits (32/42/74/78), so tweak
  `engine/plate_format.py::REGION_PROVINCE` to match your local reality.
* Models: `Dibachain/Platrix` on Hugging Face (see the model card for its licence and dataset terms).
  Pipeline, backend and UI here are original code. Font: Vazirmatn (SIL OFL).
