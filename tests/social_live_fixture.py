"""Short-lived network/UI check using an isolated copy of public social data."""

import argparse
import json
import sqlite3
import sys
import threading
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.models import iso_utc, utc_now
from quant_news_monitor.webapp import AppState, DashboardServer


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--seconds", type=int, default=180)
    args = parser.parse_args()
    source = Path(args.config).resolve()
    original = ConfigStore(source).read()
    with TemporaryDirectory(prefix="quantify-social-live-") as directory:
        root = Path(directory)
        data = root / "data"
        data.mkdir()
        for name in ("social.db", "social_discovery.db", "social_web_cache.db"):
            path = source.parent / "data" / name
            if path.exists():
                with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as old:
                    with closing(sqlite3.connect(data / name)) as new:
                        old.backup(new)
        config = root / "config.json"
        settings = original.get("social_sentiment") or {}
        config.write_text(json.dumps({"watchlist": original.get("watchlist", []),
            "auto_monitor_enabled": False, "asset_system_notifications_enabled": False,
            "social_sentiment": {"enabled": True, "interval_seconds": 60, "web_interval_seconds": 300,
                "web_sources": settings.get("web_sources", []), "stock_keywords": settings.get("stock_keywords", {})}},
            ensure_ascii=False), encoding="utf-8")
        state = AppState(config, start_asset_monitor=False)
        server = DashboardServer(("127.0.0.1", 0), state)
        state.social_monitor.start()
        started = iso_utc(utc_now())
        timer = threading.Timer(args.seconds, server.shutdown)
        timer.daemon = True
        timer.start()
        print(f"LIVE_CHECK_URL=http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            timer.cancel()
            state.shutdown()
            server.server_close()
            worker = state.social_monitor._worker
            if worker:
                worker.join(timeout=60)
            snapshot = state.social_monitor.snapshot()
            print(json.dumps({"started_at": started, "summary": snapshot["summary"],
                "discovery": [{"symbol": s["symbol"], "mentions": s["mentions"]} for s in snapshot["discovery"]["stocks"]],
                "sources": [{k: s[k] for k in ("name", "status", "checked_at", "diagnostics", "last_received_at")}
                            for s in snapshot["sources"] if s["configured"]]}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
