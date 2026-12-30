import json
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from quant_news_monitor import market_sessions, webapp
from quant_news_monitor.hosted import HostedServer
from quant_news_monitor.webapp import AppState


def make_hosted_config(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    config = {
        "auto_monitor_enabled": False,
        "news_translation_enabled": False,
        "fundamentals_enabled": False,
        "analysis": {"mode": "rules"},
        "storage": {"database": "data/monitor.db", "alerts": "data/alerts.jsonl"},
        "sources": {"google_news_rss": False, "yahoo_finance_rss": False,
                    "bing_news_rss": False, "inbox": "data/inbox.jsonl", "rss_feeds": []},
        "portfolio": {"positions": [], "principal_cny": 0},
        "watchlist": [{"market": "US", "symbol": "NVDA", "name": "NVIDIA", "query": "NVIDIA"}],
    }
    path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


class LocalStartupTests(unittest.TestCase):
    def test_local_entrypoints_schedule_one_daemon_before_starting_monitors(self):
        with patch.object(sys, "path", sys.path.copy()):
            from desktop import server_entry

        for entry in (webapp, server_entry):
            with (
                self.subTest(entry=entry.__name__),
                patch.object(sys, "argv", ["stock", "--config", "unused.json"]),
                patch.object(entry, "sys"),
                patch.object(market_sessions, "threading") as threads,
                patch.object(entry, "AppState", side_effect=RuntimeError("stop before monitors")),
            ):
                with self.assertRaisesRegex(RuntimeError, "stop before monitors"):
                    entry.main()
                threads.Thread.assert_called_once_with(
                    target=market_sessions.warm_market_calendars, name="calendar-warmup", daemon=True)
                threads.Thread.return_value.start.assert_called_once_with()


class SharedServicesAndPerfTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.template = make_hosted_config(self.root / "template.json")
        self.owner_config = make_hosted_config(self.root / "owner" / "config.json")
        self.owner_state = AppState(self.owner_config, start_asset_monitor=False)
        self.server = HostedServer(
            ("127.0.0.1", 0),
            self.owner_state,
            "https://stock.example.com",
            "host-secret-key-1234",
            template=self.template,
        )
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.owner_state.shutdown)
        self.mh = self.server.accounts.create_group("MH")
        jack_ticket = self.server.accounts.invite("Jack", group=self.mh)
        self.jack = self.server.accounts.activate("Jack", "jack-password-1234", ticket=jack_ticket)
        todd_ticket = self.server.accounts.invite("Todd")
        self.todd = self.server.accounts.activate("Todd", "todd-password-1234", ticket=todd_ticket)

    def test_admin_book_does_not_keep_a_retired_owner_or_reopen_member_access(self):
        owner = self.server.member_state(self.todd)
        old = self.server.shared_state("stock", self.owner_state, "default", owner=owner)
        with patch.object(old, "shutdown", wraps=old.shutdown) as shutdown:
            self.server.set_member_enabled(self.todd, False)
            shutdown.assert_called_once()
        self.assertNotIn(old, self.server._shared_states.values())
        reopened = self.server.admin_workspace("member:" + self.todd)
        self.assertIsNot(reopened, owner)
        with self.assertRaises(PermissionError):
            self.server.member_state(self.todd)
        new = self.server.shared_state("stock", self.owner_state, "default", owner=reopened)
        self.assertIs(new.owner, reopened)
        self.assertIs(new.portfolio_monitor.monitor, reopened.portfolio_monitor)
        self.server.set_member_enabled(self.todd, True)
        self.assertIs(self.server.member_state(self.todd), reopened)

    def test_group_switch_retires_private_views_and_preserves_other_members(self):
        private = self.server.member_state(self.todd)
        group = self.server.member_state(self.jack)
        admin_view = self.server.shared_state("stock", self.owner_state, "default", owner=private)
        other = self.server.shared_state(self.jack, group, "default")
        self.server.accounts.set_group("Todd", self.mh)
        self.assertIs(self.server.member_state(self.todd), group)
        self.assertNotIn(admin_view, self.server._shared_states.values())
        self.assertIs(self.server.shared_state(self.jack, group, "default"), other)
        self.server.accounts.set_group("Todd", None)
        restored = self.server.member_state(self.todd)
        self.assertIsNot(restored, private)
        self.assertIs(self.server.shared_state("stock", self.owner_state, "default", owner=restored).owner, restored)

    def test_directory_uses_the_same_group_identity_as_member_resolution(self):
        self.server.accounts.remove_group(self.mh)
        group_id = self.server.accounts.create_group("mh")
        self.server.accounts.set_group("Jack", group_id)
        group = self.server.member_state(self.jack)
        selectors = {key for key, _, _ in self.server.active_workspaces()}
        self.assertNotIn("member:" + self.jack, selectors)
        self.assertIs(self.server.admin_workspace("group:" + str(group_id)), group)

    def test_group_removal_retires_group_and_both_sides_of_its_views(self):
        group = self.server.member_state(self.jack)
        private = self.server.member_state(self.todd)
        group.translator.set_enabled(True)
        viewer = self.server.shared_state(self.jack, group, "default")
        owner = self.server.shared_state("stock", self.owner_state, "default", owner=group)
        unrelated = self.server.shared_state("stock", self.owner_state, "default", owner=private)
        with (patch.object(viewer, "shutdown", wraps=viewer.shutdown) as close_viewer,
              patch.object(owner, "shutdown", wraps=owner.shutdown) as close_owner):
            self.server.remove_group(str(self.mh))
            close_viewer.assert_called_once()
            close_owner.assert_called_once()
        self.assertTrue(group.config_path.is_file())
        self.assertNotIn(self.mh, self.server._group_states)
        self.assertEqual(list(self.server._shared_states.values()), [unrelated])
        self.assertNotIn(f"group:{self.mh}", self.owner_state.index_monitor._extra_watchers)
        self.assertNotIn(f"group:{self.mh}", self.owner_state.translator._consumers)
        with self.assertRaises(PermissionError):
            self.server.shared_state("stock", self.owner_state, "default", owner=group)
        self.assertIsNot(self.server.member_state(self.jack), group)

    def test_membership_change_retires_stale_bindings_without_a_new_login(self):
        private = self.server.member_state(self.todd)
        group = self.server.member_state(self.jack)
        self.server.shared_state("stock", self.owner_state, "default", owner=private)
        self.server.set_member_group("Todd", str(self.mh))
        self.assertNotIn(self.todd, self.server._member_states)
        self.assertFalse(self.server._shared_states)
        self.server.shared_state(self.todd, self.server.member_state(self.todd), "default")
        self.server.set_member_group("Todd", "")
        self.assertFalse(self.server._shared_states)
        self.assertIs(self.server.member_state(self.jack), group)
        with self.assertRaises(PermissionError):
            self.server.shared_state(self.todd, group, "default")

    def test_shared_news_accepts_only_aliases_of_positions_in_the_book(self):
        view = self.server.shared_state(self.jack, self.server.member_state(self.jack), "default")
        positions = [{"market": "HK", "symbol": "0700.HK"}, {"market": "KR", "symbol": "005930.KS"},
                     {"market": "CN", "symbol": "invalid"}]
        with (patch.object(view.config_store, "book", return_value={"positions": positions}),
              patch.object(self.owner_state, "instrument_news_snapshot") as fetch):
            view.instrument_news_snapshot("hk", "00700")
            for market, symbol in [("KR", "005930.KQ"), ("CN", "invalid"), ("HK", "600")]:
                with self.subTest(symbol=symbol), self.assertRaises(ValueError):
                    view.instrument_news_snapshot(market, symbol)
            fetch.assert_called_once_with("HK", "0700.HK")

    def test_retired_workspace_cannot_reregister_shared_subscriptions(self):
        state = self.server.member_state(self.todd)
        key = "member:" + self.todd
        self.server.set_member_enabled(self.todd, False)
        with self.assertRaisesRegex(ValueError, "工作空间已关闭"):
            state.index_monitor.configure(["sp500"])
        state.translator.set_enabled(True)
        state.translator.start()
        self.assertNotIn(key, self.owner_state.index_monitor._extra_watchers)
        self.assertNotIn(key, self.owner_state.translator._consumers)

    def test_hosted_workspaces_share_pool_and_preserve_isolation(self):
        mh_state = self.server.member_state(self.jack)
        todd_state = self.server.member_state(self.todd)

        # Shared backend monitors (zero duplicate background instances)
        self.assertIs(mh_state.asset_monitor._target, self.owner_state.asset_monitor)
        self.assertIs(todd_state.asset_monitor._target, self.owner_state.asset_monitor)
        self.assertIs(mh_state.korea_stock_monitor._target, self.owner_state.korea_stock_monitor)
        self.assertIs(todd_state.hynix_adr_monitor._target, self.owner_state.hynix_adr_monitor)
        self.assertIs(mh_state.translator._shared, self.owner_state.translator)
        self.assertIs(todd_state.index_monitor._shared, self.owner_state.index_monitor)
        self.assertIs(mh_state.earnings_calendar._shared, self.owner_state.earnings_calendar)

        # Isolated workspace-owned monitors & stores
        self.assertIsNot(mh_state.config_store, todd_state.config_store)
        self.assertIsNot(mh_state.portfolio_monitor, todd_state.portfolio_monitor)
        self.assertIsNot(mh_state.social_monitor, todd_state.social_monitor)
        self.assertIsNot(mh_state.trump_monitor, todd_state.trump_monitor)
        self.assertIsNot(mh_state.briefing_monitor, todd_state.briefing_monitor)

        # Translation toggle is isolated per workspace even on shared translator
        todd_state.update_settings({"news_translation_enabled": True})
        self.assertTrue(todd_state.translator.status()["enabled"])
        self.assertFalse(mh_state.translator.status()["enabled"])
        self.assertFalse(self.owner_state.translator.status()["enabled"])
        todd_decorated = todd_state.translator.decorate({"title": "Apple beats quarterly revenue forecast"})
        mh_decorated = mh_state.translator.decorate({"title": "Apple beats quarterly revenue forecast"})
        self.assertEqual(mh_decorated["title_translation_status"], "disabled")
        self.assertNotEqual(todd_decorated["title_translation_status"], "disabled")

        # Index selection is isolated per workspace on shared index monitor
        todd_state.index_monitor.configure(["sp500", "nasdaq100"])
        self.assertEqual(todd_state.index_monitor.snapshot()["selected_ids"], ["sp500", "nasdaq100"])
        self.assertNotEqual(mh_state.index_monitor.snapshot()["selected_ids"], ["sp500", "nasdaq100"])
        self.assertIn("sp500", {d["id"] for d in self.owner_state.index_monitor._all_definitions()})

        # Disabling a member never shuts down owner's shared monitors
        self.server.set_member_enabled(self.todd, False)
        self.assertFalse(self.owner_state.index_monitor._stop_event.is_set())
        self.assertFalse(self.owner_state.asset_monitor._stop_event.is_set())
        self.assertNotIn(f"member:{self.todd}", self.owner_state.index_monitor._extra_watchers)

    def test_slow_endpoints_are_fast_and_cache_invalidates_on_mutation(self):
        todd_state = self.server.member_state(self.todd)
        todd_state.social_monitor.configure({"web_sources": ["hackernews"]})
        todd_state.social_monitor.import_posts({
            "platform": "hackernews",
            "posts": [{
                "id": "hn-perf-1",
                "text": "NVIDIA AI chip demand continues to accelerate sharply",
                "url": "https://news.ycombinator.com/item?id=1",
                "author": "alice",
                "published_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }],
        })
        todd_state.add_position({"market": "US", "symbol": "NVDA", "name": "NVIDIA", "quantity": 10, "average_cost": 100})

        start = time.monotonic()
        features = todd_state.feature_status()
        social = todd_state.social_monitor.snapshot()
        snap = todd_state.portfolio_snapshot()
        elapsed = time.monotonic() - start
        self.assertLess(elapsed, 5.0)
        self.assertIn("features", features)
        self.assertIn("sources", social)
        self.assertEqual(len(snap["portfolio"]["positions"]), 1)

        # Cached second reads complete nearly instantaneously
        start = time.monotonic()
        self.assertEqual(todd_state.feature_status()["blocked"], features["blocked"])
        self.assertEqual(todd_state.social_monitor.snapshot()["summary"]["web_directional_count"],
                         social["summary"]["web_directional_count"])
        self.assertEqual(len(todd_state.portfolio_snapshot()["portfolio"]["positions"]), 1)
        self.assertLess(time.monotonic() - start, 0.25)

        # Position mutation invalidates cached snapshot immediately
        todd_state.add_position({"market": "US", "symbol": "MSFT", "name": "Microsoft", "quantity": 5, "average_cost": 300})
        updated = todd_state.portfolio_snapshot()
        self.assertEqual(len(updated["portfolio"]["positions"]), 2)

    def test_rolling_cache_upserts_and_compacts_legacy_bloat_preserving_audit_rows(self):
        from quant_news_monitor.models import NewsItem
        from quant_news_monitor.research_ledger import ResearchLedger
        from datetime import datetime, timezone

        ledger = ResearchLedger(Path(self.tmp.name) / "compact-check.db")
        news_item = NewsItem(
            title="NVDA AI server order surge",
            summary="Cloud capex expansion lifts AI chip demand.",
            source="Reuters",
            url="https://example.com/nvda-order",
            published_at=datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc),
            market="US",
            symbol="NVDA",
        )
        news_row = ledger.observe_news(news_item)
        now = datetime.now(timezone.utc)
        analysis_id = ledger.record_analysis(
            news_row["id"], "US:NVDA", {"direction": "bullish"},
            started_at=now, completed_at=now, engine="rules", metadata={},
        )
        self.assertTrue(analysis_id)

        # Rolling cache kinds stay single-row per (kind, identity) in rolling_cache without inflating input_versions.
        for seq in range(5):
            ledger.observe("portfolio_research:book1", "workspace", {"seq": seq, "blob": "x" * 200})
            ledger.observe("trump_public_schedule", "https://feed.example/rss", {"seq": seq})
        self.assertEqual(ledger.inputs("portfolio_research:book1")["items"][0]["payload"]["seq"], 4)
        self.assertEqual(ledger.inputs("trump_public_schedule")["items"][0]["version"], 5)
        with ledger.session() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM input_versions").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM rolling_cache").fetchone()[0], 2)

        # Simulate legacy bloat rows written into input_versions and compact them safely.
        with ledger.session() as db:
            for seq in range(10):
                db.execute(
                    "INSERT INTO input_versions(kind,identity,version,observed_at,published_at,payload,sha256) VALUES(?,?,?,?,?,?,?)",
                    ("portfolio_research:legacy", "workspace", seq + 1, f"2026-11-30T10:0{seq}:00+00:00",
                     None, json.dumps({"seq": seq, "pad": "z" * 4000}), f"sha-{seq}"),
                )
        summary = ledger.compact_rolling_cache()
        self.assertTrue(summary["integrity_ok"])
        self.assertEqual(summary["deleted_rows"], 10)
        self.assertEqual(ledger.inputs("portfolio_research:legacy")["items"][0]["payload"]["seq"], 9)
        self.assertEqual(ledger.inputs("news")["total"], 1)
        with ledger.session() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM analysis_records").fetchone()[0], 1)
            # Immutability trigger on input_versions remains active after compaction.
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM input_versions WHERE id=?", (news_row["id"],))
