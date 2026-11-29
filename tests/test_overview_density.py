"""Overview structure contracts; the isolated hidden Electron QA checks rendered layout."""

import unittest
import re
from html.parser import HTMLParser
from pathlib import Path


class OverviewDocument(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.stack = []
        self.nodes = {}
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id"):
            self.nodes[attrs["id"]] = (attrs, list(self.stack))
        if tag not in {"area", "base", "br", "col", "embed", "hr", "img",
                       "input", "link", "meta", "param", "source", "track", "wbr"}:
            self.stack.append((tag, attrs))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break


class OverviewDensityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).parents[1] / "src/quant_news_monitor/ui/index.html"
        cls.document = OverviewDocument(path.read_text(encoding="utf-8"))

    def test_all_four_feeds_share_the_same_workspace(self):
        for identifier in ["holdings-events", "overview-news", "sentiment-pulse", "overview-alerts"]:
            with self.subTest(feed=identifier):
                _, parents = self.document.nodes[identifier]
                self.assertTrue(any("overview-grid" in attr.get("class", "").split()
                                    for _, attr in parents))
                self.assertTrue(any(attr.get("data-view") == "overview" for _, attr in parents))

    def test_scroll_regions_are_named_and_keyboard_reachable(self):
        for identifier in ["holdings-events", "overview-news", "sentiment-pulse", "overview-alerts"]:
            with self.subTest(feed=identifier):
                attrs, _ = self.document.nodes[identifier]
                self.assertEqual(attrs["tabindex"], "0")
                self.assertEqual(attrs["role"], "region")
                self.assertIn(attrs["aria-labelledby"], self.document.nodes)

    def test_analysis_is_above_holdings_and_sentiment_in_reading_order(self):
        for identifier in ["overview-news", "overview-alerts"]:
            _, parents = self.document.nodes[identifier]
            self.assertTrue(any("overview-event-stack" in attr.get("class", "").split()
                                for _, attr in parents))
        for identifier in ["holdings-events", "sentiment-pulse"]:
            _, parents = self.document.nodes[identifier]
            self.assertFalse(any("overview-event-stack" in attr.get("class", "").split()
                                 for _, attr in parents))
            self.assertIn("overview-holdings-row", parents[-2][1].get("class", "").split())
        identifiers = list(self.document.nodes)
        order = [identifiers.index(key) for key in
                 ["overview-news", "overview-alerts", "holdings-events", "sentiment-pulse"]]
        self.assertEqual(order, sorted(order))

    def test_briefing_shares_screen_with_analysis_and_tools_start_collapsed(self):
        nodes = self.document.nodes
        self.assertIn("overview-grid", nodes["briefing-workbench"][1][-1][1]["class"].split())
        for identifier in ["briefing-preview", "briefing-kind", "briefing-pdf-export", "briefing-history"]:
            self.assertTrue(any(attr.get("id") == "briefing-workbench" for _, attr in nodes[identifier][1]))
        for identifier in ["briefing-evidence", "briefing-settings"]:
            self.assertNotIn("open", nodes[identifier][0])
            self.assertTrue(any(attr.get("id") == "briefing-tools" for _, attr in nodes[identifier][1]))
        self.assertEqual(nodes["briefing-kind"][0]["aria-label"], "报表时段")
        self.assertEqual(nodes["briefing-preview"][0]["tabindex"], "0")

    def test_controls_and_existing_modules_still_exist(self):
        for identifier in ["overview-compass", "overview-freshness", "sentiment-sort",
                           "threshold-label", "runtime-strip", "detail-dialog",
                           "research-backtest-panel", "backtest-tutorial-panel"]:
            self.assertIn(identifier, self.document.nodes)

    def test_index_summary_shares_the_right_column_not_a_new_page_section(self):
        nodes = self.document.nodes
        _, parents = nodes["overview-index-quotes"]
        self.assertEqual(nodes["overview-freshness"][1], parents[:-1])
        self.assertIn("overview-summary", parents[-2][1]["class"].split())
        self.assertEqual(nodes["overview-index-quotes"][0]["tabindex"], "0")

    def test_runtime_status_sits_above_compass_without_explanatory_copy(self):
        nodes = self.document.nodes
        self.assertEqual(nodes["runtime-strip"][1], nodes["overview-compass"][1])
        self.assertIn("overview-navigation", nodes["runtime-strip"][1][-1][1]["class"].split())
        self.assertLess(list(nodes).index("runtime-strip"), list(nodes).index("overview-compass"))
        self.assertNotIn("runtime-copy", nodes)
        self.assertEqual(nodes["runtime-title"][1][-1][1]["role"], "status")
        self.assertIn("local-clock", nodes)

    def test_connection_status_is_inside_header_not_above_main_content(self):
        attrs, parents = self.document.nodes["connection-strip"]
        self.assertEqual(attrs["role"], "status")
        self.assertTrue(any(tag == "header" and "topbar" in attr.get("class", "").split()
                            for tag, attr in parents))
        self.assertFalse(any(tag == "main" for tag, _ in parents))
        self.assertIn("connection-retry", self.document.nodes)

    def test_desktop_extra_height_goes_to_feeds_not_header_workspace(self):
        css = (Path(__file__).parents[1] / "src/quant_news_monitor/ui/workbench.css").read_text(encoding="utf-8")
        desktop = css.split("@media (min-width: 1101px) and (min-height: 600px) {", 1)[1].split("@media", 1)[0]
        rules = dict(re.findall(r"([^{}]+)\{([^{}]*)\}", desktop))
        rules = {selector.strip(): body for selector, body in rules.items()}
        self.assertIn("display: flex;", rules['[data-view="overview"].active'])
        self.assertIn("flex-direction: column;", rules['[data-view="overview"].active'])
        self.assertIn("flex: 0 0 auto;", rules[".overview-workspace"])
        self.assertIn("flex: 1 1 0;", rules['[data-view="overview"] .overview-grid'])
        self.assertIn("min-height: 0;", rules['[data-view="overview"] .overview-grid'])


if __name__ == "__main__":
    unittest.main()
