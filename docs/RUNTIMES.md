# Model format and device — `.pt` / `.onnx` / OpenVINO, CUDA / CPU

Two settings decide where the models run, in the dashboard **تنظیمات → تشخیص و
خواندن** and in the launcher window:

| Setting | Values | Applies to |
| --- | --- | --- |
| **مدل تشخیص** / **مدل خواندن** (`det_model` / `ocr_model`) | an `.onnx` or a `.pt` entry | which weights, and therefore which runtime |
| **پردازنده مدل‌های ONNX** (`ort_provider`) | `auto` `cpu` `cuda` `openvino` | the ONNX Runtime execution provider (ONNX models) |
| **دستگاه مدل‌های PyTorch** (`torch_device`) | `auto` `cuda` `cpu` | the device for the `.pt` models |

The matrix:

| Model file | Provider setting | Result |
| --- | --- | --- |
| `.pt` | — | torch on `torch_device` → `cuda:0` if torch sees a GPU, else `cpu` |
| `.pt` | `torch_device = cpu` | torch on the CPU |
| `*_openvino_model/` folder | — | OpenVINO runtime via Ultralytics on `intel:cpu` / `intel:gpu` / `intel:npu` (`ALPR_OV_DEVICE`) |
| `.onnx` | `ort_provider = auto` | CUDA when available, else OpenVINO if installed, else CPU |
| `.onnx` | `ort_provider = cpu` | CPU |
| `.onnx` | `ort_provider = openvino` | OpenVINO EP (needs `requirements-openvino.txt`) |
| `.onnx` | `ort_provider = cuda` | CUDA EP (needs `onnxruntime-gpu`) |

Ask for `cuda` on a machine that has no GPU and the engine prints why and stays on
CPU — it never takes the service down.

## 1. The `.pt` models (PyTorch)

```bash
pip install -r requirements-torch.txt          # ultralytics (+ torch)
# NVIDIA GPU: install the CUDA torch build first, e.g.
#   pip install torch --index-url https://download.pytorch.org/whl/cu124
```

Get the weights — one command downloads them into `models/`:

```bash
python scripts/fetch_models.py --with-pt
# from ALPR_PT_ZIP (default https://s41.uupload.ir/files/amnafarinan/temp/ptmodel.zip)
# other link:  python scripts/fetch_models.py --with-pt --pt-zip-url <url>
```

The zip carries both `.pt` files **and** the Ultralytics OpenVINO IR exports next to
them (`chars_best_v26_openvino_model/`, `plate_det_model_openvino_model/`,
`yolov8n_openvino_model/`):

```
models/plate_det_model.pt      the plate detector      (Settings → مدل تشخیص → YOLO11n — پلاک، PyTorch (.pt))
models/chars_best_v26.pt       the character detector   (Settings → مدل خواندن → CharsV26 — PyTorch (.pt))
models/chars_v26.labels.json   the labels both CharsV26 readers use
```

Then pick the `.pt` entry in the two model lists and choose the device
(`cuda` or `cpu`). Changing either applies **live** — the engine rebuilds the
sessions and keeps the working model if the new one cannot load.

The catalog marks these entries unavailable with the reason when something is
missing, e.g. `ultralytics/torch نصب نیست` or `فایل plate_det_model.pt در models/
نیست`.

Reading the truth back:

```bash
curl http://127.0.0.1:8088/api/health
# compute.detector / compute.reader -> ["torch:cuda:0"]  or  ["CUDAExecutionProvider"] / ["CPUExecutionProvider"]
```

and in the log:

```
[alpr] detector plate_det_model.pt on cuda:0 (torch)
[alpr] chars reader chars_best_v26.pt on cuda:0 (torch)
[alpr] runtime -> provider=auto, torch_device=cuda (detector ['torch:cuda:0'], reader ['torch:cuda:0'])
```

### OpenVINO IR folders (Ultralytics export)

The same zip also carries `chars_best_v26_openvino_model/`,
`plate_det_model_openvino_model/` and `yolov8n_openvino_model/`. Ultralytics runs
those folders directly (its `YOLO("..._openvino_model")` path), so they appear as
two more catalog entries:

* Settings → مدل تشخیص → **YOLO11n — پلاک، OpenVINO IR (ultralytics)**
* Settings → مدل خواندن → **CharsV26 — کاراکتر، OpenVINO IR (ultralytics)**

They need `ultralytics` + the `openvino` package (both in `requirements-torch.txt`,
no torch GPU needed for inference on the Intel box). The device for these follows
`ALPR_OV_DEVICE` — `CPU` (default), `GPU`, `GPU.0`, `NPU` → `intel:cpu` /
`intel:gpu` / `intel:npu`. `/api/health` reports them as `openvino:cpu` etc.:

