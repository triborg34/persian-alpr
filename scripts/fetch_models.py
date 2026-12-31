"""Download the ONNX models used by the engine (idempotent)."""
from __future__ import annotations

import os
import sys

FILES = [
    "plate_yolo.onnx",
    "plate_yolo_fallback.onnx",
    "ocr_crnn.onnx",
    "ocr_crnn.labels.json",
    "ocr_cnn.onnx",
    "ocr_cnn.labels.json",
]
REPO = os.environ.get("ALPR_MODEL_REPO", "Dibachain/Platrix")

# Optional second-source models (plate detector + character detector). They are
# not on the Hub: they are served from a plain HTTP directory. Only fetched when
# --with-chars is passed, so an air-gapped install never touches the network.
CHARS_BASE = os.environ.get("ALPR_CHARS_URL", "http://45.74.158.142:8000")
CHARS_FILES = ["plate_det_model.onnx", "chars_best_v26.onnx"]

# Full model bundle as one zip: every ONNX weight, plate_data.json, chars_v26
# labels and the Hezar checkpoints. Used by --with-zip and as a fallback when a
# Hub download fails, so one plain HTTP link can bootstrap an offline install.
ZIP_URL = os.environ.get(
    "ALPR_MODEL_ZIP",
    "https://s50.uupload.ir/files/amnafarinan/temp/models.zip",
)
ZIP_FILES = FILES + [
    "plate_det_model.onnx",
    "chars_best_v26.onnx",
    "chars_v26.labels.json",
    "plate_data.json",
    "yolov8n_vehicles.onnx",
]

# PyTorch (.pt) versions of the detector and the character reader - only needed
# when the engine runs them on torch (Settings -> مدل تشخیص / مدل خواندن -> .pt).
# One more plain HTTP zip; fetched with --with-pt (or ALPR_PT_ZIP to override).
PT_ZIP_URL = os.environ.get(
    "ALPR_PT_ZIP",
    "https://s41.uupload.ir/files/amnafarinan/temp/ptmodel.zip",
)
PT_FILES = [
    "plate_det_model.pt",
    "chars_best_v26.pt",
]
# Only required when --with-hezar is asked for (the zip already carries them).
HEZAR_FILES = [
    os.path.join("hezar", "hezar_plate", "model.pt"),
    os.path.join("hezar", "hezar_base", "model.pt"),
]


def _file_ok(path: str) -> bool:
    """A weight file must be more than a stub; a labels/json file may be tiny."""
    if not os.path.exists(path):
        return False
    size = os.path.getsize(path)
    return size > 1024 if path.endswith((".onnx", ".pt", ".safetensors", ".bin")) else size > 0


def bundle_present(dest: str, with_hezar: bool = False) -> bool:
    """True when every file the zip ships is already on disk."""
    wanted = ZIP_FILES + (HEZAR_FILES if with_hezar else [])
    return all(_file_ok(os.path.join(dest, f)) for f in wanted)


def _locate(dest: str, name: str) -> str | None:
    """The file at ``dest/name``, or one with that basename inside a subfolder.

    Some bundles pack the weights into a folder (``ptmodel/plate_det_model.pt``);
    the engine looks for them at the root of ``models/``, so callers move it there.
    """
    direct = os.path.join(dest, name)
    if os.path.isfile(direct):
        return direct
    base = os.path.basename(name)
    for root, _dirs, files in os.walk(dest):
        if base in files:
            return os.path.join(root, base)
    return None


def _safe_members(zf):
    """Yield (info, relative path) for extractable members, refusing zip-slip."""
    for info in zf.infolist():
        name = info.filename.replace("\\", "/")
        if name.endswith("/"):          # directory entry
            continue
        parts = [p for p in name.split("/") if p not in ("", ".")]
        if (
            not parts
            or any(p == ".." for p in parts)
            or name.startswith("/")
            or ":" in parts[0]           # Windows drive letter
        ):
            print(f"  skipping unsafe path {info.filename}", file=sys.stderr)
            continue
        if ".cache" in parts:           # huggingface cache metadata, not needed
            continue
        yield info, os.path.join(*parts)


