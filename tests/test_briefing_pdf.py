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

from quant_news_monitor.briefing import BriefingMonitor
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
    def test_front_page_labels_historical_close_with_its_actual_date(self):
        from pypdf import PdfReader
        record = frozen_record()
        record["report"]["front_page"] = {"markets": [{
            "label": "上证指数", "status": "partial", "session_date": "2026-11-06",
            "price": 3655.83, "change_pct": -.67, "source": "Yahoo Finance · 历史收盘参考",
        }]}
        with TemporaryDirectory() as directory:
            output = write_briefing_pdf(record, Path(directory) / "fallback.pdf")
            content = "".join(page.extract_text() for page in PdfReader(output).pages)
        for expected in ("2026-11-06", "3,655.83", "历史收盘参考"):
            self.assertIn(expected, content.replace("\n", ""))

    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "PDF extraction check requires pypdf")
    def test_report_renders_market_analysis_sections_and_frozen_narrative_review(self):
        from pypdf import PdfReader

        record = narrative_record()
        report = record["report"]
        report.update(market="GLOBAL", front_page={"markets": [
            {"label": "韩国综合指数", "status": "ready", "session_date": "2026-11-09", "price": 5018.85, "change_pct": -.81}
        ], "market_analysis": [{"text": "收盘分化待核对", "refs": ["Q1"]}]},
            sections=[{"title": "产业与行业动态", "rows": [{"title": "订单公告", "detail": "交付节奏变化", "refs": ["N1"]}]}],
            us_update=[{"title": "美股分时行情", "rows": [{"title": "QQQ 盘前", "detail": "151.00 USD"}]},
                       {"title": "美股已发布财报", "rows": [{"title": "业绩披露样本", "url": "https://example.test/results"}]}],
            narrative_review={"note": "依冻结观点回看", "items": [{
                "origin_date": "2026-11-06", "origin_kind": "morning", "event": "此前订单假说", "sector": "芯片",
                "target": "KR:005930.KS", "name": "三星电子", "signal": "bullish", "validation": "核对先前方向",
                "intraday": {"status": "aligned", "change_pct": 2, "reason": "盘中方向一致", "source": "盘中样本",
                             "source_url": "https://example.test/intraday"},
                "next_day": {"status": "opposed", "change_pct": -1, "reason": "收盘走势反转",
                             "relative_change_pct": -1.5, "benchmark_change_pct": .5, "benchmark_name": "韩国宽基",
                             "benchmark_source": "指数样本", "benchmark_source_url": "https://example.test/benchmark"},
                "week": {"status": "pending", "reason": "一周观察未到期"},
                "followup": [{"title": "订单进展报道", "source": "公司资料", "url": "https://example.test/updates"}],
                "pricing": {"status": "pending", "reason": "等待定价依据"},
            }]}, market_detail={
                "activity": [{"market": "CN", "name": "沪深市场", "session_date": "2026-11-09", "turnover": 900_000_000,
                              "currency": "CNY", "main_net_flow": None, "note": "资金流来源暂缺"}],
                "analysis": [{"text": "量能需要后续交易日验证", "refs": ["Q1"]}],
                "sectors": [{"market": "CN", "name": "半导体板块", "change_pct": 2.3, "rank": 1}],
                "leaders": [{"market": "CN", "name": "龙头样本", "symbol": "600000.SS", "change_pct": 4, "sector": "半导体"}],
            })
        report["narrative"]["hypotheses"] = [{"event": "当前订单公告", "sector": "存储", "signal": "bullish",
                                                  "impact": "供需改善预期", "validation": "交付是否兑现", "refs": ["N1"]}]
        with TemporaryDirectory() as directory:
            output = write_briefing_pdf(record, Path(directory) / "extended.pdf")
            reader = PdfReader(output)
            first = reader.pages[0].extract_text()
            content = "\n".join(page.extract_text() for page in reader.pages)
            urls = [annotation.get_object()["/A"]["/URI"] for page in reader.pages
                    for annotation in page.get("/Annots", []) if "/A" in annotation.get_object()]
        self.assertLess(content.index("韩国综合指数"), content.index("收盘分化待核对"))
        self.assertLess(content.index("收盘分化待核对"), content.index("持仓组合涨跌"))
        for expected in ("产业与行业动态", "交付节奏变化", "当前订单公告", "利好", "供需改善预期", "此前订单假说", "收盘走势反转", "韩国宽基", "-1.50",
                         "一周观察未到期", "订单进展报道", "等待定价依据", "资金流来源暂缺", "量能需要后续交易日验证", "半导体板块", "龙头样本"):
            self.assertIn(expected, content)
        self.assertIn("https://example.test/intraday", urls)
        self.assertIn("https://example.test/results", urls)
        self.assertIn("151.00 USD", content)
        self.assertIn("https://example.test/updates", urls)
        self.assertIn("https://example.test/benchmark", urls)

    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "PDF extraction check requires pypdf")
    def test_global_pdf_contains_four_markets_but_not_full_news_dump(self):
        from pypdf import PdfReader
        record = narrative_record()
        record.update(market="GLOBAL", revision=2)
        report = record["report"]
        report.update(market="GLOBAL", title="全球市场综合早报", markets=[
            {"market": market, "name": name, "phase": "盘前", "quote_session_date": "2026-11-06"}
            for market, name in [("CN", "A股"), ("US", "美股"), ("HK", "港股"), ("KR", "韩股")]])
        report["narrative"]["market_views"] = [
            {"market": market, "summary": name+"主线", "drivers": name+"驱动待验证", "watch": "后续盈利披露", "refs": ["N1"]}
            for market, name in [("CN", "A股"), ("US", "美股"), ("HK", "港股"), ("KR", "韩股")]]
        report["news"] = [dict(report["news"][0], title="未引用的全量新闻"+str(i)) for i in range(200)]
        original = copy.deepcopy(record)
        with TemporaryDirectory() as directory:
            output = write_briefing_pdf(record, Path(directory) / "global.pdf")
            reader = PdfReader(output)
            text = "\n".join(page.extract_text() for page in reader.pages)
            for expected in ("第2版", "A股主线", "美股主线", "港股主线", "韩股主线", "订单更新公告", "行情核对"):
                self.assertIn(expected, text)
            self.assertNotIn("未引用的全量新闻", text)
            for page in reader.pages:
                self.assertAlmostEqual(float(page.mediabox.width) / float(page.mediabox.height), 16 / 9)
            self.assertTrue(reader.outline)
        self.assertEqual(record, original)

    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "PDF extraction check requires pypdf")
    def test_narrative_leads_pdf_and_keeps_reasoning_counterevidence_and_links(self):
        from pypdf import PdfReader
        record = narrative_record()
        untouched = copy.deepcopy(record)
        with TemporaryDirectory() as directory:
            output = write_briefing_pdf(record, Path(directory) / "narrative.pdf")
            with output.open("rb") as stream:
                reader = PdfReader(stream)
                pages = [page.extract_text() for page in reader.pages]
                links = [annotation.get_object()["/A"]["/URI"] for page in reader.pages for annotation in page.get("/Annots", []) if "/A" in annotation.get_object()]
        self.assertEqual(record, untouched)
        content = "".join(pages)
        self.assertIn(record["report"]["narrative"]["headline"], pages[0])
        self.assertNotIn("附录：行情", pages[0])
        for expected in ("传导逻辑", "另一种解释", "反向证据", "如何验证", "持仓对订单兑现", "重点观察", "下一交易日观察什么", "支持主线", "削弱主线", "本次推理的缺口", "叙事引用索引", "[Q1]", "[N1]", "[E1]", "2026-11-09T12:00:00+09:00"):
            self.assertIn(expected, content)
        self.assertIn("https://example.test/news?id=1&kind=notice", links)
        self.assertFalse(any(str(url).startswith("javascript:") for url in links))
        self.assertLess(content.index("如何验证"), content.index("附录：行情"))

    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "PDF extraction check requires pypdf")
    def test_rules_narrative_is_labelled_limited_and_legacy_has_no_added_narrative(self):
        from pypdf import PdfReader
        record = narrative_record()
        record["report"]["narrative"].update(mode="evidence_rules", status="limited")
        record["report"].update(kind="morning")
        with TemporaryDirectory() as directory:
            path = write_briefing_pdf(record, Path(directory) / "limited.pdf")
            with path.open("rb") as stream:
                content = "".join(page.extract_text() for page in PdfReader(stream).pages)
            self.assertIn("有限证据归纳", content)
            self.assertIn("今天验证什么", content)
            path = write_briefing_pdf(frozen_record(), Path(directory) / "legacy.pdf")
            with path.open("rb") as stream:
                legacy = "".join(page.extract_text() for page in PdfReader(stream).pages)
            self.assertNotIn("叙事研判", legacy)
            self.assertNotIn("附录：行情", legacy)

    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "PDF extraction check requires pypdf")
    def test_pdf_keeps_chinese_english_hangul_sections_times_and_safe_links(self):
        from pypdf import PdfReader
        with TemporaryDirectory() as directory:
            output = Path(directory) / "sample.pdf"
            original = frozen_record()
            untouched = copy.deepcopy(original)
            write_briefing_pdf(original, output)
            self.assertEqual(original, untouched)
            with output.open("rb") as stream:
                reader = PdfReader(stream)
                content = "".join(page.extract_text() for page in reader.pages)
                links = [annotation.get_object()["/A"]["/URI"] for page in reader.pages for annotation in page.get("/Annots", []) if "/A" in annotation.get_object()]
            for expected in ("收盘晚报", "English", "삼성전자", "分析依据", "前收盘", "+1.67%", "-1.20%", "新闻与分析证据", "异动记录", "财报日程", "当日盘前观点核对", "数据来源与完整性", "缺失数据与使用边界", "2026-11-09T12:02:00+09:00", "不执行标记", "未接入完整结构化来源"):
                self.assertIn(expected, content)
            self.assertIn("https://example.test/news?id=1&kind=notice", links)
            self.assertIn("https://example.test/investors", links)
            self.assertFalse(any(str(url).startswith("javascript:") for url in links))
            self.assertFalse(list(Path(directory).glob("*.tmp")))

    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "PDF extraction check requires pypdf")
    def test_long_analysis_and_multiple_news_pages_are_not_truncated(self):
        from pypdf import PdfReader
        record = frozen_record()
        record["report"]["focus"][0]["reason"] = "长段分析不应截断，保持分页。" * 300 + "分析结尾标记"
        record["report"]["news"] *= 20
        record["report"]["news"][-1] = {**record["report"]["news"][-1], "title": "最后新闻标记"}
        with TemporaryDirectory() as directory:
            path = write_briefing_pdf(record, Path(directory) / "long.pdf")
            with path.open("rb") as stream:
                reader = PdfReader(stream)
                self.assertGreater(len(reader.pages), 4)
                content = "".join("".join(page.extract_text().split()) for page in reader.pages)
            self.assertIn("分析结尾标记", content)
            self.assertIn("最后新闻标记", content)
            self.assertIn("样本数据仅用于", content)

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

    def test_previous_layout_is_reexported_from_saved_data_without_removing_old_pdf(self):
        report_id = self.insert()
        saved = self.monitor.get(report_id)["report"]
        new_path = self.monitor._pdf_path(self.monitor.get(report_id))
        old_path = new_path.with_name(new_path.name.replace("-slides-v1.pdf", ".pdf"))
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
        self.assertEqual(self.writes[0]["report"], frozen_record()["report"])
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
        self.assertEqual(record["report"], frozen_record()["report"])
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
