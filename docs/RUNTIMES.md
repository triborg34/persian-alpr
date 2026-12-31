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

The zip carries both `.pt` files (and Ultralytics OpenVINO IR exports next to them):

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
[alpr] torch detector models/plate_det_model.pt on cuda:0
[alpr] torch chars reader models/chars_best_v26.pt on cuda:0
[alpr] runtime -> provider=auto, torch_device=cuda (detector ['torch:cuda:0'], reader ['torch:cuda:0'])
```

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

Both write `data/runtime.json`:

```json
{ "ort_provider": "cuda", "torch_device": "cuda" }
```

* The launcher (**ONNX** and **Torch** lists next to the port) writes it when you
  press Start or Save settings, and passes `ALPR_PROVIDER` / `ALPR_TORCH_DEVICE`
  to the server it starts.
* The dashboard writes it whenever you save either setting.

Precedence, highest first:

1. the dashboard setting, when it is not `auto` (SQLite, applied live)
2. `ALPR_PROVIDER` / `ALPR_TORCH_DEVICE` (server `--provider` / `--torch-device`, launcher)
3. `data/runtime.json`
4. `auto`

So a choice made in the dashboard wins until you set it back to `auto`; while it
is `auto` the launcher (or the command line) decides. The effective state is
always visible in `/api/health` → `compute.ort_provider` / `compute.torch_device`.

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
