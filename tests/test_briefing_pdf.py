import copy
import importlib.util
import json
import sqlite3
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from quant_news_monitor.briefing import BriefingMonitor, data_gaps
from quant_news_monitor.briefing_pdf import write_briefing_pdf
from quant_news_monitor.market_sessions import Session


def frozen_record():
    return {
        "id": "fixture-report", "market": "KR", "kind": "close", "session_date": "2026-11-09", "status": "partial",
        "report": {
            "title": "韩股 · 收盘晚报", "market": "KR", "kind": "close", "session_date": "2026-11-09",
            "generated_at": "2026-11-09T07:00:00+00:00", "late": False,
            "window": {"start": "2026-11-09T00:00:00+00:00", "end": "2026-11-09T07:00:00+00:00", "timezone": "Asia/Seoul"},
            "summary": "冻结报告样本：中文、English 与 삼성전자。未接入的数据明确标示，不补零。",
            "coverage": {"target_total": 1, "quote_total": 2, "quote_available": 1, "news_total": 1},
            "focus": [{"name": "三星电子 삼성전자", "symbol": "005930.KS", "market": "KR", "role": "holding", "signal": "mixed", "reason": "订单增长与成本压力并存；<img src='https://invalid.test/x'>为字面文字。", "news_count": 1}],
            "quotes": [
                {"market": "KR", "symbol": "005930.KS", "name": "三星电子 삼성전자", "role": "holding", "in_whitelist": True, "session_date": "2026-11-09", "close": 61000, "previous_close": 60000, "change_pct": 1.6667, "currency": "KRW", "status": "ready", "source": "公开行情样本", "source_url": "https://example.test/history?symbol=005930.KS&window=2026-11-09", "as_of": "2026-11-09T06:30:00+00:00", "source_quote_at": "2026-11-09T06:31:00+00:00"},
                {"market": "US", "symbol": "AAPL", "name": "Apple Inc.", "role": "overseas", "session_date": "2026-11-06", "close": None, "previous_close": None, "change_pct": None, "status": "unavailable", "reason": "收盘时点未核实", "source": "Yahoo Finance", "source_url": "https://example.test/long/" + "source-evidence/" * 20},
            ],
            "news": [{"market": "KR", "symbol": "005930.KS", "title": "公司订单更新 <b>不执行标记</b>", "source": "公告样本", "url": "https://example.test/news?id=1&kind=notice", "published_at": "2026-11-09T03:00:00+00:00", "discovered_at": "2026-11-09T03:01:00+00:00", "analyzed_at": "2026-11-09T03:02:00+00:00", "signal": "bullish", "score": .6, "analysis": "订单扩张，利润兑现仍需观察。", "event_type": "order", "related": True, "background": False}],
            "events": [{"market": "KR", "symbol": "005930.KS", "name": "三星电子", "detected_at": "2026-11-09T04:00:00+00:00", "change_pct": -1.2, "reason_summary": "异动与事件同时出现，不代表已证明因果。", "evidence_source": "公告证据", "evidence_url": "javascript:alert(1)", "evidence_published_at": "2026-11-09T03:00:00+00:00"}],
            "earnings": [{"symbol": "AAPL", "name": "Apple", "earnings_date": "2026-11-10", "session": "after_close", "date_status": "confirmed", "date_conflict": False, "sources": [{"name": "公司投资者关系", "date": "2026-11-10", "url": "https://example.test/investors"}]}],
            "review": {"session_date": "2026-11-09", "status": "ready", "note": "方向核对不是收益预测准确率。", "checked": 1, "matched": 1, "items": [{"name": "三星电子", "symbol": "005930.KS", "signal": "bullish", "change_pct": 1.6667, "matched": True, "status": "checked"}]},
            "sources": [{"name": "市场广度/资金流/宏观日历", "status": "unavailable", "as_of": None, "note": "未接入完整结构化来源"}],
            "limitations": ["公开源可能延迟。", "样本数据仅用于 PDF 验证，不是实际市场报告。"],
        },
    }


