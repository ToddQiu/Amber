from copy import deepcopy
from unittest import TestCase

from quant_news_monitor.briefing_digest import build_digest


def report():
    return {"kind": "morning", "session_date": "2026-11-29", "generated_at": "2026-11-29T00:30:00Z",
            "window": {"start": "2026-11-28T00:00:00Z", "end": "2026-11-29T00:30:00Z"},
            "markets": [{"market": x, "phase": "休市"} for x in ("CN", "US", "HK", "KR")],
            "front_page": {"markets": [{"market": m, "symbol": m, "label": m, "price": 2000,
                                        "change_pct": p, "session_date": "2026-11-27", "source": "来源"}
                                       for m, p in (("CN", 1), ("US", 2), ("HK", -1), ("KR", 0))]},
            "sentiment_snapshot": {"market_mood": {"score": 0, "label": "偏空", "as_of": "2026-11-29T00:29:00Z"},
                                   "cnn": {"score": None, "source_time": "2026-11-27T23:00:00Z"}}}


class BriefingDigestTests(TestCase):
    def test_morning_and_evening_market_order_and_old_session_dates(self):
        raw = report()
        morning = build_digest(raw)
        self.assertEqual([r["name"] for r in morning["markets"]], ["US", "CN", "HK", "KR"])
        self.assertEqual(morning["market_title"], "隔夜行情")
        self.assertIn("休市", morning["market_note"])
        self.assertTrue(all("2026-11-27" in r["meta"] and "最近收盘" in r["meta"] for r in morning["markets"]))
        raw["kind"] = "close"
        evening = build_digest(raw)
        self.assertEqual([r["name"] for r in evening["markets"]], ["CN", "HK", "KR", "US"])
        self.assertEqual(evening["market_title"], "今日行情")

    def test_missing_values_do_not_become_zero_and_real_zero_is_preserved(self):
        raw = report()
        raw["front_page"]["markets"][0].update(price=None, change_pct=None)
        result = build_digest(raw)
        self.assertEqual(result["markets"][1]["value"], "—")
        self.assertEqual(result["markets"][1]["change"], "")
        self.assertEqual(result["markets"][-1]["change"], "（+0.00%）")
        self.assertEqual(result["metrics"][0]["value"], "0.0")
        self.assertEqual(result["metrics"][1]["value"], "—")
        self.assertIn("2026-11-29 08:29", result["metrics"][0]["meta"])

    def test_frozen_input_unchanged_and_every_display_cell_is_string(self):
        raw = report()
        before = deepcopy(raw)
        result = build_digest(raw)
        self.assertEqual(raw, before)
        for key in ("markets", "assets", "metrics", "events", "watchpoints", "portfolios", "sectors", "reasoning", "reviews"):
            for item in result[key]:
                self.assertTrue(all(isinstance(value, str) for value in item.values()), (key, item))

    def test_news_window_deduplication_limits_and_lifestyle_filter(self):
        raw = report()
        base = {"title": "央行宣布下调利率", "summary": "利率从3%降至2.75%。", "published_at": "2026-11-28T02:00:00Z", "source": "央行", "url": "https://example.test/rate"}
        raw["front_page"]["events"] = [base, {**base, "url": base["url"] + "?utm_source=reader"},
            {**base, "title": "NVIDIA餐厅纪念牌匾恢复", "url": "https://example.test/life"},
            {**base, "title": "The Federal Reserve cuts the federal funds rate during recessions", "url": "https://example.test/explainer"},
            {**base, "title": "早于窗口", "published_at": "2026-11-27T02:00:00Z"},
            {**base, "title": "晚于截稿", "published_at": "2026-11-29T02:00:00Z"},
            *[{**base, "title": f"第{i}项不同的重要事件{x}", "summary": "有具体数字的分析。" * 50, "url": f"https://example.test/{i}"} for i, x in enumerate(("能源供给", "半导体订单", "银行业并购", "失业率报告", "港口关闭", "货币政策"))]]
        result = build_digest(raw)
        self.assertEqual(len(result["events"]), 5)
        self.assertEqual(sum(r["title"] == base["title"] for r in result["events"]), 1)
        self.assertNotIn("牌匾", str(result["events"]))
        self.assertNotIn("during recessions", str(result["events"]))
        self.assertNotIn("晚于截稿", str(result["events"]))
        self.assertNotIn("早于窗口", str(result["events"]))
        for row in result["events"]:
            self.assertLessEqual(len(row["title"]), 100)
            self.assertLessEqual(len(row["detail"]), 140)
            self.assertLessEqual(len(row["meta"]), 80)

    def test_asset_reference_name_is_not_relabelled_as_official_wti(self):
        raw = report()
        raw["cutoff_quotes"] = {"rows": [{"symbol": "OIL", "title": "WTI 近月期货", "price": None}, {"symbol": "xyz:CL", "title": "xyz:CL 原油永续 · WTI 参考", "price": 83.7,
                                              "detail": "实时 · 83.7000 USD/桶 · +1.30%", "as_of": "2026-11-29T00:28:00Z", "source": "Hyperliquid"}]}
        item = build_digest(raw)["assets"][0]
        self.assertIn("永续", item["name"])
        self.assertIn("参考", item["name"])
        self.assertEqual(item["change"], "（+1.30%）")

    def test_empty_portfolio_and_generic_revalidation_are_omitted(self):
        raw = report()
        raw["front_page"]["portfolios"] = [{"name": "默认组合", "total": 0}, {"name": "温州实盘", "total": 31, "covered": 31, "change_pct": 2.34, "daily_pnl": 49166.9, "currency": "CNY", "quote_time": "2026-11-27T08:09:00Z"}]
        raw["narrative"] = {"watchpoints": [{"condition": "先看原始披露是否明确金额", "confirms": "现有报道尚不足以确认影响。"}, {"condition": "周一披露半导体出口数据", "confirms": "关注订单金额是否达到已披露的20亿元指引。"}]}
        result = build_digest(raw)
        self.assertEqual(len(result["portfolios"]), 1)
        self.assertEqual(result["portfolios"][0]["title"], "温州实盘")
        self.assertEqual(len(result["watchpoints"]), 1)
        self.assertIn("20亿元", result["watchpoints"][0]["detail"])

    def test_unwatched_earnings_do_not_crowd_out_relevant_calendar(self):
        raw = report()
        raw["focus"] = [{"symbol": "NVDA", "role": "holding"}]
        raw["earnings"] = [{"symbol": "TINY", "name": "不相关公司", "earnings_date": "2026-11-30"},
                           {"symbol": "NVDA", "name": "英伟达", "earnings_date": "2026-11-30", "date_status": "confirmed"}]
        result = build_digest(raw)
        self.assertEqual(len(result["watchpoints"]), 1)
        self.assertEqual(result["watchpoints"][0]["title"], "英伟达财报")

    def test_reasoning_keeps_timing_limits_mechanism_alternative_and_validation(self):
        raw = report()
        raw["narrative"] = {"evidence": [
            {"id": "N1", "kind": "news", "label": "公司公告", "as_of": "2026-11-28T02:00:00Z", "url": "https://example.test/news", "source": "交易所公告"},
            {"id": "Q1", "kind": "quote", "change_pct": 1.2, "as_of": "2026-11-27T07:00:00Z"},
            {"id": "E1", "kind": "event", "label": "订单取消", "as_of": "2026-11-28T04:00:00Z"}],
            "reasoning": [{"phenomenon": "股价上涨1.2%，公司在收盘后披露订单 [N1][Q1]", "hypothesis": "消息晚于所列收盘，不能解释此前涨跌。",
                           "mechanism": "订单可能增加收入；实际毛利率决定利润兑现。", "alternative": "也可能是行业估值修复，订单取消构成反向证据。",
                           "validation": "先核对原始公告，再跟踪后续交付与毛利率。", "supporting_refs": ["N1", "Q1"], "contrary_refs": ["E1"]}]}
        before = deepcopy(raw)
        result = build_digest(raw)
        self.assertEqual(result["version"], 3)
        self.assertEqual(raw, before)
        item = result["reasoning"][0]
        for value in ("消息晚于", "不能解释此前", "毛利率"):
            self.assertIn(value, item["inference"])
        self.assertIn("估值修复", item["alternative"])
        self.assertIn("先核对原始公告", item["validation"])
        self.assertIn("支持 N1/Q1", item["meta"])
        self.assertIn("反证 E1", item["meta"])
        self.assertIn("2026-11-28 10:00:00", item["meta"])
        self.assertEqual(item["url"], "https://example.test/news")

    def test_reasoning_is_bounded_keeps_weak_evidence_and_excludes_lifestyle(self):
        raw = report()
        weak = {"phenomenon": "已披露新订单", "hypothesis": "尚缺少消息之后的有效行情，无法判断市场是否在交易它。",
                "mechanism": "现有报道尚不足以确定影响的是收入、成本还是估值。", "alternative": "可能存在其他行业因素。",
                "validation": "核对订单履约。", "supporting_refs": []}
        strong = {**weak, "phenomenon": "产能提高并已获得订单", "hypothesis": "订单或推动收入。" * 30 + "消息晚于收盘，不能解释此前涨跌。",
                  "mechanism": "毛利率影响利润兑现。", "validation": "对照新增订单交付进度。" * 30}
        raw["narrative"] = {"reasoning": [weak, {**weak, "phenomenon": "NVIDIA餐厅纪念牌匾恢复"}, strong,
                                          {**weak, "phenomenon": "原材料价格下降"}, {**weak, "phenomenon": "融资成本变化"}]}
        rows = build_digest(raw)["reasoning"]
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["title"], "产能提高并已获得订单")
        self.assertIn("不能解释此前", rows[0]["inference"])
        weak_result = next(row for row in rows if row["title"] == "已披露新订单")
        self.assertIn("缺少消息之后", weak_result["inference"])
        self.assertIn("现有报道尚不足", weak_result["inference"])
        self.assertIn("证据有限", weak_result["meta"])
        self.assertNotIn("牌匾", str(rows))
        for row in rows:
            for key, limit in (("title", 100), ("inference", 170), ("alternative", 90), ("validation", 100), ("meta", 100)):
                self.assertLessEqual(len(row[key]), limit)

    def test_reviews_include_only_frozen_observed_numeric_results(self):
        raw = report()
        complete = {"status": "aligned", "change_pct": 2.5, "as_of": "2026-11-28T07:00:00Z", "source": "行情来源", "source_url": "https://example.test/chart", "reason": "价格方向符合原判断"}
        raw["narrative_review"] = {"items": [
            {"name": "已核对标的", "origin_date": "2026-11-26", "next_day": complete, "week": {"status": "pending", "change_pct": None}},
            {"name": "错误填数待到期", "next_day": {**complete, "status": "pending"}},
            {"name": "晚于截稿", "next_day": {**complete, "as_of": "2026-11-30T07:00:00Z"}},
            {"name": "没有数值", "next_day": {**complete, "change_pct": None}},
            {"name": "已核对持平", "next_day": {**complete, "status": "flat", "change_pct": 0}},
            {"name": "超出上限", "next_day": complete}]}
        rows = build_digest(raw)["reviews"]
        self.assertEqual(len(rows), 2)
        self.assertIn("（+2.50%）", rows[0]["detail"])
        self.assertIn("（+0.00%）", rows[1]["detail"])
        self.assertNotIn("待到期", str(rows))
        self.assertNotIn("晚于截稿", str(rows))
