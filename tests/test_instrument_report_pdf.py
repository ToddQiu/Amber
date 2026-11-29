from io import BytesIO
import unittest

from pypdf import PdfReader

from quant_news_monitor.briefing_pdf import render_instrument_analysis_pdf, render_portfolio_analysis_pdf


def analysis_fixture(asset_type="stock"):
    result = {
        "asset_type": asset_type, "rating": "观察", "summary": "报告样本；结论依可核实数据生成。[F1]",
        "rating_reason": "盈利与价格证据尚未形成一致方向。[F1]", "rating_condition": "下期披露后复核。",
        "generated_at": "2026-11-13T05:00:00+00:00", "model": "fixture",
        "evidence": [], "data_inputs": [],
    }
    if asset_type == "stock":
        result["data_inputs"] = [
            {"id": "P2", "kind": "profile", "label": "公司公开资料", "as_of": "2026-11-13", "source": "公司资料样本",
             "url": "https://example.test/company", "fields": {
                 "company_name": "样本公司", "founded_date": "1996-01-08", "listing_date": "2007-09-19",
                 "business": "向企业及个人提供存贷款、结算服务。", "industry": "银行", "location": "北京"}},
            {"id": "F1", "kind": "fundamental", "label": "期末收入 100 亿元，净利润 20 亿元。", "as_of": "2026-09-30",
             "source": "财报样本", "url": "https://example.test/financials", "asset_class": "stock"},
        ]
        result["report_sections"] = {
            "business_analysis": "以存贷款业务获得利息收入，客户信用质量影响盈利。[P2]",
            "fundamental_analysis": "收入与利润须结合拨备口径评估。[F1]",
            "macro_analysis": "利率下行可能挤压息差；方向属于机制推演，尚缺当期利率数据。[F1]",
            "micro_analysis": "同业竞争可能影响获客成本，尚缺可比口径数据。[P2]",
            "technical_analysis": "本轮未取得完整日线，暂不判断均线趋势。",
        }
    else:
        result["data_inputs"] = [
            {"id": "F1", "kind": "fundamental", "label": "产品资料", "as_of": "2026-09-30", "source": "发行商样本",
             "url": "https://example.test/fund", "asset_class": "fund", "fields": {"基金全称": "样本半导体ETF", "跟踪标的": "半导体样本指数"}},
            {"id": "F2", "kind": "fundamental", "label": "已披露重仓", "as_of": "2026-09-30", "source": "发行商持仓样本",
             "url": "https://example.test/holdings", "asset_class": "fund", "coverage_pct": 25,
             "holdings": [{"name": "芯片甲", "symbol": "600001", "weight": 15}, {"name": "芯片乙", "symbol": "600002", "weight": 10}],
             "sectors": [{"name": "半导体", "weight": 25}], "classification_coverage_pct": 25},
        ]
        result["report_sections"] = {
            "fund_analysis": "产品跟踪半导体指数，收益与该行业表现相关。[F1]",
            "holdings_analysis": "已披露两项重仓合计25%，只能说明该部分集中度。[F2]",
            "industry_analysis": "半导体需求及资本开支周期影响成分公司盈利，尚缺订单数据验证。[F2]",
            "macro_analysis": "贸易政策及利率可能影响行业估值，本轮缺少新的政策证据。",
            "technical_analysis": "日线数据不全，暂不形成技术方向判断。",
        }
    return result


def read_pdf(content):
    reader = PdfReader(BytesIO(content))
    return reader, "\n".join(page.extract_text() for page in reader.pages)