def fetch_zip(dest: str, url: str | None = None, with_hezar: bool = False,
              required: list[str] | None = None, label: str = "model bundle") -> int:
    """Download one zip from ``url`` and extract it into ``dest``."""
    import zipfile

    wanted = list(required) if required is not None else (ZIP_FILES + (HEZAR_FILES if with_hezar else []))
    url = (url or ZIP_URL).strip()
    if not url:
        print("no bundle url (ALPR_MODEL_ZIP is empty)", file=sys.stderr)
        return 1
    os.makedirs(dest, exist_ok=True)
    if all(_file_ok(os.path.join(dest, f)) for f in wanted):
        print(f"{label} already present in {dest}")
        return 0

    import urllib.request

    tmp = os.path.join(dest, ".models.zip.part")
    print(f"downloading {label} from {url} …", flush=True)
    tty = sys.stdout.isatty()
    try:
        with urllib.request.urlopen(url, timeout=120) as resp, open(tmp, "wb") as f:
            total = int(resp.headers.get("content-length") or 0)
            done = last = 0
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                # one line per 10 % on a terminal, nothing on a pipe/log
                if total and tty and done * 10 // total != last:
                    last = done * 10 // total
                    print(f"\r  {done / 1e6:.1f}/{total / 1e6:.1f} MB ({100 * done / total:.0f}%)", end="", flush=True)
            if total and tty:
                print()
    except Exception as exc:
        print(f"\n  download failed: {exc}", file=sys.stderr)
        if os.path.exists(tmp):
            os.remove(tmp)
        return 1

    written = kept = 0
    try:
        with zipfile.ZipFile(tmp) as zf:
            bad = zf.testzip()
            if bad:
                print(f"  corrupt zip member: {bad}", file=sys.stderr)
                return 1
            for info, rel in _safe_members(zf):
                out = os.path.join(dest, rel)
                if os.path.exists(out) and os.path.getsize(out) == info.file_size:
                    kept += 1
                    continue
                os.makedirs(os.path.dirname(out) or dest, exist_ok=True)
                with zf.open(info) as src, open(out + ".part", "wb") as dst:
                    while True:
                        chunk = src.read(1 << 20)
                        if not chunk:
                            break
                        dst.write(chunk)
                os.replace(out + ".part", out)
                written += 1
    except zipfile.BadZipFile:
        print("  the download is not a valid zip", file=sys.stderr)
        return 1
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)

    missing = []
    for name in wanted:
        found = _locate(dest, name)
        if found is None:
            missing.append(name)
            continue
        if os.path.dirname(found) != dest:          # nested in a folder: lift it to models/
            os.replace(found, os.path.join(dest, name))
    print(f"{label} extracted into {dest}: {written} written, {kept} already present")
    if missing:
        print(f"  still missing: {', '.join(missing)}", file=sys.stderr)
        return 1
    return 0


def fetch_pt(dest: str, url: str | None = None) -> int:
    """Download the PyTorch (.pt) plate detector + character reader into ``dest``."""
    return fetch_zip(dest, url or PT_ZIP_URL, required=PT_FILES, label="PyTorch .pt models")


def fetch_chars(dest: str) -> int:
    """Download the character detector + plate detector into ``dest``."""
    import urllib.request

    base = CHARS_BASE.rstrip("/")
    for name in CHARS_FILES:
        out = os.path.join(dest, name)
        if os.path.exists(out) and os.path.getsize(out) > 1024:
            print(f"{name} already present")
            continue
        url = f"{base}/{name}"
        print(f"downloading {name} from {base} …")
        try:
            with urllib.request.urlopen(url, timeout=120) as resp, open(out + ".part", "wb") as f:
                while True:
                    chunk = resp.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
            os.replace(out + ".part", out)
        except Exception as exc:
            print(f"  failed: {exc}", file=sys.stderr)
            if os.path.exists(out + ".part"):
                os.remove(out + ".part")
            return 1
    print(f"chars models ready in {dest}")
    return 0


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description="download the models the engine needs")
    ap.add_argument("--with-hezar", action="store_true", help="also fetch the PyTorch/Hezar OCR models")
    ap.add_argument("--with-chars", action="store_true", help="also fetch plate_det_model.onnx + chars_best_v26.onnx (ALPR_CHARS_URL)")
    ap.add_argument("--with-zip", "--zip", dest="with_zip", action="store_true",
                    help="fetch the full model bundle (weights + plate_data + Hezar) from ALPR_MODEL_ZIP")
    ap.add_argument("--zip-url", default=None, help="override ALPR_MODEL_ZIP for this run")
    ap.add_argument("--with-pt", action="store_true",
                    help="also fetch the PyTorch .pt models (plate_det_model.pt, chars_best_v26.pt) from ALPR_PT_ZIP")
    ap.add_argument("--pt-zip-url", default=None, help="override ALPR_PT_ZIP for this run")
    ap.add_argument("--verify", action="store_true", help="load Hezar models with the network off")
    args, _ = ap.parse_known_args()

    dest = os.environ.get("ALPR_MODELS", os.path.join(os.path.dirname(__file__), "..", "models"))
    dest = os.path.abspath(dest)
    os.makedirs(dest, exist_ok=True)

    # The bundle first: it also carries the Hezar checkpoints, so the step below
    # finds them locally and never touches the Hub.
    if args.with_zip:
        rc = fetch_zip(dest, args.zip_url, args.with_hezar)
        if rc != 0:
            return rc

    if args.with_hezar:
        import subprocess

        cmd = [sys.executable, os.path.join(os.path.dirname(__file__), "fetch_hezar.py")]
        if args.verify:
            cmd.append("--verify")
        rc = subprocess.call(cmd)
        if rc != 0:
            return rc

    if args.with_chars:
        rc = fetch_chars(dest)
        if rc != 0:
            return rc

    if args.with_pt:
        rc = fetch_pt(dest, args.pt_zip_url)
        if rc != 0:
            return rc
    missing = [f for f in FILES if not os.path.exists(os.path.join(dest, f))]
    if not missing:
        print(f"models already present in {dest}")
        return 0 if not args.with_hezar else 0
    try:
        from huggingface_hub import hf_hub_download
    except ImportError:
        print("huggingface_hub not installed — falling back to the model bundle", file=sys.stderr)
        return fetch_zip(dest, args.zip_url, args.with_hezar)
    for f in missing:
        print(f"downloading {f} from {REPO} …")
        try:
            hf_hub_download(REPO, f, local_dir=dest)
        except Exception as exc:
            print(f"  Hub download failed: {exc}", file=sys.stderr)
            print("  falling back to the model bundle", file=sys.stderr)
            return fetch_zip(dest, args.zip_url, args.with_hezar)
    print(f"ready: {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
