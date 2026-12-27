"""Loopback workbench owned by the desktop process, in source and frozen builds."""
from __future__ import annotations

import argparse
import json
import sys
import threading
from pathlib import Path

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# Load NumPy's native DLLs before monitors start concurrent Windows threads.
import exchange_calendars

from quant_news_monitor.market_sessions import start_calendar_warmup
from quant_news_monitor.webapp import AppState, DashboardServer


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--smoke-test", action="store_true")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    sys.stderr.reconfigure(encoding="utf-8", line_buffering=True)
    start_calendar_warmup()
    state = AppState(args.config, start_asset_monitor=not args.smoke_test)
    if args.smoke_test:
        state.auto_enabled = False
    try:
        server = DashboardServer(("127.0.0.1", args.port), state)
    except OSError:
        if not args.port:
            state.shutdown()
            raise
        try:
            server = DashboardServer(("127.0.0.1", 0), state)
        except OSError:
            state.shutdown()
            raise

    def parent_closed():
        # EOF also handles an unexpected exit of the desktop parent process.
        sys.stdin.buffer.read()
        server.shutdown()

    threading.Thread(target=parent_closed, daemon=True, name="desktop-lifetime").start()
    print(json.dumps({"type": "ready", "port": server.server_port}))
    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        state.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
