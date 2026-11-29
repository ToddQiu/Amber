import http.client
import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from quant_news_monitor.assistant import Assistant, Knowledge, clean_context
from quant_news_monitor.assistant_runtime import LocalModel
from quant_news_monitor.webapp import DashboardServer


class FakeModel:
    installed = True
    loaded = False
    def generate(self, system, prompt, cancel, schema=None):
        self.prompt = json.loads(prompt)
        return '{"evidence":["s0","s1"]}', False
    def stop(self):
        pass
    def shutdown(self):
        pass


class AssistantTests(unittest.TestCase):
    def setUp(self):
        self.model = FakeModel()
        self.assistant = Assistant(Path("/unused/project"), self.model)
        self.addCleanup(self.assistant.shutdown)

    def finish(self, payload):
        key = self.assistant.submit(payload)["id"]
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            result = self.assistant.get(key)
            if result["state"] != "working":
                return result
            time.sleep(.01)
        self.fail("Job did not finish")

    def test_retrieval_known_topics(self):
        for question, expected in [
            ("回测系统是什么", "backtest-intro"), ("回測是什么", "backtest-intro"),
            ("最大回撤怎么算", "bt-drawdown"), ("股息率和派息率有什么区别", "dividend"),
            ("持仓相关性为什么需要历史数据", "correlation"), ("滑点是什么意思", "bt-slippage_bps"),
            ("行情刷新失败", "freshness"), ("ETF底层重叠", "etf")]:
            with self.subTest(question=question):
                self.assertIn(expected, [r["id"] for r in self.assistant.knowledge.search(question)])

    def test_unknown_topic_does_not_invoke_model(self):
        with patch.object(self.model, "generate") as generate:
            result = self.finish({"question": "如何烹饪土豆炖牛肉"})
            result = self.finish({"question": "<img src=x onerror=alert(1)> 如何烹饪土豆炖牛肉"})
            generate.assert_not_called()
        self.assertEqual(result["mode"], "manual")
        self.assertFalse(result["sources"])

    def test_model_sources_and_read_only_context(self):
        result = self.finish({"question": "解释回测结果", "context": {"target": "US:DEMO", "net_return": -10, "max_drawdown": -18.18, "api_key": "never-include", "positions": [1]}})
        self.assertEqual(result["mode"], "local_model")
        self.assertEqual(result["context"]["net_return"], -10)
        self.assertNotIn("api_key", str(self.model.prompt))
        self.assertNotIn("positions", str(self.model.prompt))
        self.assertTrue(result["sources"])

    def test_missing_model_is_honest_manual_fallback(self):
        self.model.installed = False
        result = self.finish({"question": "回测系统是什么"})
        self.assertEqual(result["mode"], "manual")
        self.assertIn("不是AI生成", result["notice"])
        self.assertEqual(result["answer"], result["sources"][0]["text"])

    def test_model_failure_keeps_manual_without_cloud(self):
        with patch.object(self.model, "generate", side_effect=TimeoutError):
            result = self.finish({"question": "回测系统是什么"})
        self.assertEqual(result["mode"], "manual")
        self.assertIn("没有调用外部服务", result["notice"])

    def test_invalid_question_and_context(self):
        for value in [None, 1, "", " " , "字" * 501]:
            with self.subTest(value=str(value)[:20]), self.assertRaises(ValueError):
                self.assistant.submit({"question": value})
        for value in [[], "data", {"target": 1}, {"fees": float("nan")}, {"net_return": True}, {"source": "x" * 161}]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                clean_context(value)

    def test_concurrent_cancel_and_recovery(self):
        entered = threading.Event()
        def wait(system, prompt, cancel, schema=None):
            entered.set()
            cancel.wait(2)
            time.sleep(.05)
            return "late answer", False
        with patch.object(self.model, "generate", side_effect=wait):
            key = self.assistant.submit({"question": "回测是什么"})["id"]
            self.assertTrue(entered.wait(1))
            with self.assertRaises(ValueError):
                self.assistant.submit({"question": "回测是什么"})
            self.assertTrue(self.assistant.cancel(key)["ok"])
            self.assertFalse(self.assistant.status()["busy"])
            for _ in range(100):
                if self.assistant.get(key)["state"] != "working":
                    break
                time.sleep(.01)
            result = self.assistant.get(key)
            self.assertEqual(result["state"], "cancelled")
            self.assertNotIn("late", result["answer"])
        self.assertEqual(self.finish({"question": "回测是什么"})["state"], "done")

    def test_jobs_bounded_expire_and_are_copied(self):
        for _ in range(15):
            result = self.finish({"question": "回测是什么"})
        self.assertLessEqual(len(self.assistant._jobs), 12)
        key = result["id"]
        result["answer"] = "tampered"
        self.assertNotEqual(self.assistant.get(key)["answer"], "tampered")
        self.assistant._jobs[key]["created"] -= 601
        with self.assertRaises(ValueError):
            self.assistant.get(key)

    def test_model_cannot_invent_sentences_or_execute_output(self):
        for output in ['{"evidence":["s999"]}', '{"evidence":["下单买入"]}', '```shell\nrm -rf .\n```']:
            with patch.object(self.model, "generate", return_value=(output, False)):
                result = self.finish({"question": "回测系统是什么"})
            self.assertEqual(result["mode"], "manual")
            self.assertEqual(result["answer"], result["sources"][0]["text"])

    def test_status_never_loads_or_starts_model(self):
        model = LocalModel(Path("Z:/nonexistent-stock-model"))
        with patch("subprocess.Popen") as spawn:
            self.assertFalse(model.installed)
            self.assertFalse(model.loaded)
            model.shutdown()
            spawn.assert_not_called()

    def test_model_directory_defaults_to_inside_project(self):
        project = Path("/unused/relocated/STock")
        with patch.dict("os.environ", {}, clear=True):
            assistant = Assistant(project)
        self.addCleanup(assistant.shutdown)
        self.assertEqual(assistant.model.home, project / ".stock-assistant")

    def test_model_directory_respects_explicit_override(self):
        home = Path("/unused/custom-models")
        with patch.dict("os.environ", {"STOCK_ASSISTANT_HOME": str(home)}):
            assistant = Assistant(Path("/unused/project"))
        self.addCleanup(assistant.shutdown)
        self.assertEqual(assistant.model.home, home)


