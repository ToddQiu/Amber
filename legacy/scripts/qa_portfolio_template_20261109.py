"""Isolated portfolio export UI check, using never-visible Electron windows."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from openpyxl import load_workbook
from quant_news_monitor.webapp import AppState, DashboardServer

SECOND_ID = "a" * 32
QUOTE_TIME = "2026-11-06T21:00:00+00:00"


def identity(market, symbol):
    return {"market": market, "symbol": symbol, "name": symbol + " QA合成标的", "currency": "USD",
            "source": "QA隔离证券目录", "source_url": "https://example.test/qa", "as_of": "2026-11-06",
            "asset_type": "stock", "sector": "Electronic Technology", "industry": "Semiconductors"}


def verify_workbook(path, symbol, other_symbol, name, price):
    book = load_workbook(path, data_only=False)
    assert {"组合持仓", "标的白名单", "交易记录", "例会管理", "打新与执行"} == set(book.sheetnames), book.sheetnames
    ws = book["组合持仓"]
    rows = list(ws.iter_rows())
    header = next(row for row in rows if any(cell.value == "证券代码" for cell in row))
    columns = {cell.value: cell.column for cell in header if isinstance(cell.value, str)}
    data = [row for row in rows[header[0].row:] if row[columns["证券代码"] - 1].value == symbol]
    assert len(data) == 1, f"{symbol}: {len(data)} rows"
    row = data[0]
    assert row[columns["组合名称"] - 1].value == name
    assert row[columns["现价"] - 1].value == price
    assert row[columns["现价"] - 1].data_type == "n"
    assert not any(cell.value == other_symbol for cells in rows for cell in cells)
    assert any("报价" in str(key) and "时间" in str(key) for key in columns), columns
    time_cell = next(row[index - 1] for key, index in columns.items() if "报价" in str(key) and "时间" in str(key))
    assert time_cell.value == datetime(2026, 11, 7, 5), f"Unexpected quote time: {time_cell.value!r}"
    assert not any(cell.data_type in {"f", "e"} for sheet in book for cells in sheet for cell in cells)
    facts = {"file": path.name, "sheets": book.sheetnames, "symbol": symbol, "price": price,
             "quote_time": str(time_cell.value), "header_row": header[0].row, "columns": len(columns)}
    book.close()
    return facts


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-hidden-electron", action="store_true")
    parser.add_argument("--export-only", action="store_true", help="Regenerate fixture workbooks without repeating UI checks")
    args = parser.parse_args()
    if not args.run_hidden_electron and not args.export_only:
        print("Prepared only. Use the previously user-authorized hidden-window flag to run.")
        return
    out = ROOT / ".qa-runtime" / "portfolio-template-20261109" / datetime.now().strftime("run-%H%M%S-%f")
    out.mkdir(parents=True)
    names = ["QA每日复盘组合（合成数据）", "QA另一个组合（合成数据）"]
    positions = [{"market": "US", "symbol": symbol, "name": symbol + " QA合成标的", "quantity": quantity,
                  "average_cost": 100, "currency": "USD", "plan": {"entry_analysis": "QA合成分析，仅测试导出", "buy_reason": "QA复盘原因", "opened_date": "2026-10-01"}}
                 for symbol, quantity in [("AAPL", 50), ("MSFT", 40)]]
    raw = {"auto_monitor_enabled": False, "news_translation_enabled": False, "fundamentals_enabled": False,
           "analysis": {"mode": "rules"}, "storage": {"database": "data/monitor.db", "alerts": "data/alerts.jsonl"},
           "sources": {"google_news_rss": False, "yahoo_finance_rss": False, "bing_news_rss": False, "inbox": "data/inbox.jsonl", "rss_feeds": []},
           "portfolio": {"name": names[0], "positions": [positions[0]], "base_currency": "USD", "cash": 1000, "cash_currency": "USD"},
           "portfolios": [{"id": SECOND_ID, "name": names[1], "positions": [positions[1]], "base_currency": "HKD", "cash": 0, "cash_currency": "HKD"}],
           "watchlist": [{"market": "US", "symbol": p["symbol"], "name": p["name"]} for p in positions],
           "stock_whitelist": [{"market": "US", "symbol": "NVDA", "name": "NVDA QA合成白名单", "analysis": "QA分析", "reason": "QA理由",
                                "created_at": QUOTE_TIME, "updated_at": QUOTE_TIME}]}
    config = out / "config.json"
    config.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    state = AppState(config, start_asset_monitor=False)
    state.portfolio_monitor.trigger_refresh = lambda: None
    state.portfolio_monitor._snapshot.update({"quotes": [{"market": "US", "symbol": symbol, "price": price, "previous_close": previous,
        "currency": "USD", "status": "live", "quote_time": QUOTE_TIME, "source": "QA隔离合成报价", "source_url": "https://example.test/qa-quote"}
        for symbol, price, previous in [("AAPL", 120, 118), ("MSFT", 75, 77), ("NVDA", 130, 128)]],
        "fx_rates": {"CNY": 1, "USD": 7, "HKD": .9, "KRW": .005}, "updated_at": QUOTE_TIME, "status": "ready", "errors": []})
    original_config = config.read_bytes()
    if args.export_only:
        try:
            with patch("quant_news_monitor.security_master.resolve", side_effect=identity):
                for identifier, filename in [("default", "qa-default.xlsx"), (SECOND_ID, "qa-second.xlsx")]:
                    _, content = state.export_portfolio(identifier)
                    (out / filename).write_bytes(content)
            facts = [verify_workbook(out / "qa-default.xlsx", "AAPL", "MSFT", names[0], 120),
                     verify_workbook(out / "qa-second.xlsx", "MSFT", "AAPL", names[1], 75)]
            assert config.read_bytes() == original_config, "Export changed fixture configuration"
            result = {"success": True, "workbooks": facts, "financial_values_unchanged": True, "output": str(out)}
            (out / "workbook-results.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps(result, ensure_ascii=False))
        finally:
            state.shutdown()
        return
    server = DashboardServer(("127.0.0.1", 0), state)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    env = os.environ.copy()
    env.pop("ELECTRON_RUN_AS_NODE", None)
    env.update(STOCK_QA_URL=f"http://127.0.0.1:{server.server_port}", STOCK_QA_OUTPUT=str(out), STOCK_QA_SECOND_ID=SECOND_ID)
    harness = ROOT / "scripts/qa_portfolio_template_20261109.cjs"
    try:
        subprocess.run(["node", "--check", str(harness)], check=True, capture_output=True)
        startup = subprocess.STARTUPINFO() if os.name == "nt" else None
        if startup:
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startup.wShowWindow = subprocess.SW_HIDE
        with patch("quant_news_monitor.security_master.resolve", side_effect=identity):
            process = subprocess.run([str(ROOT / "desktop/node_modules/electron/dist/electron.exe"), str(harness)], cwd=ROOT, env=env,
                startupinfo=startup, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        (out / "electron.stdout.log").write_bytes(process.stdout)
        (out / "electron.stderr.log").write_bytes(process.stderr)
        print(process.stdout.decode("utf-8", errors="replace"))
        if process.returncode:
            print(process.stderr.decode("utf-8", errors="replace"))
            raise RuntimeError(f"Electron QA exited {process.returncode}; output: {out}")
        facts = [verify_workbook(out / "qa-default.xlsx", "AAPL", "MSFT", names[0], 120),
                 verify_workbook(out / "qa-second.xlsx", "MSFT", "AAPL", names[1], 75)]
        actual = json.loads(config.read_text(encoding="utf8"))
        initial = json.loads(original_config)
        assert actual['portfolio']['positions'][0]['quantity'] == initial['portfolio']['positions'][0]['quantity']
        assert actual['portfolio']['positions'][0]['average_cost'] == initial['portfolio']['positions'][0]['average_cost']
        assert actual['portfolios'] == initial['portfolios']
        assert actual['portfolio']['meetings'][0]['conclusion'] == 'QA结论'
        assert actual['portfolio']['execution']['markets']['SH']['quota'] == 1000
        assert actual['stock_whitelist'][0]['profile']['target_price'] == 150
        workbook = load_workbook(out / 'qa-default.xlsx')
        assert workbook['例会管理']['F2'].value == 'QA结论'
        assert workbook['打新与执行']['G8'].value == 1000
        assert load_workbook(out / 'qa-second.xlsx')['打新与执行']['G8'].value is None
        (out / "workbook-results.json").write_text(json.dumps({"workbooks": facts, "financial_values_unchanged": True}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"success": True, "output": str(out), "workbooks": facts, "financial_values_unchanged": True}, ensure_ascii=False))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)
        state.shutdown()


if __name__ == "__main__":
    main()
