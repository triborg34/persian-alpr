# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec — SELF-CONTAINED build (no Python install needed).

    python -m PyInstaller windows/persian_alpr_fat.spec --noconfirm --clean
    (or simply:  windows\\build_exe_fat.bat)

Result: ``dist\\Persian-ALPR\\`` — a folder with

    Persian-ALPR.exe          the launcher window
    _internal\\                python3xx.dll, stdlib, tkinter, onnxruntime, opencv,
                              fastapi/uvicorn, the built dashboard AND models\\

Copy that folder anywhere (USB stick, gate PC) and double-click the exe. No
Python on the machine, no pip, no internet, no .venv: uvicorn runs *inside* the
exe process (the launcher detects this build and skips the venv path).

Data stays outside the bundle: ``<folder>\\data\\alpr.db`` + ``data\\snapshots``,
so replacing the program folder never loses the database. ``models\\`` may also
be put next to the exe to override the bundled weights.

Nothing here builds a .venv — that is what persian_alpr_launcher.spec (thin,
12 MB) is for.
"""
import os

from PyInstaller.utils.hooks import collect_submodules

HERE = os.path.dirname(os.path.abspath(SPEC))          # ...\windows
ROOT = os.path.dirname(HERE)                           # project root

ICON = os.path.join(HERE, "alpr.ico")
icon = ICON if os.path.isfile(ICON) else None


def tree(src: str, dest: str, skip=()):
    """(src, dest) pairs PyInstaller understands, skipping heavy subfolders."""
    out = []
    for name in os.listdir(src):
        if name in skip:
            continue
        p = os.path.join(src, name)
        # a directory keeps its name under dest/, a file goes into dest/
        out.append((p, os.path.join(dest, name) if os.path.isdir(p) else dest))
    return out


hiddenimports = (
    collect_submodules("backend")
    + collect_submodules("engine")
    + collect_submodules("uvicorn")
    + collect_submodules("arabic_reshaper")
    + [
        "bidi", "bidi.algorithm", "bidi.mirror", "bidi.wrapper",
        "fastapi", "starlette", "pydantic", "multipart", "python_multipart",
        "onnxruntime", "cv2", "numpy", "PIL", "PIL.Image", "psutil",
        "nrcpy", "nrcpy.protocol", "socket",               # NRC gate relay client
        "uvicorn.logging", "uvicorn.loops", "uvicorn.loops.auto",
        "uvicorn.protocols", "uvicorn.protocols.http", "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets", "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan", "uvicorn.lifespan.on", "websockets", "httptools",
    ]
)

datas = []
datas += tree(os.path.join(ROOT, "frontend", "dist"), "frontend/dist")
datas += tree(os.path.join(ROOT, "models"), "models", skip=("hezar",))   # torch-only
datas += tree(os.path.join(ROOT, "fonts"), "fonts")
datas += tree(os.path.join(ROOT, "assets"), "assets")

excludes = [
    "torch", "torchvision", "transformers", "hezar",
    "matplotlib", "scipy", "pandas", "notebook", "IPython", "pytest",
    "setuptools", "pip", "wheel", "pydoc_data", "lib2to3", "test",
]

a = Analysis(
    [os.path.join(HERE, "alpr_launcher.py")],
    pathex=[ROOT],
    binaries=[],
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
    name="Persian-ALPR",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,                  # GUI only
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
    name="Persian-ALPR",
)
