"""Loopback-only disposable holdings for manual browser verification; no real quotes or notifications."""
import sys
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from test_webapp import make_config
from quant_news_monitor.models import iso_utc, utc_now
from quant_news_monitor.webapp import AppState, DashboardServer


if __name__ == "__main__":
    with TemporaryDirectory(prefix="stock-risk-qa-") as directory:
        state = AppState(make_config(Path(directory)), start_asset_monitor=False)
        state.portfolio_monitor._notifier = Mock(available=False)
        state.config_store.add_position({"market": "US", "symbol": "TEST", "name": "测试持仓（非真实资产）", "quantity": 10, "average_cost": 100})
        state.config_store.add_position({"market": "CN", "symbol": "600000.SS", "name": "测试对照持仓", "quantity": 400, "average_cost": 10})

        def refresh():
            stamp = iso_utc(utc_now())
            state.portfolio_monitor._save({"status": "live", "updated_at": stamp, "interval_seconds": 20,
                "fx_rates": {"USD": 7, "CNY": 1}, "fx_valid": True, "errors": [], "quotes": [
                    {"symbol": "TEST", "price": 80, "previous_close": 85, "status": "live", "quote_time": stamp},
                    {"symbol": "600000.SS", "price": 10, "previous_close": 10, "status": "live", "quote_time": stamp}]})

        state.portfolio_monitor.trigger_refresh = refresh
        refresh()
        server = DashboardServer(("127.0.0.1", 0), state)
        print(f"UI_TEST_URL=http://127.0.0.1:{server.server_port}/", flush=True)
        timer = threading.Timer(900, server.shutdown)
        timer.daemon = True
        timer.start()
        try:
            server.serve_forever()
        finally:
            timer.cancel()
            server.server_close()
            state.shutdown()
