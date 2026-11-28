# Persian ANPR — project report

Compact record of everything built, measured and fixed.
Repo: `github.com/triborg34/persian-alpr` (private) · 10 commits · 67 tracked files · 6 336 LOC.

---

## 1. What it is

A self-hosted **Iranian (Persian) license-plate recognition system for CCTV**: ONNX/PyTorch engine,
FastAPI + SQLite backend with per-camera RTSP workers, and an RTL Persian React dashboard. Two plate
layouts are decoded — national (`DD L DDD RR`) and free trade zone (same layout with zone codes, or
letter-less `DDDDD RR`) — with province, vehicle class and zone resolved from the plate string.
No cloud calls at runtime; runs air-gapped.

## 2. Rounds of work

| # | Scope | Outcome |
|---|---|---|
| 1 | Research + engine | 12 Iranian-plate repos/checkpoints surveyed; Platrix ONNX (YOLOv8 + CRNN/CTC) chosen; engine validated 35–120 ms/frame CPU |
| 2 | System | FastAPI + SQLite, camera workers, MJPEG preview, WebSocket events, React dashboard (6 pages) |
| 3 | Packaging | Docker (multi-stage), `run.sh`, batch CLI, smoke tests, CI |
| 4 | Publish | private repo `triborg34/persian-alpr`, topics/description, green CI |
| 5 | Fix + detail page | snapshot 404 root-caused and fixed, full-frame capture, `/detection/:id`, compact plate format |
| 6 | Ops features | TensorRT/CUDA path, settings page (thresholds), system panel, gallery, Arvand zone |
| 7 | Models + offline | Hezar CRNN switching, `ی` bug fix, canonical digits, offline fetcher + local-first loading |

## 3. Architecture

| Layer | Files | LOC | Role |
|---|---|---|---|
| `engine/` | 11 | 1 427 | detection, enhancement, OCR readers (ONNX + Hezar), plate/zone decoding, providers, safe IO |
| `backend/` | 7 | 1 720 | FastAPI app, SQLite, camera workers, freshest-frame grabber, settings, sysinfo |
| `frontend/src/` | 14 | 2 450 | React 18 + Vite, RTL Persian, 9 screens, no UI framework |
| `scripts/` | 4 | 400 | model fetchers (ONNX/Hezar), TensorRT builder, data pruner |
| `tests/` | 1 | 200 | 48 assertions (parsing, storage, settings, zones, models, engine) |

Pipeline: `RTSP → FreshestFrame → YOLOv8 plate detector → crop + enhance (CLAHE/unsharp/normalise) →
CRNN+CTC reader → layout/zone decode → SQLite + snapshot + WebSocket → dashboard`.

## 4. Models

| Role | Model | Runtime | Measured |
|---|---|---|---|
| plate detector | `Dibachain/Platrix` `plate_yolo.onnx` + fallback | onnxruntime | mAP@0.5 ≈ 0.99 (published) |
| OCR default | `Dibachain/Platrix` `ocr_crnn.onnx` | onnxruntime | **10/10** valid, ~55 ms/img |
| OCR alt | `hezarai/crnn-fa-license-plate-recognition-v2` | torch+hezar | **10/10** valid, ~85 ms/img |
| OCR alt | `hezarai/crnn-base-fa-v2` | torch+hezar | 0/10 on plates (kept as experiment) |

Reference set: 10 real gate frames (`samples/img-test/`), "valid" = decodes to a legal Iranian layout,
verified against vision-checked ground truth. Switching is live via Settings; local-first loading makes
the PyTorch readers start in ~0.1 s offline.

## 5. Surface

**26 endpoints**: cameras CRUD + start/stop, MJPEG preview, recognize/annotated, detections list +
detail + CSV, frames gallery, stats, system health, settings (thresholds/zone/model), models catalog,
watchlist, WebSocket.

**9 screens**: داشبورد (stats + system panel + latest frames) · پایش زنده · گالری قاب کامل · تاریخچه
تردد · دوربینها · لیست سفید/سیاه · آزمایش تصویر · تنظیمات · جزئیات پلاک (`/detection/:id`).