```
[alpr] detector plate_det_model_openvino_model on intel:cpu (openvino IR)
[alpr] chars reader chars_best_v26_openvino_model on intel:cpu (openvino IR)
```

**Selecting OpenVINO anywhere switches to these files.** When the runtime resolves
to `openvino` — the launcher's **ONNX** list = `openvino`, `--provider openvino`,
or the dashboard `ort_provider = openvino` — and an ONNX model is selected in
Settings, the engine swaps in the OpenVINO IR twins (`yolo11_plate_ov`,
`chars_v26_ov`) as long as the folders and `ultralytics` + `openvino` are
installed:

```
[alpr] provider=openvino -> models yolo11_plate_ov / chars_v26_ov
```

If the folders are not there it simply stays on the ONNX model with the OpenVINO
EP. Models you picked explicitly (`.pt`, `chars_v26`, …) are never swapped. Switch
the provider back to `auto`/`cpu`/`cuda` and the dashboard's own model choice
applies again.

## 2. The ONNX models (ONNX Runtime)

ONNX models run on ONNX Runtime; `ort_provider` picks the execution provider:

* `auto` — CUDA → OpenVINO → CPU (whichever is available).
* `cpu` — plain CPU EP.
* `cuda` — needs the GPU wheel in the same environment:
  `pip uninstall -y onnxruntime onnxruntime-gpu` then
  `pip install "onnxruntime-gpu[cuda,cudnn]"`.
* `openvino` — needs `onnxruntime-openvino` instead of `onnxruntime`:
  `pip uninstall -y onnxruntime` then `pip install -r requirements-openvino.txt`.

Both wheels provide the same `onnxruntime` module, so only one of them may be
installed (see [WINDOWS.md](WINDOWS.md) §2 and §2b for the CUDA/cuDNN details).

## 3. Launcher window ↔ dashboard: the same values

The launcher picks the runtime and (optionally) the models:

| Control | Values |
| --- | --- |
| **Runtime** | `auto (dashboard)` · `onnx - cpu` · `onnx - cuda` · `openvino - IR` · `torch - .pt` |
| **Torch device** | `auto` · `cuda` · `cpu` |
| **Detector** / **Reader** | `auto (runtime default)` or any catalog model |

What a runtime writes (into the dashboard settings):

| Runtime | `ort_provider` | `det_model` / `ocr_model` if left on auto |
| --- | --- | --- |
| `auto (dashboard)` | `auto` | unchanged |
| `onnx - cpu` | `cpu` | `platrix_yolo8` / `platrix` |
| `onnx - cuda` | `cuda` | `platrix_yolo8` / `platrix` |
| `openvino - IR` | `openvino` | `yolo11_plate_ov` / `chars_v26_ov` |
| `torch - .pt` | `auto` | `yolo11_plate_pt` / `chars_v26_pt` |

Mechanics:

* On **Start**, the launcher writes the four keys to `data/runtime.json` and passes
  `ALPR_PROVIDER` / `ALPR_TORCH_DEVICE` to the server it starts.
* The server adopts them into the settings store (SQLite) on start — the dashboard
  shows exactly what was launched, and it survives restarts.
* The launcher reads the current settings back from `data/alpr.db` when it opens,
  so a change made in the dashboard shows up in the launcher next time.
* The dashboard writes the same four keys to `data/runtime.json` on save.

Precedence for the provider/device (highest first): the dashboard setting when it
is not `auto` → `ALPR_PROVIDER` / `ALPR_TORCH_DEVICE` → `data/runtime.json` →
`auto`. The effective state is visible in `/api/health` → `compute.ort_provider`,
`compute.torch_device`, `compute.det_model`, `compute.ocr_model`.

## 4. In the packaged exe

`build_windows.bat` asks which optional runtimes to ship (ONNX Runtime is always
included) and installs/uninstalls the wheels in `.venv` accordingly:

| Menu choice | Frozen into the exe |
| --- | --- |
| 1 ONNX only | onnxruntime (CPU) |
| 2 ONNX + Torch | + torch (CPU or cu124, it asks) + ultralytics → `.pt` models work |
| 3 ONNX + OpenVINO | onnxruntime-openvino instead of the plain wheel → `ort_provider=openvino` |
| 4 both | everything (largest) |

`build_windows.bat 1|2|3|4` skips the menu. PyTorch makes the folder several GB
bigger; without it the `.pt` entries stay unavailable in the exe. The CUDA
provider for ONNX models (`onnxruntime-gpu[cuda,cudnn]`) is still installed by
hand in `.venv` before the build - see [EXE_WINDOWS.md](EXE_WINDOWS.md) §3.

The `.pt` weights themselves are read from `models\` next to the exe, like the
ONNX ones, so they can be swapped without a rebuild.
