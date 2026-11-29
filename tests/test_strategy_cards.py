import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from quant_news_monitor.research_ledger import ResearchLedger
from quant_news_monitor.news_translation import NewsTranslator
from quant_news_monitor.webapp import DashboardServer


def draft():
    return {"name": "Example company", "target": "US:EX", "kind": "cvc", "stance": "neutral"}


class StrategyCardTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.ledger = ResearchLedger(Path(self.temp.name) / "research.db")

    def tearDown(self):
        self.temp.cleanup()

    def test_draft_missing_evidence_is_not_a_complete_assessment(self):
        card = self.ledger.save_card(draft())
        self.assertEqual(card["assessment_status"], "insufficient")
        self.assertEqual(card["baseline_status"], "missing")
        self.assertNotIn("up_probability", card)

    def test_conditions_evidence_dates_and_review_are_versioned(self):
        body = {**draft(), "facts": "Revenue 100", "fundamentals": "Margin hypothesis", "valuation": "Peer basis",
                "macro": "Rate transmission", "risks": "Demand risk", "horizon": "12 months", "data_as_of": "2026-09-30",
                "scenarios": {stance: {"thesis": "Hypothesis", "conditions": "Demand improves", "invalidation": "Margin falls"}
                              for stance in ("bullish", "neutral", "bearish")},
                "evidence": [{"url": "https://example.com/report?id=1", "excerpt": "Revenue 100", "role": "support", "as_of": "2026-09-29"}]}
        first = self.ledger.save_card(body)
        self.assertEqual(first["assessment_status"], "conditional")
        edited = {**first, "base_version": first["version"], "review": "Demand did not improve"}
        second = self.ledger.save_card(edited)
        self.assertEqual(second["version"], 2)
        self.assertEqual(self.ledger.save_card({**edited, "base_version": 2})["version"], 2)
        with self.assertRaisesRegex(ValueError, "已被更新"):
            self.ledger.save_card(edited)
        history = self.ledger.input_detail(first["input_version_id"])
        self.assertEqual(history["payload"]["review"], "")
        self.assertEqual(len(history["versions"]), 2)
        self.assertEqual(self.ledger.cards(search="ex", stance="neutral")["items"][0]["review"], second["review"])
        self.assertEqual(self.ledger.cards(stance="bullish")["total"], 0)

    def test_invalid_inputs_never_write_a_version(self):
        bad = [{"stance": "buy"}, {"base_version": True}, {"data_as_of": "2026-02-30"}, {"scenarios": []},
               {"evidence": [{"url": "javascript:alert(1)", "excerpt": "abc", "role": "support"}]},
               {"evidence": [{"url": "https://example.com", "excerpt": "", "role": "counter"}]}]
        for value in bad:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.ledger.save_card({**draft(), **value})
        self.assertEqual(self.ledger.cards()["total"], 0)

    def test_http_create_filter_history_and_error(self):
        server = DashboardServer(("127.0.0.1", 0), SimpleNamespace(
            research_ledger=self.ledger, translator=NewsTranslator(Path(self.temp.name), enabled=False)))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}"
        try:
            request = Request(url + "/api/research/cards", data=json.dumps(draft()).encode(), headers={"Content-Type": "application/json"})
            with urlopen(request) as response:
                self.assertEqual(response.status, 201)
                card = json.load(response)
            with urlopen(url + "/api/research/cards?search=EX") as response:
                self.assertEqual(json.load(response)["total"], 1)
            with urlopen(url + f"/api/research/inputs/{card['input_version_id']}") as response:
                self.assertEqual(json.load(response)["kind"], "research_card")
            with self.assertRaises(HTTPError) as error:
                urlopen(url + "/api/research/cards?stance=buy")
            self.assertEqual(error.exception.code, 400)
            error.exception.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
