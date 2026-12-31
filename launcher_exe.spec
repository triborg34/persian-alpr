# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec - Persian ALPR graphical launcher (PersianALPRLauncher.exe).

    python -m PyInstaller --noconfirm --clean launcher_exe.spec
    (or simply:  build_windows.bat)

Result: ``dist\\PersianALPRLauncher.exe`` - one file, no console window, ~10 MB.

What the exe is (and is not)
----------------------------
It is only the *launcher*: pick a port, press Start, the server exe next to it
comes up, the dashboard opens. The engine, onnxruntime, opencv and the web UI
live in ``PersianALPR.exe`` + ``_internal\\`` (build_exe.spec), so they are NOT
frozen into this file. Nothing but tkinter and the standard library goes in.

build_windows.bat copies this exe into ``dist\\PersianALPR\\`` where the server
exe is, so the folder can be copied to any PC as a whole.

Icon (optional): drop a 256x256 ``windows\\alpr.ico`` next to this spec and it is
used automatically.
"""
import os

HERE = os.path.dirname(os.path.abspath(SPEC))          # ...\persian-alpr (project root)
ROOT = HERE

ICON = os.path.join(HERE, "windows", "alpr.ico")
icon = ICON if os.path.isfile(ICON) else None

hiddenimports = ["launcher_core"]

# Everything the *server* needs must stay out: it lives in PersianALPR.exe.
excludes = [
    "numpy", "cv2", "PIL", "pillow", "onnxruntime", "torch", "torchvision",
    "fastapi", "uvicorn", "starlette", "pydantic", "pydantic_core", "httptools",
    "websockets", "watchfiles", "psutil", "huggingface_hub", "requests",
    "multipart", "nrcpy", "sympy", "matplotlib", "scipy", "pandas",
    "setuptools", "pip", "pytest", "IPython", "notebook",
]

a = Analysis(
    [os.path.join(ROOT, "launcher.py")],
    pathex=[ROOT],
    binaries=[],
    datas=[],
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
    a.binaries,
    a.datas,
    [],
    name="PersianALPRLauncher",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,                  # UPX + onefile + antivirus = trouble, skip it
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,              # GUI only: no black window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon,
)