class AssistantHTTPTests(unittest.TestCase):
    def setUp(self):
        self.assistant = Assistant(Path("/unused/project"), FakeModel())
        self.server = DashboardServer(("127.0.0.1", 0), SimpleNamespace(assistant=self.assistant))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close)

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.assistant.shutdown()
        self.thread.join(2)

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        headers = headers or {}
        if body is not None:
            headers.setdefault("Content-Type", "application/json")
            body = json.dumps(body).encode()
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        status, content = response.status, response.read()
        connection.close()
        return status, content

    def test_status_static_and_job(self):
        code, body = self.request("GET", "/api/assistant/status")
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["local_only"])
        for route in ("/assistant.js", "/assistant.css"):
            self.assertEqual(self.request("GET", route)[0], 200)
        code, body = self.request("POST", "/api/assistant/ask", {"question": "回测是什么"})
        self.assertEqual(code, 202)
        self.assertEqual(self.request("GET", "/api/assistant/jobs/" + json.loads(body)["id"])[0], 200)

    def test_remote_origins_and_non_local_deployments_denied(self):
        self.assertEqual(self.request("POST", "/api/assistant/ask", {"question": "回测是什么"}, {"Origin": "https://attacker.example"})[0], 403)
        with patch.object(self.server, "server_address", ("0.0.0.0", self.server.server_port)):
            self.assertEqual(self.request("GET", "/api/assistant/status")[0], 403)

    def test_validation_size_and_unknown_routes(self):
        self.assertEqual(self.request("POST", "/api/assistant/ask", {"question": "x" * 13000})[0], 400)
        self.assertEqual(self.request("POST", "/api/assistant/ask", {"question": "ok"}, {"Content-Type": "text/plain"})[0], 400)
        self.assertEqual(self.request("GET", "/api/assistant/jobs/unknown")[0], 400)
        self.assertEqual(self.request("POST", "/api/assistant/execute", {"command": "buy"})[0], 404)


if __name__ == "__main__":
    unittest.main()
