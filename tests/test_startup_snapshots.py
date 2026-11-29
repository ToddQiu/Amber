import json
import sqlite3
import unittest
from dataclasses import asdict, replace
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from quant_news_monitor.adr_monitor import HynixAdrMonitor
from quant_news_monitor.asset_monitor import AssetMarketData, CrossAssetMonitor, PriceBar, _build_probabilities
from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.korea_stock_monitor import KoreaStockMonitor
from quant_news_monitor.models import iso_utc, utc_now
from quant_news_monitor.portfolio_monitor import PortfolioMonitor, build_portfolio_analysis
from quant_news_monitor.startup_cache import SnapshotStore
from test_webapp import make_config


def market(key="GOLD", price=2000):
    now = utc_now()
    return AssetMarketData(key=key, symbol=key, name=key, subtitle=key, price=price,
        currency="USD", price_time=now, change_24h=1, high_24h=price, low_24h=price*.98,
        volume_24h=100, source="test", source_url="https://example.com/", delayed=False,
        bars=tuple(PriceBar(int(now.timestamp())-(60-index)*60, price*.99, price, price*.98, price*.99, 1) for index in range(61)))


def quote_snapshot(symbol="MU"):
    return {"status":"live", "updated_at":iso_utc(utc_now()), "quotes":[{"symbol":symbol,
        "price":100, "currency":"USD", "quote_time":iso_utc(utc_now()), "status":"live", "change_pct":1}],
        "fx_rates":{"CNY":1, "USD":7}, "errors":[], "interval_seconds":20}


