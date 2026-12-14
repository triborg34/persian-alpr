"""Measure end-to-end latency per execution provider on this machine.

    python scripts/bench_providers.py                          # auto-detect candidates
    python scripts/bench_providers.py --providers cpu,openvino  # pin the list
    python scripts/bench_providers.py --frames 12 --json out.json

It runs the real pipeline (`ALPREngine.process_frame`) on the reference frames in
`samples/img-test/`, once per provider, and prints min/median/p95 plus the speed-up
against the plain CPU EP. Each session reports the provider it actually got, so a
silent fallback to CPU shows up as "cpu" instead of looking like a fast "openvino".
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

os.environ.setdefault("ALPR_OV_CACHE", os.path.join(ROOT, "data", "ov-cache"))


def candidates() -> list[str]:
    """Providers worth measuring on this box, in the order they are tried."""
    import onnxruntime as ort

    avail = set(ort.get_available_providers())
    out = ["cpu"]
    if "OpenVINOExecutionProvider" in avail:
        out.append("openvino")
    if "CUDAExecutionProvider" in avail:
        out.append("cuda")
    # if "TensorrtExecutionProvider" in avail:
    #     out.append("tensorrt")
    return out


def frames(limit: int) -> list:
    import cv2

    paths = sorted(glob.glob(os.path.join(ROOT, "samples", "img-test", "*.jpg")))
    if not paths:
        raise SystemExit("no reference frames in samples/img-test/ — nothing to measure")
    imgs = [cv2.imread(p) for p in paths]
    imgs = [i for i in imgs if i is not None]
    return imgs[:limit] if limit else imgs


def run_one(provider: str, imgs: list, warmup: int, model_dir: str) -> dict:
    from engine import ort_providers
    from engine.pipeline import ALPREngine

    os.environ["ALPR_PROVIDER"] = provider
    ort_providers._cached.clear()  # rebuild every session under the new chain

    t0 = time.perf_counter()
    eng = ALPREngine(model_dir)
    load_ms = (time.perf_counter() - t0) * 1000.0

    samples = []
    for i in range(warmup):
        eng.process_frame(imgs[i % len(imgs)])
    for i in range(len(imgs)):
        _, ms = eng.process_frame(imgs[i])
        samples.append(float(ms))

    actual = ort_providers.active_providers()
    used = sorted({p for ps in actual["sessions"].values() for p in ps})
    return {
        "provider": provider,
        "used": used,
        "load_ms": round(load_ms, 1),
        "frames": len(samples),
        "min_ms": round(min(samples), 1),
        "median_ms": round(statistics.median(samples), 1),
        "mean_ms": round(statistics.fmean(samples), 1),
        "p95_ms": round(sorted(samples)[max(0, int(0.95 * len(samples)) - 1)], 1),
        "fps": round(1000.0 / statistics.median(samples), 2),
    }


def measure_in_subprocess(provider: str, n_frames: int, warmup: int, model_dir: str) -> dict:
    """One provider per process: ORT/OpenVINO keep process-wide thread pools, so
    measuring two providers in one interpreter makes the first one look slow."""
    import subprocess

    cmd = [
        sys.executable, os.path.abspath(__file__),
        "--_single", provider,
        "--frames", str(n_frames),
        "--warmup", str(warmup),
        "--models", model_dir,
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    blob = [l for l in out.stdout.splitlines() if l.startswith("BENCH_JSON ")]
    if not blob:
        raise RuntimeError((out.stderr or out.stdout or "no output").strip()[-300:])
    return json.loads(blob[-1][len("BENCH_JSON "):])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--providers", default="", help="comma list: cpu,openvino,cuda,tensorrt")
    ap.add_argument("--frames", type=int, default=0, help="max reference frames (0 = all)")
    ap.add_argument("--warmup", type=int, default=2)
    ap.add_argument("--models", default=os.path.join(ROOT, "models"))
    ap.add_argument("--json", default="", help="also write the results here")
    ap.add_argument("--in-process", action="store_true",
                    help="measure every provider in one interpreter (faster, less accurate)")
    ap.add_argument("--_single", default="", help=argparse.SUPPRESS)
    args = ap.parse_args()

    todo = [p.strip().lower() for p in args.providers.split(",") if p.strip()] or candidates()
    imgs = frames(args.frames)

    if args._single:  # child mode: one provider, JSON on stdout
        print("BENCH_JSON " + json.dumps(run_one(args._single, imgs, args.warmup, args.models)))
        return 0

    print(f"reference frames : {len(imgs)}  ({os.path.relpath(ROOT)}/samples/img-test)")
    print(f"models           : {args.models}")
    print(f"providers        : {', '.join(todo)}   (one process each)\n")

    rows: list[dict] = []
    for p in todo:
        try:
            if args.in_process:
                r = run_one(p, imgs, args.warmup, args.models)
            else:
                r = measure_in_subprocess(p, len(imgs), args.warmup, args.models)
        except Exception as exc:  # a missing EP must not stop the others
            print(f"{p:<10} FAILED: {str(exc)[:180]}\n")
            continue
        rows.append(r)
        fell_back = p not in ("cpu",) and "CPUExecutionProvider" in r["used"] and len(r["used"]) == 1
        note = "  <- fell back to CPU!" if fell_back else ""
        print(
            f"{p:<10} median {r['median_ms']:>7.1f} ms   min {r['min_ms']:>7.1f}   "
            f"p95 {r['p95_ms']:>7.1f}   {r['fps']:>5.1f} fps   "
            f"load {r['load_ms']:>6.0f} ms   used: {','.join(r['used'])}{note}"
        )

    base = next((r for r in rows if r["provider"] == "cpu"), None)
    if base and len(rows) > 1:
        print("\nspeed-up vs the plain CPU EP")
        for r in rows:
            if r is base:
                continue
            print(
                f"  {r['provider']:<10} {base['median_ms'] / r['median_ms']:>5.2f}x  "
                f"({base['median_ms']:.0f} -> {r['median_ms']:.0f} ms/frame, "
                f"{base['fps']:.1f} -> {r['fps']:.1f} fps)"
            )

    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump({"frames": len(imgs), "results": rows}, fh, indent=2)
        print(f"\nwritten: {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
