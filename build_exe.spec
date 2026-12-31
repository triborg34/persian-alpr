# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec - Persian ALPR server executable (PersianALPR.exe).

    python -m PyInstaller --noconfirm --clean build_exe.spec
    (or simply:  build_windows.bat)

Result: ``dist\\PersianALPR\\``

    PersianALPR.exe      the server: engine + FastAPI + web dashboard
    _internal\\          python, fastapi, uvicorn, onnxruntime, opencv, numpy,
                        pillow, the built dashboard and the ONNX weights

The launcher executable (launcher_exe.spec) is copied into the same folder by
build_windows.bat, and models\\, fonts\\ and assets\\ may also sit next to the exe
to override the bundled copies. ``data\\`` (alpr.db + snapshots) is created next
to the exe on the first start, so replacing the program folder keeps the data.

Nothing is downloaded at runtime: the ONNX weights are bundled.
"""
import os

from PyInstaller.utils.hooks import collect_submodules

HERE = os.path.dirname(os.path.abspath(SPEC))          # ...\persian-alpr (project root)
ROOT = HERE

ICON = os.path.join(HERE, "windows", "alpr.ico")
icon = ICON if os.path.isfile(ICON) else None


def tree(src: str, dest: str, skip=()):
    """(src, dest) data pairs PyInstaller understands, skipping heavy subfolders."""
    out = []
    if not os.path.isdir(src):
        return out
    for name in os.listdir(src):
        if name in skip:
            continue
        path = os.path.join(src, name)
        # a directory keeps its name under dest/, a file goes into dest/
        out.append((path, os.path.join(dest, name) if os.path.isdir(path) else dest))
    return out


def submodules(name: str) -> list:
    """collect_submodules for packages that may not be installed on this machine."""
    try:
        return collect_submodules(name)
    except Exception:                                   # noqa: BLE001
        return []


def _installed(name: str) -> bool:
    import importlib.util

    try:
        return importlib.util.find_spec(name) is not None
    except Exception:                                   # noqa: BLE001
        return False


# Which optional runtimes to freeze. build_windows.bat asks and exports ALPR_SHIP
# ("onnx" | "onnx,torch" | "onnx,openvino" | "onnx,torch,openvino"); running
# PyInstaller by hand auto-detects instead.
#
#   onnx      always: onnxruntime (CPU) or onnxruntime-openvino / onnxruntime-gpu
#             whichever wheel is installed in the build venv is the one frozen
#   torch     .pt models (ultralytics + torch) - makes the folder several GB
#   openvino  the OpenVINO EP; onnxruntime-openvino already replaces onnxruntime
SHIP = os.environ.get("ALPR_SHIP", "").strip().lower()
if SHIP:
    HAS_TORCH = "torch" in SHIP
else:
    HAS_TORCH = _installed("torch") and _installed("ultralytics")

if HAS_TORCH and not (_installed("torch") and _installed("ultralytics")):
    print("[build_exe.spec] WARNING: torch requested but torch/ultralytics is not in .venv "
          "- freezing ONNX only (pip install -r requirements-torch.txt)")
    HAS_TORCH = False


def _ort_providers() -> list:
    try:
        import onnxruntime as ort

        return list(ort.get_available_providers())
    except Exception:                                   # noqa: BLE001
        return []


_ORS = _ort_providers()
print(f"[build_exe.spec] ship: onnxruntime {','.join(_ORS) or '?'}"
      f" | torch: {'yes' if HAS_TORCH else 'no'}"
      f" | openvino EP: {'yes' if any('OpenVINO' in p for p in _ORS) else 'no'}")


def nvidia_dlls() -> list:
    """CUDA/cuDNN DLLs from the nvidia-* wheels, when onnxruntime-gpu[cuda,cudnn] is installed.

    PyInstaller's onnxruntime hook collects onnxruntime\capi\*.dll (the CUDA provider
    itself), but not the cuBLAS/cuDNN runtime that comes from the separate nvidia-*
    packages - without those the CUDA EP is advertised and then fails to start, and
    the session silently lands on CPU.
    """
    out = []
    try:
        import nvidia                                    # namespace package
    except Exception:                                   # noqa: BLE001
        return out
    for base in list(getattr(nvidia, "__path__", []) or []):
        try:
            packages = os.listdir(base)
        except OSError:
            continue
        for package in packages:
            for sub in ("bin", "lib"):
                folder = os.path.join(base, package, sub)
                if not os.path.isdir(folder):
                    continue
                for name in os.listdir(folder):
                    if name.lower().endswith(".dll"):
                        out.append((os.path.join(folder, name), "."))
    if out:
        print(f"[build_exe.spec] bundling {len(out)} CUDA/cuDNN DLLs from the nvidia-* wheels")
    return out


binaries = nvidia_dlls()


# torch / ultralytics / openvino are imported *inside* functions in
# engine/torch_models.py, so the static analyser cannot see them: list them here.
torch_imports = [
    "ultralytics", "ultralytics.models", "ultralytics.nn", "ultralytics.utils",
    "torch", "torch.cuda", "torch.backends", "torch.backends.cudnn",
    "torchvision", "torchvision.ops",
]
if HAS_TORCH and _installed("openvino"):
    torch_imports += ["openvino"]

hiddenimports = (
    submodules("backend")
    + submodules("engine")
    + submodules("uvicorn")
    + submodules("nrcpy")                               # NRC gate relay client (optional)
    + (submodules("ultralytics") if HAS_TORCH else [])  # .pt models (optional)
    + (torch_imports if HAS_TORCH else [])
    + [
        "fastapi", "starlette", "pydantic", "multipart", "python_multipart",
        "onnxruntime", "cv2", "numpy", "PIL", "PIL.Image", "PIL.ImageDraw",
        "PIL.ImageFont", "psutil", "huggingface_hub",
        "uvicorn.logging", "uvicorn.loops", "uvicorn.loops.auto",
        "uvicorn.protocols", "uvicorn.protocols.http", "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets", "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan", "uvicorn.lifespan.on",
        "websockets", "httptools", "watchfiles",
    ]
)

datas = []
if HAS_TORCH:
    # ultralytics ships yaml configs + the settings/defaults it reads at runtime
    try:
        from PyInstaller.utils.hooks import collect_data_files

        datas += collect_data_files("ultralytics")
        print("[build_exe.spec] ultralytics data files collected")
    except Exception as exc:                            # noqa: BLE001
        print(f"[build_exe.spec] WARNING: could not collect ultralytics data files: {exc}")
datas += tree(os.path.join(ROOT, "frontend", "dist"), "frontend/dist")
datas += tree(os.path.join(ROOT, "models"), "models", skip=("hezar", ".cache"))   # torch-only + hf cache
datas += tree(os.path.join(ROOT, "fonts"), "fonts")
datas += tree(os.path.join(ROOT, "assets"), "assets")

excludes = [
    "transformers", "hezar",
    "matplotlib", "scipy", "pandas", "notebook", "IPython", "pytest",
    "setuptools", "pip", "wheel", "pydoc_data", "lib2to3", "test",
    "tkinter", "arabic_reshaper", "bidi",                    # only the launcher uses these
]
if not HAS_TORCH:
    excludes += ["torch", "torchvision", "ultralytics"]
else:
    print("[build_exe.spec] ultralytics/torch found: freezing .pt model support (big exe)")

a = Analysis(
    [os.path.join(ROOT, "server_main.py")],
    pathex=[ROOT],
    binaries=binaries,          # CUDA/cuDNN DLLs when onnxruntime-gpu is in the build venv
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PersianALPR",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,                  # UPX + onefile + antivirus = trouble, skip it
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,               # a server: the launcher captures its stdout
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="PersianALPR",
)
