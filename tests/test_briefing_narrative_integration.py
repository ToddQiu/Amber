import copy
import json
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from quant_news_monitor.briefing import BriefingMonitor, select_news
from quant_news_monitor.briefing_narrative import build_narrative
from quant_news_monitor.config import AnalysisConfig
from test_briefing import FixtureCalendar, chart, instant, news


class NarrativeIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.path = Path(self.temp.name) / "config.json"
        self.path.write_text(json.dumps({"analysis": {"mode": "rules", "model": "gpt-5-mini"},
            "storage": {"database": "data/news.db"},
            "portfolio": {"positions": [{"market": "CN", "symbol": "600000.SS", "name": "合成样本"}]}}), encoding="utf-8")
        self.clock = instant("2026-11-09T01:00:00+00:00")
        self.rows = [news(news_summary="新增订单已经公告，交付和回款仍有条件。")]
        self.calls = []
        self.monitor = BriefingMonitor(self.path, lambda: {"news": self.rows, "news_last_scan_at": self.clock.isoformat()},
            calendar=FixtureCalendar(), chart_fetcher=chart, now=lambda: self.clock, narrative_builder=self.reason)
        self.monitor.update_settings({"auto_export_pdf": False})

    def tearDown(self):
        self.monitor.shutdown()
        self.temp.cleanup()

    def reason(self, report, config):
        self.calls.append((copy.deepcopy(report), config))
        return build_narrative(report, AnalysisConfig(mode="rules", model=config.model))

    def done(self, kind):
        job = self.monitor.trigger("CN", kind)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            record = self.monitor.get(job["report_id"])
            if record["status"] not in {"running", "queued"}:
                self.assertIn(record["status"], {"ready", "partial"}, record.get("error"))
                return record
            time.sleep(.01)
        self.fail("Report did not finish")

    def test_reasoning_gets_source_excerpt_and_frozen_report_is_not_rewritten(self):
        from quant_news_monitor.analysis_skills import save_skills
        save_skills(self.monitor.config_store, {'morning': '# 早报', 'close': '# 晚报'}, 'briefing')
        result = self.done("morning")
        report = result["report"]
        self.assertEqual(self.calls[0][0]['analysis_skill'], '# 早报')
        self.assertEqual(report["news"][0]["event_key"], "orders")
        self.assertEqual(report["news"][0]["excerpt"], self.rows[0]["news_summary"])
        self.assertIn("hypothesis", report["narrative"]["reasoning"][0])
        self.assertEqual(report["summary"], report["narrative"]["overview"])
        self.assertIn("新闻样本", report["factual_summary"])
        self.assertEqual(self.calls[0][1].mode, "rules")
        self.rows.clear()
        save_skills(self.monitor.config_store, {'morning': '# 新早报', 'close': '# 新晚报'}, 'briefing')
        self.assertFalse(self.monitor.trigger("CN", "morning")["accepted"])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.monitor.get(result["id"])["report"], report)

    def test_generation_crossing_open_is_late_even_if_inputs_were_preopen(self):
        def slow_reason(report, config):
            result = self.reason(report, config)
            self.clock = instant("2026-11-09T01:31:00+00:00")
            return result
        self.monitor.narrative_builder = slow_reason
        report = self.done("morning")["report"]
        self.assertTrue(report["late"])
        self.assertFalse(report["is_preopen"])
        self.assertEqual(report["generated_at"], self.clock.isoformat())
        self.assertEqual(report["window"]["end"], "2026-11-09T01:00:00+00:00")
        self.assertTrue(any("盘前时段已过" in note for note in report["limitations"]))

    def test_close_includes_overnight_catalysts_and_separates_foreign_background(self):
        self.clock = instant("2026-11-09T07:20:00+00:00")
        self.rows.append(news(market="US", symbol="AAPL", event_key="foreign", news_summary="海外样本公告"))
        report = self.done("close")["report"]
        self.assertEqual(report["window"]["start"], "2026-11-06T07:00:00+00:00")
        self.assertEqual(len(report["news"]), 2)
        self.assertTrue(next(row for row in report["news"] if row["market"] == "US")["background"])
        self.assertEqual(report["focus"][0]["news_count"], 1)

    def test_failed_reasoning_retains_fact_snapshot_with_explicit_fallback(self):
        def fail(*args):
            raise RuntimeError("not written into the report")
        self.monitor.narrative_builder = fail
        report = self.done("morning")["report"]
        self.assertEqual(report["narrative"]["status"], "limited")
        self.assertGreater(report["coverage"]["quote_available"], 0)
        self.assertEqual(len(report["news"]), 1)
        self.assertTrue(any("未成功" in note for note in report["narrative"]["limitations"]))
        self.assertNotIn("not written into the report", json.dumps(report))

    def test_model_input_mutation_cannot_change_factual_prices(self):
        def mutate(report, config):
            result = self.reason(report, config)
            report["quotes"][0]["close"] = -100
            report["news"].clear()
            return result
        self.monitor.narrative_builder = mutate
        report = self.done("morning")["report"]
        self.assertGreater(report["quotes"][0]["close"], 0)
        self.assertEqual(len(report["news"]), 1)


class ExcerptTests(unittest.TestCase):
    def test_future_news_excerpt_is_not_sent_and_unverified_analysis_stays_separate(self):
        rows, _ = select_news([
            news(news_summary="可读原始报道", evidence_status="legacy", analysis_summary="不能当作已核实事实"),
            news(event_key="future", news_summary="未来资料", discovered_at="2026-11-09T02:00:00+00:00")],
            "CN", instant("2026-11-06T07:00:00+00:00"), instant("2026-11-09T01:00:00+00:00"), [])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["excerpt"], "可读原始报道")
        self.assertEqual(rows[0]["signal"], "unknown")
        self.assertNotIn("不能当作已核实事实", rows[0]["analysis"])
