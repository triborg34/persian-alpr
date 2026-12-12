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
| 8 | User-supplied models | `chars_best_v26` character reader (class map reverse-engineered + verified), second selectable plate detector, `plate_data.json` province/sub-region/plate-type data |
| 9 | Small/distant/fast plates | native-resolution refine pass, vehicle gate (YOLOv8n COCO), plate tracker with confidence-ranked voting |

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
| OCR alt | `chars_best_v26.onnx` (character detector) | onnxruntime | **9/10** valid, ~340 ms/frame |
| plate detector alt | `plate_det_model.onnx` (YOLO11n) | onnxruntime | tighter boxes on small plates |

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

## 8b. Round 8 — user-supplied models (character detector + second detector)

Two foreign ONNX models were dropped into `models/` and made first-class, selectable at runtime.

| Item | Detail |
|---|---|
| `chars_best_v26.onnx` | YOLO character **detector** (300 queries × `x1,y1,x2,y2,score,class`), 39 classes; class map recovered by aligning its output against Platrix ground truth on the 10 reference frames, then completed by the owner's `names` table |
| class map evidence | digits 0-9 verified by exact 8/8 position alignment on 5 frames; letters `د=18`, `س=20`, `ص=22`, `ق=27`, `ه=32`, `ی=38` pinned the same way |
| preprocessing (measured) | letterbox on the **plate crop** = 10/10 at 416 px / ~62 ms; stretched crop = 3-4/10; whole frame = 4/10 at ~340 ms — the first version of this reader used the frame and had to be rebuilt |
| `plate_det_model.onnx` | Ultralytics YOLO11n, 1 class, same `(1,5,N)` contract as `plate_yolo.onnx` → registered as detector `yolo11_plate` |
| `plate_data.json` | 31 provinces, 90 region codes, per-code letter lists, 12 plate types with badge colours → `engine/province_data.py`; `decode_full()` now attaches `area`, `plate_type_id`, `plate_bg`, `plate_fg` |
| switching | new setting `det_model` next to `ocr_model`; `set_det_model()` swaps the detector live; `/api/models` returns both catalogs |
| accuracy | Platrix 10/10 (~145 ms/frame) · `chars_v26` **10/10** (~270 ms/frame) · both lose sample-03 when the YOLO11 detector supplies the box (that detector misses the 160 px plate) |
| tests | +23 assertions (catalogs, class list, letterbox geometry, 10/10 read of the reference set); 85 total, green |

## 8d. Round 10 — per-camera region of interest

A camera can be restricted to a polygon; only plates inside it are read and stored.

| Piece | Detail |
|---|---|
| `engine/region.py` | normalised (0..1) polygons: validation (3-64 points, clamped, degenerate rejected), shoelace area, point-in-polygon, box test (centre, else 5/8 sampled points), `dim_outside` for preview feedback |
| pipeline | region filters plate boxes before reading, filters vehicles before the gate looks inside them, and re-checks after refine; `process_frame(region=...)` |
| storage | `cameras.region` TEXT (JSON) via the MIGRATIONS map; CRUD honours it |
| API | `region` on create/update (400 on an invalid polygon), `DELETE /api/cameras/{id}/region`, parsed list in `GET /api/cameras` |
| UI | `RegionEditor` draws the polygon over a still frame; region column in the camera table; live preview dims outside the region |
| CLI | `--region "0.1,0.2 0.6,0.2 0.6,0.9"` |

Verified with three cameras on the same video, 16 s each:

| camera | region | frames processed | plates read |
|---|---|---|---|
| all-frame | none | 95 | 10 |
| empty-roi | strip with no plate | 115 | **0** |
| gate-lane | polygon around the plates | 33 | 9 |

So the ROI suppresses work rather than the frames: the empty-region camera kept processing frames and
reported nothing, while the lane camera kept recording.

## 8f. Round 12 — people, not plates

