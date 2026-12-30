import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import httpx
from openai import OpenAI

from quant_news_monitor.config import AnalysisConfig, load_config
from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.model_providers import PROVIDERS, model_settings, test_connection as check_connection


class ModelProviderTests(TestCase):
    def test_switch_keeps_keys_bound_to_endpoint_and_never_writes_them_to_config(self):
        with TemporaryDirectory() as directory, patch.dict("os.environ", {"OPENAI_API_KEY": "old-key"}, clear=True), \
                patch("quant_news_monitor.windows_dpapi._protect_windows", side_effect=lambda value: value), \
                patch("quant_news_monitor.windows_dpapi._unprotect_windows", side_effect=lambda value: value):
            path = Path(directory) / "config.json"
            path.write_text('{"analysis":{"mode":"auto"},"watchlist":[{"market":"US","symbol":"A","name":"A"}]}')
            store = ConfigStore(path)
            for provider in ("zhipu", "deepseek", "custom", "custom"):
                url = "https://first.example/v1" if "first.example" not in path.read_text() else "https://second.example/v1"
                settings = model_settings({"provider": provider, "model": "test-model", **({"base_url": url} if provider == "custom" else {})})
                store.update_model_credentials(settings)
                self.assertIsNone(load_config(path).analysis.api_key)
                key = "secret-" + settings["base_url"]
                store.update_model_credentials({**settings, "api_key": key})
                self.assertEqual(load_config(path).analysis.api_key, key)
                self.assertNotIn(key, path.read_text())
            store.update_model_credentials(model_settings({"provider": "zhipu"}))
            self.assertEqual(load_config(path).analysis.api_key, "secret-" + PROVIDERS["zhipu"].url)
            store.update_model_credentials({**model_settings({"provider": "zhipu"}), "clear": True})
            self.assertIsNone(load_config(path).analysis.api_key)
            store.update_model_credentials(model_settings({"provider": "openai"}))
            self.assertEqual(load_config(path).analysis.api_key, "old-key")

    def test_preset_endpoints_cannot_be_replaced_and_custom_requires_a_safe_base(self):
        with self.assertRaises(ValueError):
            model_settings({"provider": "deepseek", "base_url": "https://wrong.example/"})
        for url in ["", "http://remote.test", "https://x.test?token=hidden", "https://user:pw@host.test",
                    "https://x.test/v1/chat/completions", "https://host.test\\@elsewhere"]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                model_settings({"provider": "custom", "model": "m", "base_url": url})

    def test_settings_probe_uses_the_right_endpoint_credentials_and_wire_protocol(self):
        for provider, preset in PROVIDERS.items():
            with self.subTest(provider=provider):
                settings = model_settings({"provider": provider, "model": preset.model or "my-model", "base_url": preset.url or "https://custom.test/v1"})
                config = AnalysisConfig("auto", api_key="synthetic-key", **settings)
                calls = []

                def respond(req):
                    calls.append(req)
                    if provider != "openai":
                        self.assertNotIn("x-legacy-token", req.headers)
                        self.assertNotIn("openai-organization", req.headers)
                    body = json.loads(req.content)
                    base = settings["base_url"]
                    if provider == "custom-messages":
                        self.assertEqual(str(req.url), base + "/messages")
                        self.assertEqual(req.headers["x-api-key"], config.api_key)
                        self.assertIn("JSON Schema", body["system"])
                        data = {"id": "msg", "stop_reason": "end_turn", "content": [{"type":"text","text":'{"ok":true}'}]}
                    elif provider == "custom-gemini":
                        self.assertEqual(str(req.url), base + "/models/my-model:generateContent")
                        self.assertEqual(req.headers["x-goog-api-key"], config.api_key)
                        self.assertIn("JSON Schema", body["systemInstruction"]["parts"][0]["text"])
                        data = {"candidates": [{"finishReason":"STOP","content":{"parts":[{"thought":True,"text":"reasoning"},{"text":'{"ok":true}'}]}}]}
                    elif provider in {"openai", "custom-responses"}:
                        self.assertEqual(str(req.url), base + "/responses")
                        self.assertTrue(body["text"]["format"]["strict"])
                        data = {"id":"r","object":"response","created_at":1,"model":config.model,"status":"completed",
                                "output":[{"type":"message","status":"completed","role":"assistant","id":"m",
                                           "content":[{"type":"output_text","text":'{"ok":true}',"annotations":[]}]}]}
                    else:
                        self.assertEqual(str(req.url), base + "/chat/completions")
                        self.assertEqual(req.headers["authorization"], "Bearer synthetic-key")
                        self.assertIn("JSON Schema", body["messages"][0]["content"])
                        self.assertNotIn("store", body)
                        data = {"id":"c","object":"chat.completion","created":1,"model":config.model,
                                "choices":[{"index":0,"finish_reason":"stop","message":{"role":"assistant","content":'{"ok":true}'}}]}
                    return httpx.Response(200, json=data)

                with httpx.Client(transport=httpx.MockTransport(respond)) as http, \
                        patch.dict("os.environ", {"OPENAI_CUSTOM_HEADERS":"X-Legacy-Token: old-private-key", "OPENAI_ORG_ID":"old-org"}), \
                        patch("openai.OpenAI", side_effect=lambda **kw: OpenAI(http_client=http, **kw)), \
                        patch("httpx.post", side_effect=http.post):
                    check_connection(config, settings)
                self.assertEqual(len(calls), 1)

    def test_bad_key_and_malformed_output_do_not_pass_probe_or_expose_provider_details(self):
        settings = model_settings({"provider":"deepseek"})
        config = AnalysisConfig("auto", api_key="private-key", **settings)
        for status, body, expected in [
                (401, {"error":"private-key"}, "认证失败"),
                (200, {"id":"c","model":config.model,"choices":[{"index":0,"finish_reason":"stop",
                 "message":{"role":"assistant","content":'{"ok":"yes"}'}}]}, "未完成")]:
            with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(status,json=body))) as http, \
                    patch("httpx.post", side_effect=http.post), \
                    self.assertRaisesRegex(ValueError, expected) as failure:
                check_connection(config, settings)
            self.assertNotIn("private-key", str(failure.exception))
