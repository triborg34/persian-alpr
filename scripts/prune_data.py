"""Keep the runtime data directory bounded: prune old snapshots + detections.

    python scripts/prune_data.py --days 30 --dry-run
    python scripts/prune_data.py --days 30          # delete rows + files
    python scripts/prune_data.py --orphans           # only unreferenced files

A busy gate camera writes ~1 image per vehicle, so the snapshots folder grows
forever otherwise. Pruning keeps the database and disk compact without touching
anything newer than the cutoff.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from backend import db  # noqa: E402


def human(n: int) -> str:
    return f"{n / 1e6:.1f} MB" if n > 1e6 else f"{n / 1e3:.0f} KB"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30, help="keep this many days (default 30)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--orphans", action="store_true", help="only delete files no row references")
    ap.add_argument("--vacuum", action="store_true", help="VACUUM the database afterwards")
    args = ap.parse_args()

    cutoff = (datetime.now() - timedelta(days=args.days)).isoformat(timespec="seconds")
    total_files = 0
    freed = 0

    if not args.orphans:
        old = db.rows(
            "SELECT id, snapshot, frame_snapshot FROM detections WHERE ts < ?", (cutoff,)
        )
        print(f"rows older than {cutoff}: {len(old)}")
        for r in old:
            for f in (r["snapshot"], r["frame_snapshot"]):
                if not f:
                    continue
                path = os.path.join(db.SNAPSHOT_DIR, f)
                if os.path.isfile(path):
                    size = os.path.getsize(path)
                    if not args.dry_run:
                        os.remove(path)
                    total_files += 1
                    freed += size
        if not args.dry_run and old:
            db.connect().executemany("DELETE FROM detections WHERE id=?", [(r["id"],) for r in old])
            db.connect().commit()

    # files on disk that no row points at (failed writes, deleted rows, old runs)
    referenced = {
        f
        for row in db.rows("SELECT snapshot, frame_snapshot FROM detections")
        for f in (row["snapshot"], row["frame_snapshot"])
        if f
    }
    if os.path.isdir(db.SNAPSHOT_DIR):
        for name in os.listdir(db.SNAPSHOT_DIR):
            if name in referenced:
                continue
            path = os.path.join(db.SNAPSHOT_DIR, name)
            if os.path.isfile(path):
                size = os.path.getsize(path)
                if not args.dry_run:
                    os.remove(path)
                total_files += 1
                freed += size

    if args.vacuum and not args.dry_run:
        conn = db.connect()
        conn.execute("VACUUM")
        conn.commit()
        print("database vacuumed")

    verb = "would delete" if args.dry_run else "deleted"
    print(f"{verb} {total_files} files ({human(freed)})"
          + (f", rows before {cutoff[:10]}" if not args.orphans else ", orphan files only"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
