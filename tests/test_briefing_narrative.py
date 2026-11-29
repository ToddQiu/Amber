import copy
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from quant_news_monitor.briefing_narrative import build_narrative


def config(mode="rules"):
    return SimpleNamespace(mode=mode, model="fixture-model")


def fixture():
    return {"market": "CN", "kind": "close", "session_date": "2026-11-09",
        "window": {"start": "2026-11-06T07:00:00+00:00", "end": "2026-11-09T08:00:00+00:00"},
        "quotes": [{"market": "CN", "symbol": "600000.SS", "name": "样例公司", "role": "holding", "status": "ready",
                    "session_date": "2026-11-09", "as_of": "2026-11-09T07:00:00+00:00", "close": 110, "change_pct": 2,
                    "currency": "CNY", "source_url": "https://example.test/quotes"}],
        "focus": [{"market": "CN", "symbol": "600000.SS", "name": "样例公司", "role": "holding"}],
        "news": [{"market": "CN", "symbol": "600000.SS", "title": "公司披露新增订单", "event_type": "order", "signal": "bullish",
                  "excerpt": "公司披露新增订单，执行时间为下一季度，最终利润取决于交付及成本。", "event_key": "order-one",
                  "published_at": "2026-11-09T00:00:00+00:00", "discovered_at": "2026-11-09T00:10:00+00:00",
                  "url": "https://example.test/disclosure"}], "events": [], "coverage": {}, "limitations": []}


def model_answer():
    return {"headline": "订单兑现是候选主线", "overview": "订单与价格同向，但还需核对利润率和交付。",
        "reasoning": [{"phenomenon": "模型随意新增的现象不会被采用", "hypothesis": "市场可能在重估收入可见性。",
            "mechanism": "订单通过交付转为收入，利润取决于成本。", "supporting_refs": ["N1", "Q1"], "contrary_refs": [],
            "alternative": "也可能是同期市场因素主导。", "validation": "观察交付与相对市场表现是否持续。"}],
        "portfolio": [{"target": "CN:600000.SS", "implication": "核对订单能否改善持仓公司的现金流。", "watch": "订单交付与回款", "refs": ["N1"]}],
        "watchpoints": [{"condition": "订单开始交付", "confirms": "收入与现金流同步改善", "weakens": "订单延期或成本上升", "refs": ["N1"]}],
        "limitations": ["缺少事前一致预期"]}


def client(value=None):
    stub = Mock()
    stub.responses.create.return_value = SimpleNamespace(output_text=json.dumps(model_answer() if value is None else value, ensure_ascii=False), status="completed")
    return stub