def narrative_record():
    record = frozen_record()
    record["report"]["title"] = "韩股 · 叙事研判排版示例（合成数据）"
    record["report"]["narrative"] = {
        "version": 1, "mode": "model", "status": "ready",
        "headline": "订单预期改善，但利润兑现仍是主线的验证点",
        "overview": "合成样例：样本公司收涨，同时有订单扩张公告。较有依据的解释是市场开始交易未来收入改善；但订单规模不直接等于利润，成本压力和估值变化仍可能影响股价。这是一项待验证的驱动假说，不能据一个样本认定整个韩股市场转强。",
        "reasoning": [{
            "phenomenon": "样本公司收涨，公告披露新增订单；日内也出现过回落。",
            "hypothesis": "订单改善可能抬高收入预期",
            "mechanism": "新增订单若能按期交付，可能提高未来收入可见度；只有毛利率和回款同步改善，收入预期才可能转化为利润。",
            "supporting_refs": ["Q1", "N1"], "contrary_refs": ["E1"],
            "alternative": "价格上涨也可能来自估值修复；目前没有完整板块成交和资金流数据，无法排除这一解释。",
            "validation": "跟踪后续订单交付、毛利率与公告后的相对表现；若收入增加而利润承压，当前解释就需下调。",
        }],
        "portfolio": [{"target": "KR:005930.KS", "implication": "持仓对订单兑现有直接敞口，但不能把本次上涨当作利润已兑现。", "watch": "关注经营披露与成本变化是否一致。", "refs": ["N1"]}],
        "watchpoints": [{"condition": "后续经营更新与价格反应是否同向", "confirms": "交付改善且毛利率稳定，支持收入传到利润的假说。", "weakens": "订单延迟或毛利率下降，会削弱主线。", "refs": ["N1"]}],
        "limitations": ["这是合成数据的排版与逻辑示例，不是实际市场判断。", "板块广度、资金流缺失，不能解释全市场资金轮动。"],
        "evidence": [
            {"id": "Q1", "kind": "quote", "label": "样本公司已完成收盘", "market": "KR", "symbol": "005930.KS", "as_of": "2026-11-09T06:30:00+00:00", "url": "https://example.test/history"},
            {"id": "N1", "kind": "news", "label": "订单更新公告", "market": "KR", "symbol": "005930.KS", "as_of": "2026-11-09T03:00:00+00:00", "url": "https://example.test/news?id=1&kind=notice"},
            {"id": "E1", "kind": "event", "label": "日内回落记录 <img src=x>", "market": "KR", "symbol": "005930.KS", "as_of": "2026-11-09T04:00:00+00:00", "url": "javascript:alert(1)"},
        ],
    }
    return record


class PdfRenderTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "PDF extraction check requires pypdf")
    def test_frozen_movement_verification_keeps_baseline_and_linked_counterevidence(self):
        from quant_news_monitor.movement_assessment import reverse_verifications
        record = self.market_record()
        target = dict(market="US", symbol="NVDA")
        movement = dict(target, name="英伟达", detected_at="2026-11-09T05:10:00Z", price=110, change_pct=10)
        news = [dict(target, source="公司公告", title=title, url="https://example.test/"+key,
                     published_at=f"2026-11-09T{hour}:00:00Z", evidence_status="supported",
                     score=score, analysis_summary="本期公告") for title, key, hour, score in (
                         ("新增订单", "orders", "03", .8), ("订单延期", "delay", "04", -.5),
                         ("后续说明", "follow", "06", .6))]
        report = record["report"]
        report["reverse_verifications"] = reverse_verifications([movement], news, cutoff=report["window"]["end"])
        untouched = copy.deepcopy(record)
        reader = self.read_pdf(record)
        text = "".join("".join(page.extract_text().split()) for page in reader.pages)
        for expected in ("异动反推验证", "隐含基准100.0000", "-9.09%", "新增订单", "反证", "订单延期",
                         "后发消息不能解释此前异动", "后续说明"):
            self.assertIn(expected, text)
        links = {str(annotation.get_object()["/A"]["/URI"]) for page in reader.pages
                 for annotation in page.get("/Annots", []) if "/A" in annotation.get_object()
                 and "/URI" in annotation.get_object()["/A"]}
        self.assertTrue({row["url"] for row in news} <= links)
        self.assertLessEqual(len(reader.pages), 3)
        self.assertEqual(record, untouched)

    def market_record(self, kind="close"):
        record = narrative_record()
        record.update(market="GLOBAL", kind=kind, revision=2)
        report = record["report"]
        report.update(market="GLOBAL", kind=kind, title="全球市场综合" + ("早报" if kind == "morning" else "晚报"))
        report["front_page"] = {
            "markets": [
                {"label": name, "market": market, "symbol": symbol, "price": price, "change_pct": change,
                 "session_date": "2026-11-09", "status": "ready", "source": "冻结行情",
                 "source_url": "https://example.test/quotes/" + market}
                for name, market, symbol, price, change in [
                    ("沪深300", "CN", "000300.SS", 4000.25, 1.24),
                    ("恒生指数", "HK", "^HSI", 21000.75, -.65),
                    ("标普500", "US", "^GSPC", 6000.5, 2.1),
                    ("韩国综合指数", "KR", "^KS11", 3000.1, -.3),
                ]
            ],
            "events": [{
                "title": "美联储宣布降息25个基点", "summary": "融资成本下降，银行和地产板块受到关注。",
                "source": "央行公告", "url": "https://example.test/fed",
                "published_at": "2026-11-09T03:00:00+00:00",
            }],
        }
        return record

    def read_pdf(self, record):
        from io import BytesIO
        from pypdf import PdfReader
        with TemporaryDirectory() as directory:
            path = write_briefing_pdf(record, Path(directory) / "report.pdf")
            self.assertFalse(list(Path(directory).glob("*.tmp")))
            return PdfReader(BytesIO(path.read_bytes()))

    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "PDF extraction check requires pypdf")
    def test_first_page_is_market_information_not_a_separate_cover(self):
        record = self.market_record()
        untouched = copy.deepcopy(record)
        reader = self.read_pdf(record)
        first = "".join(reader.pages[0].extract_text().split())
        for expected in ("沪深300", "恒生指数", "标普500", "韩国综合指数", "4,000.25", "6,000.5", "+1.24%", "-0.65%"):
            self.assertIn(expected, first)
        self.assertGreaterEqual(len(reader.pages), 2)
        self.assertLessEqual(len(reader.pages), 3)
        for page in reader.pages:
            self.assertAlmostEqual(float(page.mediabox.width) / float(page.mediabox.height), 16 / 9)
        self.assertEqual(record, untouched)

    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "PDF extraction check requires pypdf")
    def test_morning_prioritizes_overnight_us_and_evening_prioritizes_local_markets(self):
        for kind, earlier, later in (("morning", "标普500", "沪深300"), ("close", "沪深300", "标普500")):
            with self.subTest(kind=kind):
                reader = self.read_pdf(self.market_record(kind))
                first = "".join(reader.pages[0].extract_text().split())
                self.assertLess(first.index(earlier), first.index(later))

    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "PDF extraction check requires pypdf")
    def test_historical_quote_dates_and_missing_values_remain_truthful(self):
        record = self.market_record()
        record["report"]["front_page"]["markets"] = [
            {"label": "历史收盘样本", "market": "CN", "status": "partial", "session_date": "2026-11-06",
             "price": 3655.83, "change_pct": -.67, "source": "历史收盘参考"},
            {"label": "道琼斯指数", "market": "US", "status": "unavailable", "session_date": None,
             "price": None, "change_pct": None, "source": "行情源"},
        ]
        reader = self.read_pdf(record)
        first = "".join(reader.pages[0].extract_text().split())
        for expected in ("2026-11-06", "3,655.83", "-0.67%", "历史收盘参考", "道琼斯指数", "—"):
            self.assertIn(expected, first)
        self.assertNotIn("0.00%", first)

    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "PDF extraction check requires pypdf")
    def test_frozen_scores_data_times_and_embedded_kai_font_share_market_page(self):
        record = self.market_record()
        record["report"]["sentiment_snapshot"] = {
            "market_mood": {"score": 59.3, "label": "中性", "as_of": "2026-11-09T06:45:12+00:00"},
            "cnn": {"score": 9.67, "rating": "极度恐惧", "source_time": "2026-11-08T23:59:52+00:00"},
        }
        untouched = copy.deepcopy(record)
        reader = self.read_pdf(record)
        first = "".join(reader.pages[0].extract_text().split())
        for expected in ("59.3", "9.67", "2026-11-09", "14:45:12", "07:59:52", "CNN"):
            self.assertIn(expected, first)
        fonts = [font.get_object() for page in reader.pages for font in page["/Resources"]["/Font"].get_object().values()]
        kai = [font for font in fonts if "Kai" in str(font.get("/BaseFont"))]
        self.assertTrue(kai, [font.get("/BaseFont") for font in fonts])
        self.assertTrue(all("/FontFile2" in font["/FontDescriptor"] for font in kai))
        self.assertEqual(record, untouched)

    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "PDF extraction check requires pypdf")
    def test_sources_are_clickable_but_unsafe_urls_are_never_pdf_links(self):
        record = self.market_record()
        record["report"]["front_page"]["events"].append({
            "title": "央行宣布调整政策利率", "summary": "政策变化影响融资条件。",
            "source": "不安全链接样本", "url": "javascript:alert(1)",
            "published_at": "2026-11-09T04:00:00+00:00",
        })
        reader = self.read_pdf(record)
        content = "".join(page.extract_text() for page in reader.pages)
        links = [str(annotation.get_object()["/A"]["/URI"]) for page in reader.pages
                 for annotation in page.get("/Annots", []) if "/A" in annotation.get_object()
                 and "/URI" in annotation.get_object()["/A"]]
        self.assertIn("美联储宣布降息", content)
        self.assertIn("央行公告", content)
        self.assertIn("https://example.test/fed", links)
        self.assertFalse(any(url.startswith("javascript:") for url in links))

    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "PDF extraction check requires pypdf")
    def test_reverse_reasoning_retains_alternative_validation_and_chronology_limit(self):
        record = self.market_record()
        narrative = record["report"]["narrative"]
        narrative["reasoning"] = [{
            "hypothesis": "订单改善抬高盈利预期",
            "phenomenon": "股价已经先行上涨。",
            "mechanism": "订单改善可支持收入预期，但公告晚于收盘，不能解释此前涨幅。",
            "alternative": "估值修复也可能造成上涨。",
            "validation": "核对交付、毛利率与后续相对收益。",
            "supporting_refs": ["N1"], "contrary_refs": ["E1"],
        }]
        narrative["evidence"] = [
            {"id": "N1", "kind": "news", "label": "收盘后订单公告", "source": "公司公告",
             "as_of": "2026-11-09T06:45:00+00:00", "url": "https://example.test/after-close-order"},
            {"id": "E1", "kind": "event", "label": "盘中回落", "as_of": "2026-11-09T04:00:00+00:00",
             "url": "javascript:alert(1)"},
        ]
        untouched = copy.deepcopy(record)
        reader = self.read_pdf(record)
        content = "".join("".join(page.extract_text().split()) for page in reader.pages)
        for expected in ("订单改善抬高盈利预期", "公告晚于收盘", "不能解释此前涨幅", "估值修复", "交付", "毛利率"):
            self.assertIn(expected, content)
        links = [str(annotation.get_object()["/A"]["/URI"]) for page in reader.pages
                 for annotation in page.get("/Annots", []) if "/A" in annotation.get_object()
                 and "/URI" in annotation.get_object()["/A"]]
        self.assertIn("https://example.test/after-close-order", links)
        self.assertFalse(any(url.startswith("javascript:") for url in links))
        self.assertLessEqual(len(reader.pages), 3)
        self.assertEqual(record, untouched)

    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "PDF extraction check requires pypdf")
    def test_only_completed_checks_known_at_report_cutoff_are_visible(self):
        record = self.market_record()
        completed = {
            "origin_date": "2026-11-06", "origin_kind": "morning", "event": "订单回看已完成",
            "target": "KR:005930.KS", "signal": "bullish",
            "next_day": {"status": "opposed", "change_pct": -1.5, "session_date": "2026-11-09",
                         "as_of": "2026-11-09T06:55:00+00:00", "source": "冻结收盘核对",
                         "reason": "收盘走势与原判断方向相反",
                         "source_url": "https://example.test/completed-check"},
            "week": {"status": "pending", "reason": "一周检查尚未到期"},
        }
        future = copy.deepcopy(completed)
        future["event"] = "未来验证不得提前展示"
        future["target"] = "US:FUTURE-CHECK"
        future["next_day"]["as_of"] = "2026-11-09T08:00:00+00:00"
        record["report"]["narrative_review"] = {"items": [completed, future] + [
            {"event": "未到期回看不展示", "target": "US:PENDING-CHECK", "week": {"status": "pending", "reason": "等待第五个交易日"}}
        ] * 60}
        untouched = copy.deepcopy(record)
        reader = self.read_pdf(record)
        content = "".join("".join(page.extract_text().split()) for page in reader.pages)
        self.assertIn("KR:005930.KS", content)
        self.assertIn("收盘走势与原判断方向相反", content)
        self.assertIn("-1.50%", content)
        for excluded in ("US:FUTURE-CHECK", "US:PENDING-CHECK", "一周检查尚未到期"):
            self.assertNotIn(excluded, content)
        self.assertLessEqual(len(reader.pages), 3)
        self.assertEqual(record, untouched)

    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "PDF extraction check requires pypdf")
    def test_long_archive_does_not_expand_digest_or_mutate_saved_information(self):
        record = self.market_record()
        report = record["report"]
        report["front_page"]["events"] = [{
            "title": f"央行宣布政策调整第{i}项",
            "summary": "利率变化影响企业融资成本和资产估值。" * 40,
            "source": "央行公告", "url": f"https://example.test/policy/{i}",
            "published_at": "2026-11-09T03:00:00+00:00",
        } for i in range(30)]
        report["news"] = [{**report["news"][0], "title": "完整档案新闻标记" + str(i)} for i in range(200)]
        report["narrative_review"] = {"items": [{"event": "历史验证档案标记", "week": {"status": "pending"}}] * 60}
        report["narrative"]["reasoning"] = [{
            "hypothesis": f"反推链编号{i}：盈利预期影响价格",
            "phenomenon": "价格已先行上涨，等待盈利验证。",
            "mechanism": "该解释受公告时序限制。" + "订单到利润仍取决于交付和成本。" * 100,
            "alternative": "估值变化也可能解释上涨。", "validation": "观察后续盈利披露。",
            "supporting_refs": ["N1"],
        } for i in range(30)]
        report["sections"] = [{"title": "历史原始档案", "rows": [{"title": "原始档案结尾标记", "detail": "冗长分析。" * 2000}]}]
        untouched = copy.deepcopy(record)
        reader = self.read_pdf(record)
        content = "".join(page.extract_text() for page in reader.pages)
        self.assertLessEqual(len(reader.pages), 3)
        self.assertLessEqual(content.count("央行宣布政策调整第"), 5)
        self.assertIn("反推链编号", content)
        self.assertLessEqual(content.count("反推链编号"), 3)
        for excluded in ("完整档案新闻标记", "历史验证档案标记", "原始档案结尾标记", "叙事引用索引"):
            self.assertNotIn(excluded, content)
        self.assertEqual(record, untouched)
        # Paragraph origins must stay on the page even with deliberately long input.
        for page in reader.pages:
            width, height = float(page.mediabox.width), float(page.mediabox.height)
            def visit(text, cm, tm, font, size):
                if not text.strip():
                    return
                x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
                y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
                self.assertGreaterEqual(x, -1)
                self.assertLessEqual(x, width + 1)
                self.assertGreaterEqual(y, -1)
                self.assertLessEqual(y, height + 1)
            page.extract_text(visitor_text=visit)

    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "PDF extraction check requires pypdf")
    def test_optional_page_is_not_created_for_empty_watchlists_or_portfolios(self):
        record = self.market_record()
        report = record["report"]
        report.pop("narrative")
        report["earnings"] = []
        report["front_page"]["portfolios"] = []
        report["market_detail"] = {"sectors": []}
        reader = self.read_pdf(record)
        self.assertLessEqual(len(reader.pages), 2)
        self.assertIn("沪深300", reader.pages[0].extract_text())

    def test_missing_font_and_write_error_leave_no_partial_pdf(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "sample.pdf"
            with patch("quant_news_monitor.briefing_pdf._font_paths", return_value=[]):
                with self.assertRaisesRegex(ValueError, "中文字体"):
                    write_briefing_pdf(frozen_record(), path)
            self.assertFalse(path.exists())
            path.write_bytes(b"previous PDF")
            def fail(record, output):
                output.write_bytes(b"partial")
                raise OSError("disk full")
            with patch("quant_news_monitor.briefing_pdf._write", side_effect=fail):
                with self.assertRaisesRegex(OSError, "disk full"):
                    write_briefing_pdf(frozen_record(), path)
            self.assertEqual(path.read_bytes(), b"previous PDF")
            self.assertFalse(list(Path(directory).glob("*.tmp")))


class PdfMonitorTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.config = Path(self.temp.name) / "config.json"
        self.config.write_text(json.dumps({"storage": {"database": "data/news.db"}}), encoding="utf-8")
        self.writes = []
        self.monitor = self.new_monitor()

    def new_monitor(self):
        return BriefingMonitor(self.config, lambda: {}, now=lambda: datetime(2026, 11, 9, 7, tzinfo=timezone.utc), pdf_writer=self.writer)

    def writer(self, record, path):
        self.writes.append(copy.deepcopy(record))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"%PDF-1.7 fixture")

    def tearDown(self):
        self.monitor.shutdown()
        self.temp.cleanup()

    def insert(self, record=None):
        record = record or frozen_record()
        with self.monitor._db() as db:
            db.execute("INSERT INTO briefing_reports (id,market,kind,session_date,status,created_at,payload) VALUES (?,?,?,?,?,?,?)", (record["id"], record["market"], record["kind"], record["session_date"], record["status"], "2026-11-09T07:00:00+00:00", json.dumps(record["report"], ensure_ascii=False)))
        return record["id"]

    def done(self, report_id):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            record = self.monitor.get(report_id)
            if record["pdf"]["status"] in {"ready", "failed"} and not self.monitor.snapshot()["runtime"]["pdf_active_ids"]:
                return record
            time.sleep(.01)
        self.fail("PDF task did not finish")

    def assert_frozen_report(self, report):
        expected = frozen_record()["report"]
        self.assertTrue(report["reverse_verifications_derived"])
        check, = report["reverse_verifications"]
        self.assertEqual(check["symbol"], expected["events"][0]["symbol"])
        self.assertEqual(check["evidence"][0]["url"], expected["news"][0]["url"])
        self.assertIsNone(check["reference_price"])  # No intraday price in this archive.
        self.assertEqual(check["status"], "insufficient")
        original = {k: v for k, v in report.items() if k not in {"reverse_verifications", "reverse_verifications_derived"}}
        self.assertEqual(original, {**expected, "data_gaps": data_gaps(expected)})

    def test_previous_layout_is_reexported_from_saved_data_without_removing_old_pdf(self):
        report_id = self.insert()
        saved = self.monitor.get(report_id)["report"]
        new_path = self.monitor._pdf_path(self.monitor.get(report_id))
        old_path = new_path.with_name(new_path.name.replace("-digest-v3.pdf", "-digest-v2.pdf"))
        old_path.parent.mkdir(parents=True, exist_ok=True)
        old_path.write_bytes(b"previous-layout")
        with self.monitor._db() as db:
            db.execute("INSERT INTO briefing_pdf_exports VALUES (?,'ready',?,NULL,?)",
                       (report_id, old_path.name, "2026-11-09T07:01:00+00:00"))
        self.assertEqual(self.monitor.get(report_id)["pdf"]["status"], "not_exported")
        self.assertTrue(self.monitor.export_pdf(report_id)["accepted"])
        result = self.done(report_id)
        self.assertEqual(result["pdf"]["status"], "ready")
        self.assertEqual(result["report"], saved)
        self.assertEqual(old_path.read_bytes(), b"previous-layout")
        self.assertEqual(self.writes[0]["report"], saved)
        self.assertTrue(new_path.is_file())

    def test_manual_export_uses_frozen_record_and_survives_restart(self):
        report_id = self.insert()
        self.assertTrue(self.monitor.settings()["auto_export_pdf"])
        self.assertEqual(self.monitor.get(report_id)["pdf"]["status"], "not_exported")
        self.assertTrue(self.monitor.export_pdf(report_id)["accepted"])
        record = self.done(report_id)
        self.assertEqual(record["pdf"]["status"], "ready")
        self.assert_frozen_report(self.writes[0]["report"])
        self.assertFalse(self.monitor.export_pdf(report_id)["accepted"])
        self.assertEqual(self.monitor.pdf_file(report_id).parent, self.monitor.path.parent / "reports/2026/11")
        self.assertEqual(self.monitor.snapshot()["reports"][0]["pdf"], record["pdf"])
        self.monitor.shutdown()
        self.monitor = self.new_monitor()
        self.assertEqual(self.monitor.get(report_id)["pdf"], record["pdf"])
        self.assertTrue(self.monitor.pdf_file(report_id).is_file())

    def test_export_is_async_and_duplicate_requests_do_not_write_twice(self):
        report_id = self.insert()
        running, release = threading.Event(), threading.Event()
        def waiting(record, path):
            running.set()
            release.wait(3)
            self.writer(record, path)
        self.monitor.pdf_writer = waiting
        try:
            self.assertTrue(self.monitor.export_pdf(report_id)["accepted"])
            self.assertTrue(running.wait(2))
            self.assertEqual(self.monitor.get(report_id)["pdf"]["status"], "running")
            self.assertFalse(self.monitor.export_pdf(report_id)["accepted"])
        finally:
            release.set()
        self.done(report_id)
        self.assertEqual(len(self.writes), 1)

    def test_failure_is_independent_of_report_and_can_retry(self):
        report_id = self.insert()
        self.monitor.pdf_writer = lambda *args: (_ for _ in ()).throw(OSError("磁盘写入失败"))
        self.monitor.export_pdf(report_id)
        record = self.done(report_id)
        self.assertEqual(record["status"], "partial")
        self.assert_frozen_report(record["report"])
        self.assertEqual(record["pdf"]["status"], "failed")
        self.assertIn("磁盘", record["pdf"]["error"])
        with self.assertRaises(FileNotFoundError):
            self.monitor.pdf_file(report_id)
        self.monitor.pdf_writer = self.writer
        self.assertTrue(self.monitor.export_pdf(report_id)["accepted"])
        self.assertEqual(self.done(report_id)["pdf"]["status"], "ready")

    def test_missing_pdf_after_migration_is_truthful_and_regenerated(self):
        report_id = self.insert()
        self.monitor.export_pdf(report_id)
        self.done(report_id)
        self.monitor.pdf_file(report_id).unlink()
        self.assertEqual(self.monitor.get(report_id)["pdf"]["status"], "failed")
        self.assertEqual(self.monitor.snapshot()["reports"][0]["pdf"]["status"], "failed")
        with self.assertRaises(FileNotFoundError):
            self.monitor.pdf_file(report_id)
        self.assertTrue(self.monitor.export_pdf(report_id)["accepted"])
        self.assertEqual(self.done(report_id)["pdf"]["status"], "ready")

    def test_settings_are_boolean_persisted_and_manual_works_when_auto_off(self):
        self.monitor.update_settings({"auto_export_pdf": False})
        self.monitor.shutdown()
        self.monitor = self.new_monitor()
        self.assertFalse(self.monitor.settings()["auto_export_pdf"])
        with self.assertRaises(ValueError):
            self.monitor.update_settings({"auto_export_pdf": 1})
        report_id = self.insert()
        self.monitor.export_pdf(report_id)
        self.assertEqual(self.done(report_id)["pdf"]["status"], "ready")

    def test_incomplete_export_is_failed_on_restart_and_retryable(self):
        report_id = self.insert()
        with self.monitor._db() as db:
            db.execute("INSERT INTO briefing_pdf_exports VALUES (?,'running',NULL,NULL,NULL)", (report_id,))
        self.monitor.shutdown()
        self.monitor = self.new_monitor()
        self.assertEqual(self.monitor.get(report_id)["pdf"]["status"], "failed")
        self.monitor.export_pdf(report_id)
        self.assertEqual(self.done(report_id)["pdf"]["status"], "ready")

    def test_unknown_and_unfinished_reports_cannot_export(self):
        with self.assertRaises(KeyError):
            self.monitor.export_pdf("missing")
        record = frozen_record(); record["status"] = "running"
        report_id = self.insert(record)
        with self.assertRaises(ValueError):
            self.monitor.export_pdf(report_id)
        with self.assertRaises(FileNotFoundError):
            self.monitor.pdf_file(report_id)

    def test_generated_report_is_automatically_exported_but_disabled_is_not(self):
        day = datetime(2026, 11, 9, tzinfo=timezone.utc)
        class Calendar:
            def session(self, market, session_date):
                return Session(market, session_date, day, day + timedelta(hours=6.5), "fixture")
            def previous(self, market, session_date):
                prior = datetime.combine(session_date - timedelta(days=1), datetime.min.time(), timezone.utc)
                return Session(market, prior.date(), prior, prior + timedelta(hours=6.5), "fixture")
        self.monitor.calendar = Calendar()
        self.monitor._quotes = lambda jobs: []
        result = self.monitor.trigger("KR", "close")
        self.assertEqual(self.done(result["report_id"])["pdf"]["status"], "ready")
        self.monitor.update_settings({"auto_export_pdf": False})
        result = self.monitor.trigger("HK", "close")
        deadline = time.monotonic() + 5
        while self.monitor.snapshot()["runtime"]["running"] and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertEqual(self.monitor.get(result["report_id"])["status"], "partial")
        self.assertEqual(self.monitor.get(result["report_id"])["pdf"]["status"], "not_exported")


if __name__ == "__main__":
    unittest.main()