class StartupSnapshotTests(unittest.TestCase):
    def test_overwrites_one_row_throttles_and_flushes_without_changing_news_tables(self):
        with TemporaryDirectory() as directory:
            store = SnapshotStore(Path(directory)/"monitor.db")
            self.assertTrue(store.save("portfolio", {"n":1}))
            self.assertFalse(store.save("portfolio", {"n":2}))
            self.assertEqual(store.load("portfolio"), {"n":1})
            self.assertTrue(store.save("portfolio", {"n":3}, force=True))
            self.assertEqual(store.load("portfolio"), {"n":3})
            with closing(sqlite3.connect(store.path)) as connection:
                self.assertEqual(connection.execute("SELECT count(*) FROM startup_snapshots").fetchone()[0], 1)
            self.assertFalse(store.save("settings", {"token":"must not save"}))

    def test_corrupt_or_incompatible_cache_is_nonfatal_and_connections_close(self):
        with TemporaryDirectory() as directory:
            store = SnapshotStore(Path(directory)/"monitor.db")
            store.save("assets", {"n":1})
            with closing(sqlite3.connect(store.path)) as connection, connection:
                connection.execute("UPDATE startup_snapshots SET payload='{' WHERE key='assets'")
            self.assertIsNone(store.load("assets"))
            with closing(sqlite3.connect(store.path)) as connection, connection:
                connection.execute("UPDATE startup_snapshots SET version=99, payload='{}'")
            self.assertIsNone(store.load("assets"))
            store.path.rename(store.path.with_suffix(".old"))

    def test_storage_failure_and_nonfinite_data_do_not_stop_monitor(self):
        with TemporaryDirectory() as directory:
            store = SnapshotStore(Path(directory)/"monitor.db")
            self.assertFalse(store.save("assets", {"price":float("nan")}))
            with patch.object(store, "_connect", side_effect=sqlite3.OperationalError("locked")):
                self.assertFalse(store.save("assets", {"price":1}))
                self.assertIsNone(store.load("assets"))

    def test_assets_restore_prices_bars_news_original_times_but_not_live_predictions(self):
        with TemporaryDirectory() as directory:
            store = SnapshotStore(Path(directory)/"monitor.db")
            first = CrossAssetMonitor("config.json", snapshot_store=store, system_notifications_enabled=False)
            data = market()
            first._market_data = {"GOLD":data}
            first._news = [{"asset":"GOLD", "title":"Saved source", "published_at":iso_utc(data.price_time), "url":"https://example.com/"}]
            first._last_updated_at = iso_utc(data.price_time)
            first.shutdown()
            restored = CrossAssetMonitor("config.json", snapshot_store=store, system_notifications_enabled=False)
            restored._probabilities = _build_probabilities(restored._market_data, [], {})
            restored._capture_probability_inputs()
            result = restored.snapshot(for_research=True)
            self.assertEqual(restored._market_data["GOLD"], data)
            self.assertEqual(result["runtime"]["last_updated_at"], first._last_updated_at)
            self.assertEqual(result["assets"][0]["price_time"], iso_utc(data.price_time))
            self.assertEqual(result["assets"][0]["quote_status"], "stale")
            self.assertFalse(result["assets"][0]["anomaly"]["triggered"])
            self.assertEqual(result["news"], first._news)
            self.assertTrue(all(not row["available"] and row["up_probability"] is None for row in result["probabilities"]))
            self.assertNotIn("GOLD", result["research_inputs"]["markets"])
            self.assertFalse(result["research_inputs"]["base_signals"])

    def test_asset_failure_keeps_old_price_and_success_does_not_replay_startup_alert(self):
        with TemporaryDirectory() as directory:
            store = SnapshotStore(Path(directory)/"monitor.db")
            original = market()
            store.save("assets", {"markets":{"GOLD":asdict(original)}, "news":[]})
            restored = CrossAssetMonitor("config.json", snapshot_store=store, system_notifications_enabled=False)
            restored._next_news_at = float("inf")
            restored._force_news = False
            with patch("quant_news_monitor.asset_monitor._fetch_gold_market_data", side_effect=ValueError("offline")), patch("quant_news_monitor.asset_monitor._fetch_btc_market_data", side_effect=ValueError("offline")), patch.object(restored, "_start_slow_refreshes_if_due"):
                restored._refresh_once(background_news=True)
            self.assertEqual(restored.snapshot()["assets"][0]["price"], original.price)
            self.assertEqual(restored._restored_keys, {"GOLD"})
            fresh = replace(original, price=2100, price_time=utc_now())
            restored._force_prices = True
            with patch("quant_news_monitor.asset_monitor._fetch_gold_market_data", return_value=fresh), patch("quant_news_monitor.asset_monitor._fetch_btc_market_data", side_effect=ValueError("offline")), patch.object(restored, "_start_slow_refreshes_if_due"), patch.object(restored, "_emit_system_alerts") as notify:
                restored._refresh_once(background_news=True)
            self.assertEqual(restored._restored_keys, set())
            self.assertEqual(notify.call_args.args[1], {})
            self.assertEqual(restored.snapshot()["assets"][0]["price"], 2100)

    def test_malformed_asset_record_is_skipped(self):
        with TemporaryDirectory() as directory:
            store = SnapshotStore(Path(directory)/"monitor.db")
            store.save("assets", {"markets":{"GOLD":{"price":"bad"}, "NOT_AN_ASSET":{}}})
            restored = CrossAssetMonitor("config.json", snapshot_store=store)
            self.assertEqual(restored.snapshot()["assets"], [])

    def test_quote_cache_never_restores_deleted_positions_or_principal(self):
        with TemporaryDirectory() as directory:
            config = make_config(Path(directory))
            store = SnapshotStore(Path(directory)/"data/monitor.db")
            snapshot = quote_snapshot()
            store.save("portfolio", snapshot)
            restored = PortfolioMonitor(str(config), snapshot_store=store)
            quotes = restored.snapshot()
            self.assertEqual(quotes["quotes"][0]["status"], "stale")
            self.assertEqual(quotes["updated_at"], snapshot["updated_at"])
            self.assertEqual(build_portfolio_analysis([], quotes, [], []) ["positions"], [])
            positions = [{"market":"US", "symbol":"MU", "name":"Micron", "quantity":2, "average_cost":90, "currency":"USD"}]
            analysis = build_portfolio_analysis(positions, quotes, [], [], principal_cny=1000)
            self.assertIsNone(analysis["summary"]["daily_pnl_cny"])
            self.assertIsNone(analysis["summary"]["principal_return_pct"])
            self.assertTrue(analysis["runtime"]["restored_from_cache"])
            self.assertEqual(restored.refresh()["quotes"], [])
            self.assertEqual(store.load("portfolio")["quotes"], [])

    def test_korea_and_adr_start_stale_even_if_timestamp_was_recent(self):
        with TemporaryDirectory() as directory:
            store = SnapshotStore(Path(directory)/"monitor.db")
            store.save("korea", quote_snapshot("005930.KS"))
            restored = KoreaStockMonitor(snapshot_store=store)
            self.assertEqual(restored.snapshot()["quotes"][0]["status"], "stale")
            store.save("adr", {"available":True,"status":"live","premium_pct":3,"updated_at":iso_utc(utc_now())})
            self.assertEqual(HynixAdrMonitor(snapshot_store=store).snapshot()["status"], "stale")

    def test_appstate_reopens_same_database_and_keeps_current_position_configuration(self):
        from quant_news_monitor.webapp import AppState
        with TemporaryDirectory() as directory:
            config = make_config(Path(directory))
            settings = ConfigStore(config)
            settings.add_position({"market":"US", "symbol":"MU", "name":"Micron", "quantity":2, "average_cost":90})
            first = AppState(config, start_asset_monitor=False)
            first.asset_monitor._market_data = {"GOLD":market()}
            first.portfolio_monitor._snapshot = quote_snapshot()
            first.shutdown()
            settings.clear_positions()
            second = AppState(config, start_asset_monitor=False)
            try:
                self.assertEqual(second.assets_snapshot()["assets"][0]["quote_status"], "stale")
                self.assertEqual(second.dashboard()["portfolio"]["positions"], [])
            finally:
                second.shutdown()


def ui_fixture():
    # Isolated direct Python calls only; no service or upstream data source is started.
    from quant_news_monitor.webapp import AppState
    with TemporaryDirectory() as directory:
        config = make_config(Path(directory))
        settings = ConfigStore(config)
        settings.add_position({"market":"US","symbol":"MU","name":"Micron","quantity":2,"average_cost":90,"currency":"USD"})
        state = AppState(config, start_asset_monitor=False)
        try:
            state.portfolio_monitor._snapshot = quote_snapshot()
            state.asset_monitor._market_data = {"GOLD":market(), "BTC":market("BTC", 65000)}
            state.asset_monitor._probabilities = _build_probabilities(state.asset_monitor._market_data, [], {})
            state.asset_monitor._last_updated_at = iso_utc(utc_now())
            return {"dashboard":state.dashboard(), "assets":state.assets_snapshot(), "social":state.social_monitor.snapshot()}
        finally:
            state.shutdown()


if __name__ == "__main__":
    unittest.main()