class BriefingNarrativeTests(unittest.TestCase):
    def test_zhipu_and_deepseek_generate_reports_with_evidence_and_skill(self):
        from quant_news_monitor.config import AnalysisConfig
        from quant_news_monitor.model_providers import model_settings
        report = {**fixture(), "analysis_skill": "关注订单的回款周期"}
        for provider in ("zhipu", "deepseek"):
            with self.subTest(provider=provider):
                settings = model_settings({"provider": provider})
                response = Mock(is_success=True)
                response.json.return_value = {"id":"reply", "model":settings["model"],
                    "choices":[{"finish_reason":"stop", "message":{"content":json.dumps(model_answer())}}]}
                with patch("httpx.post", return_value=response) as send:
                    result = build_narrative(report, AnalysisConfig("auto", api_key="test-key", **settings))
                self.assertEqual(result["mode"], "model", result["limitations"])
                self.assertEqual(send.call_args.args[0], settings["base_url"] + "/chat/completions")
                messages = send.call_args.kwargs["json"]["messages"]
                self.assertIn(report["analysis_skill"], messages[1]["content"])
                self.assertEqual(result["portfolio"][0]["refs"], ["N1"])

    def test_briefing_skill_enters_model_request_without_becoming_evidence(self):
        report = fixture()
        report['analysis_skill'] = '# 优先解释盈利与利率分歧'
        stub = client()
        output = build_narrative(report, config('openai'), client=stub)
        self.assertEqual(output['mode'], 'model')
        messages = stub.responses.create.call_args.kwargs['input']
        self.assertEqual([row['role'] for row in messages], ['system', 'user', 'user'])
        self.assertIn(report['analysis_skill'], messages[1]['content'])
        self.assertIn('代码或命令', messages[1]['content'])
        self.assertNotIn('优先解释', messages[2]['content'])
        self.assertEqual([row['id'] for row in output['evidence']], ['Q1', 'N1'])

    def test_rules_never_calls_network_even_with_client_or_key(self):
        stub = client()
        report = fixture()
        original = copy.deepcopy(report)
        with patch.dict("os.environ", {"OPENAI_API_KEY": "synthetic-key"}):
            output = build_narrative(report, config(), client=stub)
        stub.responses.create.assert_not_called()
        self.assertEqual(output["mode"], "evidence_rules")
        self.assertEqual(output["status"], "limited")
        self.assertIn("订单", output["reasoning"][0]["phenomenon"])
        self.assertIn("方向一致", output["reasoning"][0]["hypothesis"])
        self.assertIn("现金流", output["reasoning"][0]["mechanism"])
        self.assertEqual(report, original)

    def test_overnight_news_cannot_explain_previous_local_close(self):
        report = fixture()
        report["kind"] = "morning"
        report["quotes"][0].update(as_of="2026-11-06T07:00:00+00:00", session_date="2026-11-06", change_pct=-2)
        output = build_narrative(report, config())
        chain = output["reasoning"][0]
        self.assertIn("晚于", chain["hypothesis"])
        self.assertIn("不能解释此前", chain["hypothesis"])
        self.assertEqual(chain["contrary_refs"], [])
        self.assertNotIn("背离", chain["hypothesis"])

    def test_positive_news_negative_price_compares_explanations_without_claiming_priced_in(self):
        report = fixture()
        report["quotes"][0]["change_pct"] = -3
        output = build_narrative(report, config())
        chain = output["reasoning"][0]
        self.assertIn("利多而收盘下跌", chain["hypothesis"])
        self.assertIn("可以检验", chain["hypothesis"])
        self.assertIn("不能确认", chain["alternative"])
        self.assertIn("事前预期", chain["alternative"])
        self.assertEqual(chain["contrary_refs"], ["Q1"])

    def test_foreign_news_is_not_direct_local_causation(self):
        report = fixture()
        report["news"][0].update(market="US", symbol="NVDA", background=True)
        output = build_narrative(report, config())
        chain = output["reasoning"][0]
        self.assertIn("传导假说", chain["hypothesis"])
        self.assertIn("未提供", chain["mechanism"])
        self.assertIn("业务敞口", chain["validation"])
        self.assertIn("未取得", output["portfolio"][0]["implication"])

    def test_empty_or_price_only_data_names_missing_inputs(self):
        output = build_narrative({}, config("auto"), client=client())
        self.assertEqual(output["evidence"], [])
        self.assertEqual(output["reasoning"], [])
        self.assertIn("缺少", output["overview"])
        report = fixture()
        report["news"] = []
        output = build_narrative(report, config())
        self.assertIn("价格方向不能单独证明", output["overview"])
        self.assertTrue(output["watchpoints"])

    def test_duplicate_events_and_after_cutoff_records_do_not_count_as_support(self):
        report = fixture()
        report["news"].append({**report["news"][0], "title": "同一事件被转载", "url": "https://example.test/reprint"})
        report["news"].append({**report["news"][0], "event_key": "future", "published_at": "2026-11-10T00:00:00+00:00"})
        report["news"].append({**report["news"][0], "event_key": "late-arrival", "discovered_at": "2026-11-10T00:00:00+00:00"})
        report["news"].append({**report["news"][0], "event_key": "unknown-arrival", "discovered_at": None})
        report["quotes"].append({**report["quotes"][0], "symbol": "600001.SS", "as_of": "2026-11-10T07:00:00+00:00"})
        output = build_narrative(report, config())
        self.assertEqual([row["id"] for row in output["evidence"]], ["Q1", "N1"])
        self.assertEqual(len(output["reasoning"]), 1)

    def test_model_uses_strict_response_contract_and_frozen_source_text(self):
        stub = client()
        report = fixture()
        report["news"][0]["analysis"] = "UNVERIFIED_ANALYSIS_MUST_NOT_ENTER_FACTS"
        output = build_narrative(report, config("auto"), client=stub)
        self.assertEqual(output["mode"], "model")
        self.assertEqual(output["status"], "ready")
        self.assertNotIn("模型随意", output["reasoning"][0]["phenomenon"])
        self.assertIn("[N1]", output["reasoning"][0]["phenomenon"])
        kwargs = stub.responses.create.call_args.kwargs
        self.assertFalse(kwargs["store"])
        self.assertEqual(kwargs["max_output_tokens"], 6000)
        self.assertTrue(kwargs["text"]["format"]["strict"])
        self.assertNotIn("tools", kwargs)
        payload = json.loads(kwargs["input"][1]["content"])
        self.assertEqual(payload["reported_news"][0]["excerpt"], report["news"][0]["excerpt"])
        self.assertNotIn("UNVERIFIED_ANALYSIS", kwargs["input"][1]["content"])

    def test_model_is_told_news_is_after_the_matching_price(self):
        report = fixture()
        report["quotes"][0]["as_of"] = "2026-11-06T07:00:00+00:00"
        stub = client()
        build_narrative(report, config("auto"), client=stub)
        payload = json.loads(stub.responses.create.call_args.kwargs["input"][1]["content"])
        self.assertEqual(payload["reported_news"][0]["timing_against_same_target_quote"], "after")

    def test_bad_model_refs_targets_types_lengths_or_keys_fall_back(self):
        values = []
        value = model_answer(); value["reasoning"][0]["supporting_refs"] = ["N999"]; values.append(value)
        value = model_answer(); value["reasoning"][0]["supporting_refs"] = []; values.append(value)
        value = model_answer(); value["portfolio"][0]["target"] = "US:FAKE"; values.append(value)
        value = model_answer(); value["overview"] = {"text": "wrong type"}; values.append(value)
        value = model_answer(); value["headline"] = "长" * 101; values.append(value)
        value = model_answer(); value["tools"] = []; values.append(value)
        value = model_answer(); value["reasoning"][0]["made_up_probability"] = .9; values.append(value)
        value = model_answer(); value["reasoning"][0]["hypothesis"] = "不存在的证据 [N999]"; values.append(value)
        for value in values:
            with self.subTest(value=value):
                output = build_narrative(fixture(), config("auto"), client=client(value))
                self.assertEqual(output["mode"], "evidence_rules")
                self.assertEqual(output["status"], "limited")
                self.assertNotIn("N999", json.dumps(output))

    def test_timeout_or_incomplete_response_keeps_reasoning_and_does_not_expose_error(self):
        stub = client()
        stub.responses.create.side_effect = TimeoutError("sensitive request contents")
        output = build_narrative(fixture(), config("openai"), client=stub)
        self.assertEqual(output["mode"], "evidence_rules")
        self.assertTrue(output["reasoning"])
        self.assertNotIn("sensitive", json.dumps(output))
        stub = client()
        stub.responses.create.return_value.status = "incomplete"
        self.assertEqual(build_narrative(fixture(), config("auto"), client=stub)["mode"], "evidence_rules")

    def test_sdk_creation_has_bounded_timeout_and_no_retries(self):
        stub = client()
        factory = Mock(return_value=stub)
        with patch.dict("os.environ", {"OPENAI_API_KEY": "synthetic-key"}), patch.dict("sys.modules", {"openai": SimpleNamespace(OpenAI=factory)}):
            output = build_narrative(fixture(), config("auto"))
        factory.assert_called_once_with(api_key="synthetic-key", base_url="https://api.openai.com/v1", timeout=45, max_retries=0)
        self.assertEqual(output["mode"], "model")

    def test_in_memory_decrypted_key_is_used_but_never_sent_in_the_prompt_or_report(self):
        stub, factory = client(), Mock()
        factory.return_value = stub
        settings = config("auto")
        settings.api_key = "synthetic-decrypted-key"
        with patch.dict("os.environ", {}, clear=True), patch.dict("sys.modules", {"openai": SimpleNamespace(OpenAI=factory)}):
            output = build_narrative(fixture(), settings)
        factory.assert_called_once_with(api_key=settings.api_key, base_url="https://api.openai.com/v1", timeout=45, max_retries=0)
        self.assertNotIn(settings.api_key, json.dumps(output))
        self.assertNotIn(settings.api_key, json.dumps(stub.responses.create.call_args.kwargs))

    def test_missing_key_does_not_import_or_call_provider(self):
        factory = Mock(side_effect=AssertionError("must not initialize SDK"))
        with patch.dict("os.environ", {}, clear=True), patch.dict("sys.modules", {"openai": SimpleNamespace(OpenAI=factory)}):
            output = build_narrative(fixture(), config("auto"))
        factory.assert_not_called()
        self.assertEqual(output["mode"], "evidence_rules")
        self.assertIn("尚未配置", output["limitations"][0])

    def test_dictionary_analysis_config_uses_the_same_model_contract(self):
        stub = client()
        output = build_narrative(fixture(), {"mode": "openai", "model": "dict-model"}, client=stub)
        self.assertEqual(output["mode"], "model")
        self.assertEqual(stub.responses.create.call_args.kwargs["model"], "dict-model")

    def test_failure_reasons_are_actionable_fixed_text_without_provider_details(self):
        sensitive = "request-secret-key https://private.example.test/request user-body"
        cases = [(TimeoutError(sensitive), "超时"), (ConnectionError(sensitive), "检查网络"),
                 (ImportError(sensitive), "缺少模型客户端"), (ValueError(sensitive), "格式或证据引用校验"),
                 (json.JSONDecodeError(sensitive, sensitive, 0), "格式或证据引用校验"),
                 (RuntimeError(sensitive), "本次模型推理未完成")]
        for status, expected in [(401, "身份或权限"), (403, "身份或权限"), (429, "额度或调用频率"), (503, "服务暂时不可用")]:
            error = RuntimeError(sensitive)
            error.status_code = status
            cases.append((error, expected))
        for error, expected in cases:
            with self.subTest(expected=expected):
                stub = client()
                stub.responses.create.side_effect = error
                output = build_narrative(fixture(), config("openai"), client=stub)
                self.assertEqual(output["mode"], "evidence_rules")
                self.assertEqual(output["status"], "limited")
                self.assertIn(expected, output["limitations"][0])
                for secret in ("request-secret-key", "private.example.test", "user-body"):
                    self.assertNotIn(secret, json.dumps(output))
                stub.responses.create.assert_called_once()

    def test_installed_sdk_serializes_and_parses_responses_using_only_mock_transport(self):
        try:
            import httpx
            from openai import OpenAI
        except ImportError:
            self.skipTest("Optional OpenAI SDK not installed")
        requests = []

        def respond(request):
            requests.append(request)
            payload = json.loads(request.content)
            self.assertEqual(request.url.path, "/v1/responses")
            self.assertEqual(request.method, "POST")
            self.assertFalse(payload["store"])
            self.assertEqual(payload["model"], "fixture-model")
            self.assertTrue(payload["text"]["format"]["strict"])
            return httpx.Response(200, json={"id": "resp_fixture", "object": "response", "created_at": 1794200000,
                "status": "completed", "error": None, "incomplete_details": None, "model": "fixture-model",
                "output": [{"type": "message", "id": "msg_fixture", "status": "completed", "role": "assistant",
                            "content": [{"type": "output_text", "text": json.dumps(model_answer(), ensure_ascii=False), "annotations": []}]}],
                "parallel_tool_calls": False, "tools": [], "tool_choice": "auto"})

        with OpenAI(api_key="synthetic-sdk-key", base_url="https://example.test/v1", timeout=45, max_retries=0,
                    http_client=httpx.Client(transport=httpx.MockTransport(respond), trust_env=False)) as sdk:
            output = build_narrative(fixture(), config("openai"), client=sdk)
        self.assertEqual(len(requests), 1)
        self.assertEqual(output["mode"], "model")
        self.assertIn("[N1]", output["reasoning"][0]["phenomenon"])
        self.assertEqual(output["portfolio"][0]["target"], "CN:600000.SS")


if __name__ == "__main__":
    unittest.main()
