from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from quant_news_monitor.news_translation import (  # noqa: E402
    NewsTranslator,
    protect_names,
    restore_names,
    translation_is_safe,
)


class TranslationSafetyTests(unittest.TestCase):
    def test_repeated_single_character_is_rejected(self):
        self.assertFalse(translation_is_safe(
            "Jensen Huang said Nvidia's new chip will ship next quarter",
            "黄黄黄"))

    def test_repeated_two_character_unit_is_rejected(self):
        self.assertFalse(translation_is_safe(
            "The company said revenue grew in the third quarter",
            "好好好好好好"))

    def test_length_collapse_is_rejected(self):
        self.assertFalse(translation_is_safe(
            "MicroStrategy shares fell sharply after the company disclosed a new convertible bond offering for investors",
            "微型微小马克思"))

    def test_good_translation_with_matching_numbers_passes(self):
        self.assertTrue(translation_is_safe(
            "Apple shares rose 0.8 percent on Tuesday after the company reported strong quarterly earnings",
            "苹果股价周二上涨0.8%，此前公司公布了强劲的季度业绩"))

    def test_number_mismatch_is_rejected(self):
        self.assertFalse(translation_is_safe(
            "Why is MP Materials tied to a $39 billion construction project?",
            "MP材料为什么和39美元的建设项目有关？"))

    def test_protected_proper_names_round_trip_and_respect_case_sensitivity(self):
        protected, mapping = protect_names("Dow Jones Futures rise as Micron and Meta rally; meta analysis continues")
        self.assertEqual(len(mapping), 3)
        self.assertIn("meta analysis", protected)
        fake_zh = protected.replace("rise as ", "上涨，").replace(" and ", "与").replace("rally; meta analysis continues", "走强")
        restored = restore_names(fake_zh, mapping)
        self.assertEqual(restored, "道琼斯期货 上涨，美光与Meta 走强")
        # Damaged placeholder triggers None so worker falls back cleanly.
        self.assertIsNone(restore_names("只剩一半译文", mapping))

    def test_backlog_cap_skips_summaries_then_everything(self):
        with tempfile.TemporaryDirectory() as folder:
            translator = NewsTranslator(Path(folder), enabled=True)
            try:
                translator._pending.update(f"fake-{i}" for i in range(250))
                _, status = translator.lookup(
                    "Nvidia shares rose after the chipmaker reported quarterly results",
                    priority=10)
                self.assertEqual(status, "waiting")
                self.assertEqual(len(translator._pending), 250)
                _, status = translator.lookup(
                    "Nvidia shares rose after the chipmaker reported quarterly results",
                    priority=0)
                self.assertEqual(status, "pending")
                translator._pending.update(f"fake-{i}" for i in range(250, 450))
                _, status = translator.lookup(
                    "Another English headline about the market today",
                    priority=0)
                self.assertEqual(status, "waiting")
            finally:
                translator.shutdown()


if __name__ == "__main__":
    unittest.main()
