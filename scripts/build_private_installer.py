"""Wrap the verified public installer with a consistent private data snapshot."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def snapshot(root, bundle):
    bundle.mkdir(parents=True, exist_ok=False)
    config = json.loads((root / "config.json").read_text(encoding="utf-8"))
    config["storage"] = {**config["storage"], "database": "data/monitor.db", "alerts": "data/alerts.jsonl"}
    config["sources"]["inbox"] = "data/inbox.jsonl"
    entries, counts, minute_counts = [], {}, {}

    def pack(source, name):
        archive = f"{len(entries):03d}.gz"
        checksum = hashlib.sha256()
        size = 0
        with source.open("rb") as inp, gzip.open(bundle / archive, "wb", compresslevel=6) as out:
            while chunk := inp.read(1024 * 1024):
                checksum.update(chunk)
                size += len(chunk)
                out.write(chunk)
        entries.append(dict(path=name, archive=archive, bytes=size, sha256=checksum.hexdigest()))
        print(json.dumps(dict(file=name, bytes=size, compressed=(bundle / archive).stat().st_size)), flush=True)

    with tempfile.TemporaryDirectory(prefix="stock-private-snapshot-") as temporary:
        temp = Path(temporary)
        (temp / "config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
        pack(temp / "config.json", "config.json")
        for name in ("monitor.db", "research.db", "minute-research.db", "briefing.db", "social.db", "attention.db", "news_translations.db", "social_discovery.db", "social_web_cache.db"):
            source = root / "data" / name
            if not source.exists():
                continue
            target = temp / name
            # SQLite backup includes committed WAL entries, unlike copying the live database file.
            with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src, closing(sqlite3.connect(target)) as dest:
                src.backup(dest)
                if dest.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise ValueError("Database integrity check failed: " + name)
                if name == "research.db":
                    for table in ("input_versions", "analysis_records", "forecasts", "forecast_entries", "forecast_outcomes"):
                        counts[table] = dest.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                if name == "minute-research.db":
                    for table in ("targets", "bars", "settings", "selections", "iterations", "forecasts", "outcomes", "changes"):
                        minute_counts[table] = dest.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            pack(target, "data/" + name)
            target.unlink()
        for name in ("alerts.jsonl", "inbox.jsonl"):
            source = root / "data" / name
            if source.is_file():
                pack(source, "data/" + name)
        for source in sorted((root / "data/research_sources").rglob("*")):
            if source.is_file():
                pack(source, source.relative_to(root).as_posix())
    manifest = dict(created_at=datetime.now().isoformat(), files=entries, research_counts=counts,
                    minute_research_counts=minute_counts,
                    portfolios=[dict(name=book.get("name"), positions=len(book.get("positions", []))) for book in config.get("portfolios", [])],
                    credentials_included=None, credentials_check="not_checked",
                    credentials_note="Configuration and research files are copied unchanged. Environment variables and encrypted token stores are not migrated.")
    (bundle / "private-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def build(base, compiler, bundle, output):
    if output.exists():
        raise FileExistsError(output)
    if not (bundle / "private-manifest.json").is_file():
        raise ValueError("Incomplete private snapshot; use a new bundle directory")
    # Keep 1 MiB for NSIS metadata below its 2 GiB limit; payloads are already compressed.
    total = base.stat().st_size + sum(p.stat().st_size for p in bundle.iterdir())
    if total > 2**31 - 1024**2:
        raise ValueError("Private payload exceeds the single-file installer size limit")
    subprocess.run([str(compiler), "/V3", "/INPUTCHARSET", "UTF8", f"/DOUTPUT={output}",
                    f"/DBASE_INSTALLER={base}", f"/DBUNDLE={bundle}",
                    f"/DICON={ROOT / 'src/quant_news_monitor/ui/logo.ico'}",
                    f"/DRESTORE_SCRIPT={ROOT / 'desktop/restore-private-profile.cjs'}",
                    str(ROOT / "desktop/private-installer.nsi")], check=True)
    output.with_suffix(".exe.sha256").write_text(f"{digest(output)}  {output.name}\n", encoding="ascii")
    print(json.dumps(dict(installer=str(output), bytes=output.stat().st_size)), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if not args.bundle.exists():
        snapshot(ROOT, args.bundle)
    build(args.base, args.compiler, args.bundle, args.output)
