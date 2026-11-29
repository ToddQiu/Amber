"""Synthetic index fixtures served only to an explicitly authorized hidden Electron QA window."""
from __future__ import annotations

import argparse
import copy
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from quant_news_monitor.webapp import AppState, DashboardServer
from quant_news_monitor.index_monitor import INDEX_DEFINITIONS, _identity


def fixture():
    rows = []
    for definition, price, change in zip(INDEX_DEFINITIONS, [5500.12, 1500.25, 6500.5, 26000.75], [1.25, -1.5, 1.2, -.8]):
        row = {**_identity(definition), "price": price, "change_pct": change, "previous_close": price / (1 + change / 100),
               "day_high": price * 1.02, "day_low": price * .98, "quote_time": "2026-11-06T21:00:00Z", "fetched_at": "2026-11-06T22:00:00Z",
               "status": "closed", "session_state": "closed", "delay_status": "unknown", "delay_seconds": None,
               "cached": False, "restored_from_cache": False}
        if definition["id"] == "star50":
            row.update(source="腾讯财经 · 公开参考", source_url="https://gu.qq.com/sh000688", status="available")
        if definition["id"] in {"sox", "nasdaq"}:
            future = definition["id"] == "nasdaq"
            row["reference"] = {"active": True, "symbol": "NQ.CFD" if future else "SOXX", "instrument_type": "CFD" if future else "ETF",
                "unit": "points" if future else "USD", "price": 26500.25 if future else 250.5, "previous_close": 26000 if future else 255,
                "change_pct": 1.924 if future else -1.765, "quote_time": "2026-11-06T22:00:00Z", "fetched_at": "2026-11-06T22:10:00Z",
                "timezone": "Asia/Shanghai" if future else "America/New_York", "status": "available", "session": "reference" if future else "post",
                "label": "新浪纳指CFD参考" if future else "盘后", "baseline_label": "较来源前收" if future else "较常规收盘", "source": "新浪财经" if future else "Yahoo Finance",
                "source_url": "https://finance.sina.com.cn/futures/quotes/NQ.shtml" if future else "https://finance.yahoo.com/quote/SOXX/",
                "delay_status": "unknown", "delay_seconds": None}
        rows.append(row)
    return {"schema_version": 1, "quotes": rows, "catalog": [_identity(d) for d in INDEX_DEFINITIONS],
            "selected_ids": [d["id"] for d in INDEX_DEFINITIONS], "updated_at": "2026-11-06T22:10:00Z", "status": "ready"}


def chart(market, symbol, period=None, mode="intraday", **kwargs):
    value = {"^KS11": 5500.12, "000688.SS": 1500.25, "^SOX": 6500.5, "^IXIC": 26000.75, "SOXX": 250.5, "NQ.CFD": 26500.25}.get(symbol, 100)
    candles = []
    for i in range(60):
        closing = value * (1 + .002 * math.sin(i / 6) + .0001 * i)
        stamp = 1794002400 + i * 60
        candles.append({"timestamp": stamp, "datetime": datetime.fromtimestamp(stamp, timezone.utc).isoformat(), "date": "2026-11-06",
                        "session": "post" if symbol == "SOXX" else "regular", "open": closing * .9998, "high": closing * 1.0004,
                        "low": closing * .9996, "close": closing, "volume": 1000 + i})
    if symbol == "NQ.CFD":
        candles = [{key: row[key] for key in ("timestamp", "datetime", "date", "close")} | {"session": "reference"} for row in candles]
    return {"kind": "price_line" if symbol == "NQ.CFD" else "intraday", "mode": mode, "symbol": symbol, "period": period or "1d", "interval": "1m", "currency": "USD",
            "exchange_timezone": "America/New_York", "session_date": "2026-11-06", "candles": candles,
            "stats": {"latest": value, "previous_close": value * .98, "change_pct": 2, "high": value * 1.02, "low": value * .98,
                      "points": len(candles), "latest_timestamp": candles[-1]["timestamp"],
                      "baseline_label": "较常规收盘" if symbol == "SOXX" else "较来源前收"},
            "source": "QA隔离合成行情", "source_url": "https://example.test/qa-chart", "note": "QA合成行情，仅供界面验收。"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-hidden-electron", action="store_true")
    args = parser.parse_args()
    if not args.run_hidden_electron:
        print("Prepared only; run with the previously authorized hidden Electron flag.")
        return
    out = ROOT / ".qa-runtime" / "indices-20261109" / datetime.now().strftime("run-%H%M%S-%f")
    out.mkdir(parents=True)
    config = out / "config.json"
    config.write_text(json.dumps({"auto_monitor_enabled": False, "news_translation_enabled": False, "fundamentals_enabled": False,
        "analysis": {"mode": "rules"}, "storage": {"database": "data/monitor.db", "alerts": "data/alerts.jsonl"},
        "sources": {"google_news_rss": False, "yahoo_finance_rss": False, "bing_news_rss": False, "inbox": "data/inbox.jsonl", "rss_feeds": []},
        "portfolio": {"name": "QA隔离空组合", "positions": [], "base_currency": "USD", "cash": 0},
        "watchlist": [{"market": "US", "symbol": "AAPL", "name": "QA合成关注标的"}], "stock_whitelist": []}), encoding="utf-8")
    state = AppState(config, start_asset_monitor=False)
    state.portfolio_monitor.trigger_refresh = lambda: None
    snapshot = fixture()
    state.index_monitor.snapshot = lambda: copy.deepcopy(snapshot)
    state.portfolio_chart = chart
    original_config = config.read_bytes()
    server = DashboardServer(("127.0.0.1", 0), state)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    env = os.environ.copy()
    env.pop("ELECTRON_RUN_AS_NODE", None)
    env.update(STOCK_QA_URL=f"http://127.0.0.1:{server.server_port}", STOCK_QA_OUTPUT=str(out))
    harness = ROOT / "scripts/qa_indices_20261109.cjs"
    try:
        subprocess.run(["node", "--check", str(harness)], check=True, capture_output=True)
        startup = subprocess.STARTUPINFO() if os.name == "nt" else None
        if startup:
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startup.wShowWindow = subprocess.SW_HIDE
        process = subprocess.run([str(ROOT / "desktop/node_modules/electron/dist/electron.exe"), str(harness)], cwd=ROOT, env=env,
            startupinfo=startup, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        (out / "electron.stdout.log").write_bytes(process.stdout)
        (out / "electron.stderr.log").write_bytes(process.stderr)
        assert config.read_bytes() == original_config, "QA mutated fixture config"
        print(json.dumps({"output": str(out), "returncode": process.returncode, "configuration_unchanged": True}))
        print(process.stdout.decode("utf-8", errors="replace"))
        if process.returncode:
            print(process.stderr.decode("utf-8", errors="replace"))
            raise SystemExit(process.returncode)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)
        state.shutdown()


if __name__ == "__main__":
    main()
