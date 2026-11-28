"""Download the Hezar (PyTorch) OCR models into ./models/hezar for offline use.

    python scripts/fetch_hezar.py                 # all Hezar models in the catalog
    python scripts/fetch_hezar.py --only hezar_plate
    python scripts/fetch_hezar.py --check         # verify what is already local
    python scripts/fetch_hezar.py --verify        # load each model with the network OFF

After a successful run the readers load straight from `models/hezar/<id>` and never
touch the network — you can run the whole system air-gapped (also set
ALPR_OFFLINE=1 so the UI refuses to offer models that are not local).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DEST_ROOT = os.path.join(ROOT, "models", "hezar")

# files that actually matter for inference; keeps the local copy small
ALLOW = [
    "*config*.yaml",
    "*config*.json",
    "*.pt",
    "*.safetensors",
    "*.bin",
    "preprocessor/*",
    "tokenizer/*",
    "vocab.json",
    "special_tokens_map.json",
    "*.txt",
    "README.md",
]


def catalog() -> list[dict]:
    from engine.model_registry import catalog as cat

    return [m for m in cat() if m["kind"] == "hezar"]


def local_dir(model_id: str) -> str:
    return os.path.join(DEST_ROOT, model_id)


def is_local(model_id: str) -> bool:
    d = local_dir(model_id)
    if not os.path.isdir(d):
        return False
    files = os.listdir(d)
    has_weights = any(f in files for f in ("model.pt", "model.safetensors", "pytorch_model.bin"))
    has_config = "model_config.yaml" in files or "config.yaml" in files or "config.json" in files
    return bool(has_weights and has_config)


def fetch(model_id: str, repo: str, revision: str | None) -> bool:
    try:
        from huggingface_hub import snapshot_download
    except ImportError:
        print("  ! huggingface_hub is not installed:  pip install huggingface_hub", file=sys.stderr)
        return False

    dest = local_dir(model_id)
    os.makedirs(dest, exist_ok=True)
    print(f"  downloading {repo} -> {os.path.relpath(dest, ROOT)}")
    t0 = time.time()
    try:
        snapshot_download(
            repo_id=repo,
            revision=revision,
            local_dir=dest,
            allow_patterns=ALLOW,
            ignore_patterns=["*.msgpack", "*.h5", "*.onnx", "*.bin.index.json"],
        )
    except Exception as exc:
        print(f"  ! failed: {exc}", file=sys.stderr)
        return False

    files = sorted(os.listdir(dest))
    size_mb = sum(os.path.getsize(os.path.join(dest, f)) for f in files if os.path.isfile(os.path.join(dest, f))) / 1e6
    manifest = {
        "model_id": model_id,
        "repo": repo,
        "revision": revision,
        "files": files,
        "size_mb": round(size_mb, 1),
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    with open(os.path.join(dest, "hezar_manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f"  ok: {size_mb:.1f} MB, {len(files)} files, {time.time() - t0:.1f}s")
    return True


def verify(model_id: str) -> bool:
    """Load the local copy with the network disabled — proves it runs offline."""
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["ALPR_OFFLINE"] = "1"
    try:
        from hezar.models import Model
    except ImportError:
        print("  ! hezar/torch not installed — skipping load test", file=sys.stderr)
        return True
    try:
        t0 = time.time()
        m = Model.load(local_dir(model_id), load_locally=True)
        print(f"  offline load ok ({time.time() - t0:.1f}s, {type(m).__name__})")
        return True
    except Exception as exc:
        print(f"  ! offline load failed: {str(exc)[:200]}", file=sys.stderr)
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description="fetch Hezar OCR models for offline use")
    ap.add_argument("--only", action="append", help="model id (repeatable): hezar_plate / hezar_base")
    ap.add_argument("--check", action="store_true", help="only report what is already local")
    ap.add_argument("--verify", action="store_true", help="try loading each model with the network off")
    ap.add_argument("--revision", default=None, help="pin a hub revision (tag or commit sha)")
    args = ap.parse_args()

    items = catalog()
    if args.only:
        items = [m for m in items if m["id"] in set(args.only)]
        if not items:
            print(f"unknown model id(s): {args.only}", file=sys.stderr)
            return 2

    if args.check:
        print(f"hezar models in {os.path.relpath(DEST_ROOT, ROOT)}:")
        for m in items:
            mark = "local" if is_local(m["id"]) else "missing"
            print(f"  {m['id']:<12} {mark:<8} {m['repo']}")
        return 0

    print(f"target: {os.path.relpath(DEST_ROOT, ROOT)}")
    failed = []
    for m in items:
        print(f"\n[{m['id']}]")
        if is_local(m["id"]) and not args.verify:
            print("  already present, skipping (use --verify to test it)")
        elif not fetch(m["id"], m["repo"], args.revision):
            failed.append(m["id"])
            continue
        if args.verify and is_local(m["id"]) and not verify(m["id"]):
            failed.append(m["id"])

    print()
    if failed:
        print(f"failed: {failed}", file=sys.stderr)
        return 1
    print("done — the dashboard can now select these models offline (ALPR_OFFLINE=1 to be strict).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