| Piece | Detail |
|---|---|
| watchlist schema | `first_name`, `family`, `vehicle` columns (MIGRATIONS); `name` still written as the full name for compatibility |
| add flow | one «+ افزودن فرد» button -> modal: نام، نام خانوادگی، پلاک (character picker), نوع خودرو (datalist), وضعیت مجاز/غیرمجاز، توضیح |
| everywhere | `person` object attached to `/api/detections`, `/api/frames`, the detection detail and the WebSocket event; shown as a «شخص» column, a detail tag (`علی رضایی — سواری`) and a live-feed tag |

Verified by driving the real page over CDP: clicked «افزودن فرد», the modal exposed exactly those six
fields, filling 84 + د + 95343 and saving produced the row `۸۴د۹۵۳۴۳ | علی | رضایی | سواری`, the toast read
«علی رضایی ثبت شد — اصفهان / شاهین‌شهر و میمه», and the report row plus the detail tag then showed the
person. API payload confirmed: `person: {first_name: علی, family: رضایی, vehicle: سواری, list_type: whitelist}`.

## 8g. Round 13 — OpenVINO EP (2.1x on the same CPU)

The engine always went through `engine/ort_providers.py`, so adding Intel's OpenVINO EP is a chain entry,
not an engine change: `auto` is now **TensorRT -> CUDA -> OpenVINO -> CPU**. `pip install
onnxruntime-openvino` replaces the `onnxruntime` wheel (same `onnxruntime` module, so never both) and the
EP compiles the existing ONNX graphs — no re-export, no PyTorch, no model conversion.

| provider | median | min | p95 | throughput |
|---|---|---|---|---|
| CPU EP | 133–140 ms | 110 ms | 213–223 ms | 7.2–7.5 fps |
| OpenVINO EP (`ALPR_OV_DEVICE=CPU`) | **64 ms** | 61 ms | 117 ms | **15.6 fps** |

10 reference frames, 4 vCPU, one process per provider (`scripts/bench_providers.py`). Reads are identical
and `tests/smoke.py` passes on both. EP 1.23.0 measured 62 ms / 16.0 fps on the same host, so
`requirements-openvino.txt` ships a `>=1.20,<2` range (1.20.0 has no Python 3.13 wheel) instead of a pin.

* **Bug found while wiring it up:** `make_session()` built `provider_options` by *filtering out* the empty
  CPU dict, so the list was shorter than `providers` and ORT raised on every TRT/CUDA box — the failure
  was swallowed by the `except` branch, so a GPU machine has been silently running on CPU. Options are now
  built one-per-provider, and the fallback prints which EP failed and why.
* **Measured, not assumed, for the knobs:** `num_of_threads=4` = no change at 4 vCPU; `num_streams=2`
  = 117 ms (worse); `disable_dynamic_shapes` = 64.0 vs 64.3 ms (noise) even though `plate_yolo.onnx` and
  `ocr_crnn.onnx` carry symbolic `batch/height/width/anchors`.
* `GET /api/health` → `compute` now reports `openvino` and `openvino_device`, and `scripts/check_gpu.py`
  shows the EP, its device and the graph cache.

## 9. Known limitations

## 8c. Round 9 — the hard frames (small, distant, fast)

Three stages, each measured before being kept.

| Stage | Where | Result on the 10 reference frames |
|---|---|---|
| refine (native-res second pass under `refine_below_px`) | `pipeline._refine` | 10/10, 148 → 228 ms |
| vehicle gate (YOLOv8n COCO car/bus/truck, plate searched inside the vehicle crop) | `engine/vehicle_gate.py` | 10/10 at 395 ms **with** `gate_fallback`; **6/10** without it (a missed car means a lost plate) |
| tracker + voting (one track per plate per camera) | `engine/tracker.py` | last frame of a 2-sharp/3-blurred pass: **4/10 → 10/10** voted (gate on or off) |

What the measurements changed:

* **Vote by confidence x sharpness.** Counting votes was worst (4/10): once a car blurs, every later
  frame repeats the same wrong string, so the majority is the degraded read. Confidence alone reached
  9/10 - blur can make the reader *more* sure of a wrong glyph (`س` as `ص`, 0.98 against 0.91).
  Weighting the OCR confidence by the crop's Laplacian variance reached 10/10 (blur 907 vs sharp 5322).
* **`gate_fallback` defaults to on.** Without it the gate becomes a filter and cascade recall bites.
* **Rejected: car-first *instead of* plate-first at low resolution.** Downscaled-frame tests gave no gain
  and lost frames (platrix 9/10 -> 7/10; 2x2 tiling 9/10 -> 6/10). Cropping cannot create pixels the
  capture never had - only preserve ones the detector's 640 input was throwing away.
* **Overlapping vehicles double-report a plate**, so plate boxes get NMS after the gate.

New settings: `vehicle_gate`, `veh_conf`, `gate_fallback`, `refine`, `refine_below_px`, `use_tracker`,
`vote_min` (detection group). New CLI flags: `--vehicle-gate`, `--veh-conf`, `--no-refine`, `--no-track`.
Detections now carry `track_id`, `votes`, `vehicle` and `refined`.

The richer decode is also **persisted**: five new `detections` columns (`area`, `vehicle`, `votes`,
`track_id`, `plate_color`) added through the existing `MIGRATIONS` map, written by the camera worker and
shown in the history table (city column) and the plate detail page (city, vehicle, vote count). Before
this, `plate_data.json` output was computed and thrown away at the database boundary.

* Motorcycle, temporary-export and old five-digit plates are not modelled; free-zone support is
  code-table driven (`engine/free_zones.py`) and assumes you select the zone in Settings.
* Plates narrower than ~40 px, heavy night motion blur and severe weather are rejected by the
  confidence gates rather than misread.
* TensorRT path is implemented and cache-aware but unverified on this CPU-only host (no GPU present).

## 10. Next steps

1. Send 3–5 more real Arvand frames; benchmark Platrix vs Hezar on them and pin the default model/`ocr_conf`.
2. Enable a GPU host: `pip install onnxruntime-gpu && python scripts/trt_build.py` then `ALPR_PROVIDER=tensorrt`.
3. Retention policy for the gate: `python scripts/prune_data.py --days 30 --vacuum` on a cron.

## PDF export and backups

**PDF** (`GET /api/detections/pdf`, button «خروجی PDF» on the history page) renders the filtered
table into A4 pages with Pillow: one image per page, saved as a multi-page PDF at 150 dpi. Persian
text goes through libraqm, the same shaper the overlay label uses, so «الف» stays in the middle of
the number groups. Each plate is drawn as its own small plate: region code with the «ایران» caption
on the left, then the two number groups with the letter between them. The number groups are placed
by hand rather than by bidi — with Arabic-Indic digits next to a single RTL letter, the letter kept
ending up after both groups. Text is not selectable; CSV is there for that.

The header names the filters that produced the report and all dates are Jalali
(`engine/jalali.py`, ported from the same algorithm as `frontend/src/lib/jalali.js`; both were
showing Dey/Bahman dates one day early because they read the leap flag *after* stepping back a
year — fixed in both, and the suite round-trips every day from 1990 to 2030).

**Backup** (`GET /api/backup`, «دریافت بکاپ» on Settings) is one JSON file: settings, cameras with
their region polygons, and the white/black list with the people on it. Reads are opt-in
(`?with_detections=1`) because they grow without bound. Snapshot images are not copied.

**Restore** (`POST /api/backup/restore`) has two modes: `merge` adds what is missing and never
deletes, `replace` empties the tables first. The browser refuses a file whose `format` is not
`persian-alpr-backup` before anything is uploaded, and the UI asks for confirmation before
`replace`. Unknown/invalid payloads return 400 with a Persian reason, and a broken region polygon in
one camera does not abort the rest of the restore.
