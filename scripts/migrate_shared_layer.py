#!/usr/bin/env python3
"""Build a shared research.db from per-workspace copies (offline tool).

Safety rails:
- Default is --dry-run: prints row counts per shared kind, writes nothing.
- Writing requires --apply AND --confirm-shared-layer, plus an explicit
  --backup-dir; every source DB is copied there first (never modified).
- Only allowlisted public kinds are copied (see shared_layer.py). Private
  kinds (investment plans, research cards, valuations, portfolio research)
  are never read into the shared file.
- Sources are opened mode=ro. This script never deletes workspace rows;
  reclaiming space is a separate, later, reviewed step.

Example (dry-run):
  python scripts/migrate_shared_layer.py \
      --source /var/lib/stock/data/research.db \
      --source /var/lib/stock/members/<id>/data/research.db \
      --shared /var/lib/stock/shared/research.db
"""
from __future__ import annotations

import argparse
import shutil
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from quant_news_monitor.shared_layer import SHARED_INPUT_KINDS  # noqa: E402

COLS = "kind,identity,version,observed_at,published_at,payload,sha256"


def counts(path: Path) -> dict[str, int]:
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        return {kind: db.execute(
            "SELECT COUNT(*) FROM input_versions WHERE kind=?",
            (kind,)).fetchone()[0] for kind in sorted(SHARED_INPUT_KINDS)}
    finally:
        db.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", action="append", required=True, type=Path)
    ap.add_argument("--shared", required=True, type=Path)
    ap.add_argument("--apply", action="store_true",
                    help="actually write (default: dry-run)")
    ap.add_argument("--confirm-shared-layer", action="store_true")
    ap.add_argument("--backup-dir", type=Path)
    args = ap.parse_args()

    for src in args.source:
        if not src.is_file():
            print(f"source missing: {src}", file=sys.stderr)
            return 2
        print(src, counts(src))
    if not args.apply:
        print("dry-run only; nothing written")
        return 0
    if not args.confirm_shared_layer or not args.backup_dir:
        print("--apply requires --confirm-shared-layer and --backup-dir",
              file=sys.stderr)
        return 2
    args.backup_dir.mkdir(parents=True, exist_ok=True)
    for src in args.source:
        dest = args.backup_dir / (src.parent.parent.name + "-research.db")
        shutil.copy2(src, dest)
        print("backed up", src, "->", dest)
    args.shared.parent.mkdir(parents=True, exist_ok=True)
    dst = sqlite3.connect(args.shared)
    try:
        dst.executescript(
            "CREATE TABLE IF NOT EXISTS input_versions ("
            " id INTEGER PRIMARY KEY, kind TEXT NOT NULL,"
            " identity TEXT NOT NULL, version INTEGER NOT NULL,"
            " observed_at TEXT NOT NULL, published_at TEXT,"
            " payload TEXT NOT NULL, sha256 TEXT NOT NULL,"
            " UNIQUE(kind,identity,version));"
            "CREATE INDEX IF NOT EXISTS input_identity"
            " ON input_versions(kind,identity,id DESC);")
        inserted = 0
        for src in args.source:
            db = sqlite3.connect(src.resolve().as_uri() + "?mode=ro",
                                 uri=True)
            try:
                for kind in sorted(SHARED_INPUT_KINDS):
                    rows = db.execute(
                        f"SELECT {COLS} FROM input_versions WHERE kind=? "
                        "ORDER BY id", (kind,))
                    for row in rows:
                        cur = dst.execute(
                            f"INSERT OR IGNORE INTO input_versions({COLS}) "
                            "VALUES(?,?,?,?,?,?,?)", row)
                        inserted += cur.rowcount
            finally:
                db.close()
        dst.commit()
        print(f"shared rows inserted: {inserted} -> {args.shared}")
    finally:
        dst.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