class InstrumentReportPdfTests(unittest.TestCase):
    def test_stock_has_company_profile_and_environment_sections(self):
        reader, text = read_pdf(render_instrument_analysis_pdf("样本公司", "CN:600000.SS", analysis_fixture()))
        self.assertIn("个股分析", reader.metadata.title)
        for expected in ("公司基本资料", "1996-01-08", "2007-09-19", "主营业务与商业模式", "公司基本面分析",
                         "宏观环境判断", "微观环境与竞争格局", "技术面分析", "向企业及个人提供存贷款"):
            self.assertIn(expected, text)
        links = [annotation.get_object().get("/A", {}).get("/URI")
                 for page in reader.pages for annotation in page.get("/Annots", [])]
        self.assertIn("https://example.test/company", links)

    def test_etf_has_disclosed_holdings_and_industry_coverage(self):
        reader, text = read_pdf(render_instrument_analysis_pdf("样本半导体ETF", "CN:512480.SS", analysis_fixture("etf")))
        self.assertIn("ETF分析", reader.metadata.title)
        for expected in ("底层持仓穿透", "2026-09-30", "芯片甲", "15.00%", "已核实行业分布", "25.00%",
                         "行业与产业链分析", "披露持仓不代表当前实时持仓"):
            self.assertIn(expected, text)
        self.assertNotIn("公司基本资料", text)

    def test_long_company_text_flows_across_pages_without_moving_profile(self):
        analysis = analysis_fixture()
        fields = analysis["data_inputs"][0]["fields"]
        fields["business"] = "主营业务涵盖存款贷款和结算服务，采用审慎的信用风险管理。" * 45 + "业务完整结尾。"
        fields["description"] = "公司为个人和企业提供金融服务，持续披露经营数据及风险信息。" * 45 + "简介完整结尾。"
        reader, text = read_pdf(render_instrument_analysis_pdf("长资料公司", "CN:600000.SS", analysis))
        first = reader.pages[0].extract_text()
        self.assertIn("公司基本资料", first)
        self.assertIn("1996-01-08", first)
        self.assertGreater(len(reader.pages), 2)
        for expected in ("业务完整结尾。", "简介完整结尾。", "微观环境与竞争格局"):
            self.assertIn(expected, text)

    def test_derivative_and_index_disclosures_keep_pdf_weight_basis(self):
        for basis, name, weight, heading, note in (
            ("notional_exposure", "INTC SWAP", 200.0206, "名义敞口 / 权重", "不用于计算账户市值"),
            ("index_reference", "GDX", 77.51, "参考指数权重", "不是 ETN 实际持仓"),
        ):
            with self.subTest(basis=basis):
                analysis = analysis_fixture("etf")
                row = analysis["data_inputs"][1]
                row.update(coverage=basis, coverage_pct=None, as_of="2026-11-27",
                           label="发行商原始披露，保留名义或参考指数口径。",
                           holdings=[{"name": name, "symbol": name, "weight": weight}])
                analysis["data_inputs"] = [row]
                analysis["report_sections"] = {}
                reader, text = read_pdf(render_instrument_analysis_pdf("披露样本", "US:INTW", analysis))
                for expected in (heading, note, "2026-11-27", f"{weight:.2f}%", row["label"]):
                    self.assertIn(expected, text)
                for wrong in ("占基金净值", "持仓覆盖比例待核实", "已核实行业分布"):
                    self.assertNotIn(wrong, text)
                links = [annotation.get_object().get("/A", {}).get("/URI")
                         for page in reader.pages for annotation in page.get("/Annots", [])]
                self.assertIn(row["url"], links)

    def test_many_holdings_are_bounded_without_claiming_full_coverage(self):
        analysis = analysis_fixture("etf")
        row = analysis["data_inputs"][1]
        row["holdings"] = [{"name": f"成分{i:02}", "symbol": f"6000{i:02}", "weight": 1} for i in range(30)]
        row["coverage_pct"] = 30
        _, text = read_pdf(render_instrument_analysis_pdf("样本ETF", "CN:512480.SS", analysis))
        self.assertIn("本轮采集 30 项", text)
        self.assertIn("最高 20 项", text)
        self.assertIn("合计 20.00%", text)
        self.assertIn("本轮采集持仓权重合计 30.00%", text)
        self.assertNotIn("成分29", text)

    def test_missing_holdings_and_foundation_are_explicit(self):
        stock = analysis_fixture()
        stock["data_inputs"][0]["fields"].pop("founded_date")
        _, text = read_pdf(render_instrument_analysis_pdf("样本公司", "CN:600000.SS", stock))
        self.assertIn("本轮未取得披露", text)
        fund = analysis_fixture("etf")
        fund["data_inputs"].pop()
        _, text = read_pdf(render_instrument_analysis_pdf("样本ETF", "CN:512480.SS", fund))
        self.assertIn("未取得可核验的底层持仓披露", text)

    def test_portfolio_reuses_both_report_types_and_old_records_still_render(self):
        _, text = read_pdf(render_portfolio_analysis_pdf("样本组合", [
            ("样本公司", "CN:600000.SS", analysis_fixture(), False),
            ("样本ETF", "CN:512480.SS", analysis_fixture("etf"), False),
        ]))
        self.assertIn("个股分析", text)
        self.assertIn("ETF分析", text)
        self.assertIn("微观环境与竞争格局", text)
        legacy = {"summary": "旧版摘要", "rating": "观察", "evidence": []}
        self.assertIn("旧版摘要", read_pdf(render_instrument_analysis_pdf("旧记录", "US:TEST", legacy))[1])


if __name__ == "__main__":
    unittest.main()
