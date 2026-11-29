from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from quant_news_monitor.briefing_sentiment import capture
from quant_news_monitor.briefing_pdf import write_briefing_pdf
from test_briefing import MonitorTests, instant
from test_briefing_pdf import frozen_record


def reading():
    return {"score": 59.3, "label": "中性", "mode": "offhours", "as_of": "2026-11-22T06:12:00+00:00",
            "cnn_blend": {"cnn_weight": 20},
            "components": [{"name": "比特币", "weight": 32, "quote_time": "2026-11-22T06:11:56+00:00"}],
            "daily_sentiment": {"cnn": {"score": 9.67, "rating": "极度恐惧", "source_time": "2026-11-20T23:59:52+00:00",
                                       "captured_at": "2026-11-21T23:15:00+00:00", "source_url": "https://edition.cnn.com/markets/fear-and-greed"}}}


class SentimentReportTests(TestCase):
    def test_owner_members_and_mh_reports_use_the_same_public_provider(self):
        from test_hosted import HostedRoutesTests
        fixture = HostedRoutesTests(); fixture.setUp()
        try:
            server = fixture.server
            group = server.accounts.create_group("MH")
            for name, selected_group in (("Guest01", None), ("Harry", group)):
                password = server.accounts.invite(name, selected_group)
                member = server.accounts.authenticate(name, password)
                monitor = server.member_state(member).briefing_monitor
                self.assertIs(monitor.sentiment_snapshot_provider, server.sentiment_snapshot)
            self.assertIs(fixture.state.briefing_monitor.sentiment_snapshot_provider, server.sentiment_snapshot)
        finally:
            fixture.tearDown()

    def test_capture_freezes_both_readings_and_source_times(self):
        current = reading()
        snapshot = capture(lambda: current, instant("2026-11-22T06:12:48+00:00"))
        current["score"] = 99
        current["daily_sentiment"]["cnn"]["score"] = 100
        self.assertEqual(snapshot["market_mood"]["score"], 59.3)
        self.assertEqual(snapshot["cnn"]["score"], 9.67)
        self.assertIn("2026-11-22 14:11:56", snapshot["rows"][0]["detail"])
        self.assertIn("2026-11-21 07:59:52", snapshot["rows"][1]["detail"])
        self.assertIn("极度恐惧", snapshot["rows"][1]["title"])
        self.assertIn("CNN 权重 20%", snapshot["rows"][0]["detail"])

    def test_missing_failure_zero_and_stale_are_explicit(self):
        now = instant("2026-11-22T06:12:48+00:00")
        def failing():
            raise OSError("offline")
        for provider in (None, failing):
            result = capture(provider, now)
            self.assertIn("数据不足", result["rows"][0]["title"])
            self.assertIn("暂无数据", result["rows"][1]["title"])
        current = reading()
        current["score"] = 0
        current["daily_sentiment"]["cnn"].update(score=0, stale=True)
        result = capture(lambda: current, now)
        self.assertIn("0.0 / 100", result["rows"][0]["title"])
        self.assertIn("0.00 / 100", result["rows"][1]["title"])
        self.assertIn("已过期", result["rows"][1]["detail"])

    def test_morning_and_evening_global_and_single_market_persist_each_edition(self):
        fixture = MonitorTests(); fixture.setUp()
        monitor = fixture.monitor
        monitor.update_settings({"auto_export_pdf": False})
        current = reading()
        monitor.sentiment_snapshot_provider = lambda: current
        try:
            for market in ("GLOBAL", "CN"):
                for kind in ("morning", "close"):
                    with self.subTest(market=market, kind=kind):
                        fixture.clock = instant("2026-11-09T11:00:00+00:00")
                        current["score"] = 59.3
                        first = fixture.done(monitor.trigger(market, kind))
                        self.assertIn(first["status"], ("ready", "partial"), first.get("error"))
                        fixture.clock += timedelta(minutes=5)
                        current["score"] = 70
                        second = fixture.done(monitor.trigger(market, kind, refresh=True))
                        self.assertEqual(second["report"]["sentiment_snapshot"]["market_mood"]["score"], 70)
                        saved = monitor.get(first["id"])["report"]["sentiment_snapshot"]
                        self.assertEqual(saved["market_mood"]["score"], 59.3)
                        self.assertEqual(saved["captured_at"], first["report"]["window"]["end"])
        finally:
            monitor._executor.shutdown(wait=True)
            fixture.tearDown()

    def test_pdf_contains_frozen_values_and_embedded_kai_font(self):
        from pypdf import PdfReader
        record = frozen_record()
        record["report"]["sentiment_snapshot"] = capture(reading, instant("2026-11-22T06:12:48+00:00"))
        with TemporaryDirectory() as root:
            for front in (False, True):
                if front:
                    record["report"]["front_page"] = {"markets": []}
                path = write_briefing_pdf(record, Path(root) / f"{front}.pdf")
                reader = PdfReader(path)
                text = "".join(page.extract_text() for page in reader.pages)
                for value in ("生成时情绪快照", "59.3", "9.67", "2026-11-22 14:12:48", "2026-11-21 07:59:52"):
                    self.assertIn(value, text)
                fonts = [font.get_object() for page in reader.pages for font in page["/Resources"]["/Font"].get_object().values()]
                kai = [font for font in fonts if "Kai" in str(font.get("/BaseFont"))]
                self.assertTrue(kai, [font.get("/BaseFont") for font in fonts])
                self.assertTrue(all("/FontFile2" in font["/FontDescriptor"] for font in kai))
