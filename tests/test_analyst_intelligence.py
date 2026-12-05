import os
import tempfile
import unittest
from unittest.mock import patch

from analyst_intelligence import extract_trade_idea, record_analyst_post


class AnalystIntelligenceTests(unittest.TestCase):
    def test_extracts_complete_long_idea(self):
        idea = extract_trade_idea("BTCUSDT LONG\nEntry: 67000\nSL: 66000\nTP1: 68000\nTP2: 69000\n15m")
        self.assertTrue(idea["candidate"])
        self.assertEqual(idea["symbol"], "BTC")
        self.assertEqual(idea["side"], "LONG")
        self.assertEqual(idea["entry"], 67000.0)
        self.assertEqual(idea["stop_loss"], 66000.0)
        self.assertEqual(idea["take_profits"], [68000.0, 69000.0])
        self.assertTrue(idea["requires_human_review"])

    def test_persian_digits_and_short_idea(self):
        idea = extract_trade_idea("اتریوم ETH شورت ورود: ۳۵۰۰ حد ضرر: ۳۶۰۰ هدف اول: ۳۴۰۰")
        self.assertEqual(idea["symbol"], "ETH")
        self.assertEqual(idea["side"], "SHORT")
        self.assertEqual(idea["entry"], 3500.0)
        self.assertEqual(idea["stop_loss"], 3600.0)

    def test_ambiguous_or_commentary_only_is_not_candidate(self):
        self.assertFalse(extract_trade_idea("BTC ممکن است امروز نوسان داشته باشد")["candidate"])
        self.assertIsNone(extract_trade_idea("BTC LONG یا SHORT؟")["side"])

    def test_archive_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "analyst_signals.json")
            with patch("analyst_intelligence.SIGNALS_FILE", path):
                record_analyst_post("channel", "42", "https://t.me/channel/42", "BTC LONG Entry: 10 SL: 9")
                record_analyst_post("channel", "42", "https://t.me/channel/42", "BTC LONG Entry: 10 SL: 9")
                import json
                with open(path, encoding="utf-8") as handle:
                    rows = json.load(handle)
                self.assertEqual(len(rows), 1)


if __name__ == "__main__":
    unittest.main()
