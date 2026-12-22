# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec — graphical launcher for Persian ALPR (Windows exe).

Build (on a machine that has PyInstaller, i.e. with internet):

    python -m pip install pyinstaller arabic-reshaper python-bidi
    python -m PyInstaller windows\\alpr_launcher.spec --noconfirm --clean

Result: ``dist\\Persian-ALPR-Launcher.exe`` — one file, no console window,
roughly 12 MB.

What the exe is (and is not)
----------------------------
It is only the *launcher*: pick a port, press Start, uvicorn comes up, the
dashboard opens. It creates ``.venv`` from the local ``wheels\\`` folder and runs
the server with that interpreter, so the ONNX Runtime / OpenCV stack is **not**
frozen into the exe (a frozen onnxruntime + opencv build is 300 MB of grief and
still cannot install itself).

Put the exe in the project folder, next to ``backend\\``, ``engine\\``, ``models\\``,
``wheels\\`` and ``frontend\\dist\\``. Everything it reads is relative to the exe's
own folder, so the folder can be copied anywhere or moved to another PC.

Icon (optional): drop a 256x256 ``windows\\alpr.ico`` next to this spec and it is
used automatically.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(SPEC))          # ...\windows
ROOT = os.path.dirname(HERE)                           # project root

ICON = os.path.join(HERE, "alpr.ico")
icon = ICON if os.path.isfile(ICON) else None

# RTL shaping for the Tk GUI. Optional at runtime (the launcher falls back to a
# plain reversal), but bundling them is what makes the Persian text come out
# right even when .venv does not exist yet.
hiddenimports = ["arabic_reshaper", "arabic_reshaper.letters", "arabic_reshaper.ligatures",
                 "bidi", "bidi.algorithm", "bidi.mirror", "bidi.wrapper"]

# Everything the *server* needs must stay out: it is installed into .venv.
excludes = [
    "numpy", "cv2", "PIL", "pillow", "onnxruntime", "torch", "torchvision",
    "fastapi", "uvicorn", "starlette", "pydantic", "pydantic_core", "httptools",
    "websockets", "watchfiles", "psutil", "huggingface_hub", "requests",
    "multipart", "nrcpy", "sympy", "matplotlib", "scipy", "pandas",
    "setuptools", "pip", "pytest", "IPython", "notebook",
]

a = Analysis(
    [os.path.join(HERE, "alpr_launcher.py")],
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
    name="Persian-ALPR-Launcher",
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