**Runtime config**: `ALPR_PROVIDER` (tensorrt/cuda/cpu), `ALPR_OFFLINE`, `ALPR_DEDUPE_S`,
`ALPR_TRT_CACHE`, plus live-editable thresholds `det_conf`, `ocr_conf`, `min_plate_px`, `max_plates`,
`use_fallback`, `dedupe_s`, `save_frames`, `frame_width`, `service_zone`, `ocr_model`.

## 6. Bugs found and fixed

| Bug | Root cause | Fix |
|---|---|---|
| Every plate containing `ی` unreadable | allowed-character regex held Arabic yeh U+064A, stripped Persian yeh U+06CC | rebuilt from explicit code points + aliases → 10/10 both models |
| All snapshots **404** | Persian plate names in filename; `cv2.imwrite` fails silently on Windows | ASCII transliterated names + `imencode` + binary write + legacy resolver |
| Model switch lagged one frame | reader swapped lazily inside `process_frame` | apply on settings write, report engine state |
| Same plate stored two ways | Hezar emits ۰-۹, Platrix 0-9 | canonical Latin-digit strings; one-off migration of rows + watchlist |
| Plate glyphs reordered in UI | RTL bidi reordering of digits+letter runs | `direction:ltr; unicode-bidi:isolate-override` (verified by DOM geometry) |
| CPU always 0 %; service CPU always 0 % | `psutil.cpu_percent()` first-sample and fresh `Process` object | cpu_times deltas + cached process handle |
| Live RTSP lagged seconds | OpenCV internal buffering | `FreshestFrame` reader (always-newest, paced files, rewind on EOF) |
| Free-zone plate mis-modelled | assumed no middle letter | corrected from a real Arvand photo: national layout, zone code 33–37 |
| Work deleted by a merge | unrelated `init` root commit merged over `main` | restored on top of the merge (no force-push) |
| `DetectionDetail.jsx` overwritten | my own patch script clobbered the file | rewritten + per-page export guard |

## 7. Verification

* `python tests/smoke.py` — 48 assertions, green (parsing, zones, storage, settings, models, engine).
* `pyflakes` clean across `engine/`, `backend/`, `scripts/`, `tests/`, `cli.py`.
* Every screen screenshotted and reviewed with a vision model; console/network errors: none.
* CI (`.github/workflows/ci.yml`): install → fetch weights → smoke tests, green on every push.
* Live checks: camera worker 20k+ frames, ~1 000 detections, snapshots + full frames on disk, blacklist
  hits flagged, MJPEG preview, WebSocket events, CSV export, offline model switch with network disabled.

## 8. Compactness pass (this round)

| Item | Before | After |
|---|---|---|
| Working tree (no `node_modules`) | 210 MB | 196 MB |
| Dev scratch (`tools/dev/*`, caches, `__pycache__`, screenshots) | present | removed |
| Dead imports | 7 | 0 |
| Runtime data | unbounded | `scripts/prune_data.py` (retention + orphan sweep + VACUUM) |
| Tracked source | — | 6 336 LOC / 0.45 MB |

Weights (107 MB) and runtime data (86 MB) stay out of git: `.gitignore` covers `models/*.onnx`,
`models/hezar/`, `data/alpr.db*`, `data/snapshots/`.

## 9. Known limitations

* Motorcycle, temporary-export and old five-digit plates are not modelled; free-zone support is
  code-table driven (`engine/free_zones.py`) and assumes you select the zone in Settings.
* Plates narrower than ~40 px, heavy night motion blur and severe weather are rejected by the
  confidence gates rather than misread.
* TensorRT path is implemented and cache-aware but unverified on this CPU-only host (no GPU present).

## 10. Next steps

1. Send 3–5 more real Arvand frames; benchmark Platrix vs Hezar on them and pin the default model/`ocr_conf`.
2. Enable a GPU host: `pip install onnxruntime-gpu && python scripts/trt_build.py` then `ALPR_PROVIDER=tensorrt`.
3. Retention policy for the gate: `python scripts/prune_data.py --days 30 --vacuum` on a cron.
