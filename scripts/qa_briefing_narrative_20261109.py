"""Never-visible narrative/PDF/credential UI check with disposable local state."""
from __future__ import annotations

import argparse
import copy
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
from quant_news_monitor.webapp import AppState, DashboardServer
from test_briefing_pdf import narrative_record


def identity(market, symbol):
    return {"market": market, "symbol": symbol, "name": "QA合成标的", "currency": "KRW",
            "source": "QA隔离目录", "source_url": "https://example.test/qa", "asset_type": "stock"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-hidden-electron", action="store_true")
    args = parser.parse_args()
    if not args.run_hidden_electron:
        print("Prepared only. Explicit hidden-window run flag required.")
        return
    out = ROOT / ".qa-runtime" / "briefing-narrative-ui-20261109" / datetime.now().strftime("run-%H%M%S-%f")
    out.mkdir(parents=True)
    raw = {"auto_monitor_enabled": False, "news_translation_enabled": False, "fundamentals_enabled": False,
           "analysis": {"mode": "rules"}, "storage": {"database": "data/monitor.db", "alerts": "data/alerts.jsonl"},
           "sources": {"google_news_rss": False, "yahoo_finance_rss": False, "bing_news_rss": False, "inbox": "data/inbox.jsonl", "rss_feeds": []},
           "portfolio": {"name": "QA隔离组合", "positions": [{"market": "KR", "symbol": "005930.KS", "name": "QA合成标的", "currency": "KRW", "quantity": 2, "average_cost": 60000}]},
           "watchlist": [{"market": "KR", "symbol": "005930.KS", "name": "QA合成标的"}]}
    config = out / "config.json"
    config.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    # The fake local key is tested independently of any real process credential.
    with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
        state = AppState(config, start_asset_monitor=False)
        state.portfolio_monitor.trigger_refresh = lambda: None
        state.briefing_monitor.update_settings({"enabled": False})
        original = config.read_bytes()
        report = narrative_record()["report"]
        report["title"] = "QA早晚报叙事验收（合成数据）"
        report["narrative"]["evidence"][-1].update(label="合成日内回落记录", url="https://example.test/event")
        report["focus"][0]["reason"] = "合成订单与成本线索。"
        legacy = copy.deepcopy(report)
        legacy.pop("narrative")
        legacy.update(session_date="2026-11-06", summary="QA旧版事实摘要", quotes=[], news=[], events=[])
        with state.briefing_monitor._db() as db:
            for identifier, payload in [("qa-narrative", report), ("qa-legacy", legacy)]:
                db.execute("INSERT INTO briefing_reports (id,market,kind,session_date,status,created_at,completed_at,payload) VALUES (?,?,?,?,?,?,?,?)",
                           (identifier, "KR", "close", payload["session_date"], "ready", payload["generated_at"], payload["generated_at"], json.dumps(payload, ensure_ascii=False)))
        server = DashboardServer(("127.0.0.1", 0), state)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        env = os.environ.copy()
        env.pop("ELECTRON_RUN_AS_NODE", None)
        env.update(STOCK_QA_URL=f"http://127.0.0.1:{server.server_port}", STOCK_QA_OUTPUT=str(out))
        harness = ROOT / "scripts/qa_briefing_narrative_20261109.cjs"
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
                raise RuntimeError(f"Hidden UI QA failed ({process.returncode}); see {out}")
            assert config.read_bytes() == original, "Unexpected fixture configuration modification"
            assert not (out / ".credentials/openai.dpapi").exists(), "Fake credential not cleared"
            assert (out / "narrative-download.pdf").read_bytes().startswith(b"%PDF-")
            print(json.dumps({"success": True, "output": str(out), "configuration_unchanged": True, "fake_credential_cleared": True}, ensure_ascii=False))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)
            state.shutdown()


if __name__ == "__main__":
    main()
