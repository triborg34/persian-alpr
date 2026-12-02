"""Batch CLI for the Persian ALPR engine.

Examples
--------
python cli.py image  samples/img-test/sample-01.jpg
python cli.py image  shots/            --json out.json
python cli.py video  data/demo_gate.mp4 --stride 5 --csv out.csv
python cli.py stream rtsp://admin:pass@192.168.1.108:554/stream1 --seconds 30
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import sys
import time

import cv2

from engine import ALPREngine, annotate

MODELS = os.environ.get("ALPR_MODELS", os.path.join(os.path.dirname(__file__), "models"))
IMG_EXT = (".jpg", ".jpeg", ".png", ".bmp", ".webp")


def records(dets, source, ms):
    return [
        {
            "source": source,
            "plate": d.plate,
            "display": d.display,
            **{k: d.parsed.get(k) for k in ("part1", "letter", "part2", "region", "province", "area", "usage", "valid")},
            "vehicle": d.vehicle or d.parsed.get("vehicle", ""),
            "det_conf": d.det_conf,
            "ocr_conf": d.ocr_conf,
            "bbox": list(d.bbox),
            "latency_ms": ms,
        }
        for d in dets
    ]


def show(recs, annotate_to=None, frame=None, dets=None):
    for r in recs:
        print(
            f"  {r['plate']}  ({r['display']})"
            f"  | {r['province']} | {r.get('area') or ''} | {r['usage']}"
            f"{' | ' + r['vehicle'] if r.get('vehicle') else ''}"
            f" | det={r['det_conf']:.2f} ocr={r['ocr_conf']:.2f}"
            f" | {'OK' if r['valid'] else 'INCOMPLETE'}"
        )
    if not recs:
        print("  (no plate found)")


def main() -> int:
    ap = argparse.ArgumentParser(description="Persian (Iranian) license plate reader")
    ap.add_argument("mode", choices=["image", "video", "stream"])
    ap.add_argument("source", help="image file/folder, video file, or RTSP/HTTP url")
    ap.add_argument("--conf", type=float, default=float(os.environ.get("ALPR_DET_CONF", 0.35)))
    ap.add_argument("--ocr-conf", type=float, default=float(os.environ.get("ALPR_OCR_CONF", 0.45)))
    ap.add_argument("--stride", type=int, default=5, help="process every Nth video frame")
    ap.add_argument("--seconds", type=float, default=20.0, help="max seconds for stream mode")
    ap.add_argument("--ocr-model", default=os.environ.get("ALPR_OCR_MODEL", ""), help="reader id (see /api/models): platrix, chars_v26, hezar_plate")
    ap.add_argument("--det-model", default=os.environ.get("ALPR_DET_MODEL", ""), help="plate detector id: platrix_yolo8, yolo11_plate")
    ap.add_argument("--zone", default=os.environ.get("ALPR_ZONE", "national"),
                    help="free trade zone whose plates to accept: national (default), "
                         "arvand, kish, qeshm, maku, aras, anzali, chabahar")
    ap.add_argument("--no-auto-zone", action="store_true",
                    help="do not read a letter-less plate as a free-zone plate unless --zone names it "
                         "(ALPR_ZONE_AUTO=0 does the same)")
    ap.add_argument("--vehicle-gate", action="store_true", help="detect cars first, then plates inside them")
    ap.add_argument("--region", default=os.environ.get("ALPR_REGION", ""),
                    help="only read plates inside this region: normalized polygon "
                         "\"0.1,0.2 0.6,0.2 0.6,0.9\" (or JSON), same idea as a camera region")
    ap.add_argument("--veh-conf", type=float, default=float(os.environ.get("ALPR_VEH_CONF", 0.35)))
    ap.add_argument("--no-refine", action="store_true", help="disable the native-resolution second pass")
    ap.add_argument("--no-track", action="store_true", help="disable multi-frame voting (video/stream)")
    ap.add_argument("--json", help="write JSON results here")
    ap.add_argument("--csv", help="write CSV results here")
    ap.add_argument("--save-annotated", help="folder for annotated output")
    args = ap.parse_args()

    from engine.free_zones import ZONE_CHOICES

    if args.zone not in ZONE_CHOICES:
        print(f"unknown --zone {args.zone!r}: choose from {', '.join(ZONE_CHOICES)}", file=sys.stderr)
        return 2
    engine = ALPREngine(MODELS, det_conf=args.conf, ocr_conf=args.ocr_conf)
    if args.ocr_model:
        if not engine.set_ocr_model(args.ocr_model):
            print(f"ocr model {args.ocr_model} is not loadable, keeping {engine.ocr_model}")
    if args.det_model:
        if not engine.set_det_model(args.det_model):
            print(f"detector {args.det_model} is not loadable, keeping {engine.det_model}")
    region_pts = None
    if args.region:
        from engine.region import describe, parse_cli

        region_pts = parse_cli(args.region)
        if region_pts is None:
            print(f"invalid --region {args.region!r}: need >=3 points in 0..1", file=sys.stderr)
            return 2
        print(f"region: {describe(region_pts)}")
    run_kw = dict(
        vehicle_gate=args.vehicle_gate,
        veh_conf=args.veh_conf,
        refine=not args.no_refine,
        region=region_pts,
        freezone=args.zone,
        auto_zone=not args.no_auto_zone and os.environ.get("ALPR_ZONE_AUTO", "1") != "0",
    )
    from engine.tracker import PlateTracker

    tracker = None if args.no_track else PlateTracker()
    out_dir = args.save_annotated
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    all_recs: list[dict] = []

    if args.mode == "image":
        paths = (
            sorted(glob.glob(os.path.join(args.source, "**", "*"), recursive=True))
            if os.path.isdir(args.source)
            else [args.source]
        )
        paths = [p for p in paths if p.lower().endswith(IMG_EXT)]
        for p in paths:
            img = cv2.imread(p)
            if img is None:
                print(f"skip (unreadable): {p}")
                continue
            dets, ms = engine.process_frame(img, **run_kw)
            print(f"{os.path.basename(p)}  ({ms} ms, {len(dets)} plate(s))")
            show(records(dets, p, ms))
            all_recs += records(dets, p, ms)
            if out_dir and dets:
                cv2.imwrite(os.path.join(out_dir, os.path.basename(p)), annotate(img, dets))

    elif args.mode == "video":
        cap = cv2.VideoCapture(args.source)
        if not cap.isOpened():
            print("cannot open video", file=sys.stderr)
            return 1
        seen: dict[str, float] = {}
        i = 0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            i += 1
            if i % max(1, args.stride):
                continue
            dets, ms = engine.process_frame(frame, tracker=tracker, **run_kw)
            for d in dets:
                if not d.parsed.get("valid"):
                    continue
                if d.plate in seen and time.time() - seen[d.plate] < 45:
                    continue
                seen[d.plate] = time.time()
                print(f"frame {i}  ({ms} ms)")
                show(records([d], args.source, ms))
                all_recs += records([d], args.source, ms)
            if out_dir and dets:
                cv2.imwrite(os.path.join(out_dir, f"frame_{i:06d}.jpg"), annotate(frame, dets))
        cap.release()
        print(f"scanned {i} frames, {len(seen)} unique plates")

    else:  # stream
        cap = cv2.VideoCapture(args.source)
        if not cap.isOpened():
            print("cannot open stream", file=sys.stderr)
            return 1
        t0 = time.time()
        seen: dict[str, float] = {}
        while time.time() - t0 < args.seconds:
            ok, frame = cap.read()
            if not ok:
                break
            dets, ms = engine.process_frame(frame, tracker=tracker, **run_kw)
            for d in dets:
                if not d.parsed.get("valid"):
                    continue
                if d.plate in seen and time.time() - seen[d.plate] < 45:
                    continue
                seen[d.plate] = time.time()
                print(f"t={time.time()-t0:.1f}s ({ms} ms)")
                show(records([d], args.source, ms))
                all_recs += records(dets, args.source, ms)
            if out_dir and dets:
                cv2.imwrite(os.path.join(out_dir, "live.jpg"), annotate(frame, dets))
        cap.release()

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(all_recs, f, ensure_ascii=False, indent=2)
        print("wrote", args.json)
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(all_recs[0].keys()) if all_recs else ["source"])
            w.writeheader()
            w.writerows(all_recs)
        print("wrote", args.csv)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
