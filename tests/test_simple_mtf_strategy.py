import unittest
from unittest.mock import patch

from simple_mtf_strategy import aligned_direction, opposing_order_block, order_block_target
import futures_alerts as engine


class SimpleMultiTimeframeTests(unittest.TestCase):
    def test_long_requires_all_four_trend_checks_bullish(self):
        self.assertEqual(aligned_direction("BULLISH", "BULLISH", "BULLISH", "BULLISH"), "BULLISH")

    def test_short_requires_all_four_trend_checks_bearish(self):
        self.assertEqual(aligned_direction("BEARISH", "BEARISH", "BEARISH", "BEARISH"), "BEARISH")

    def test_mixed_or_unknown_trend_blocks_entry(self):
        self.assertIsNone(aligned_direction("BULLISH", "BULLISH", "BEARISH", "BULLISH"))
        self.assertIsNone(aligned_direction("BULLISH", "UNKNOWN", "BULLISH", "BULLISH"))

    def test_long_target_is_near_edge_of_bearish_order_block(self):
        self.assertEqual(order_block_target({"low": 105, "high": 108}, "LONG"), 105.0)

    def test_short_target_is_near_edge_of_bullish_order_block(self):
        self.assertEqual(order_block_target({"low": 92, "high": 95}, "SHORT"), 95.0)


    def test_live_engine_blocks_mixed_timeframe_direction(self):
        context = {"btc_4h": "BULLISH", "btc_1h": "BULLISH",
                   "symbol_4h": "BEARISH", "symbol_1h": "BULLISH",
                   "order_block_30m": {"low": 105, "high": 108}}
        setup, reason = engine.evaluate_setup(
            "eth_usdt", [{}] * 60, "BULLISH", lambda: 100.0, lambda: "BULLISH",
            now=1, mtf_context=context,
        )
        self.assertIsNone(setup)
        self.assertEqual(reason, "trend_mismatch")

    def test_live_engine_requires_30m_order_block(self):
        context = {"btc_4h": "BULLISH", "btc_1h": "BULLISH",
                   "symbol_4h": "BULLISH", "symbol_1h": "BULLISH",
                   "order_block_30m": None}
        setup, reason = engine.evaluate_setup(
            "eth_usdt", [{}] * 60, "BULLISH", lambda: 100.0, lambda: "BULLISH",
            now=1, mtf_context=context,
        )
        self.assertIsNone(setup)
        self.assertEqual(reason, "no_order_block")

    @patch("simple_mtf_strategy.latest_order_block")
    def test_fresh_opposing_order_block_is_accepted(self, detect):
        detect.return_value = {"side": "SHORT", "index": 20, "detected_at_index": 25,
                               "low": 100.0, "high": 101.0, "invalidated": False}
        candles = [{"low": 110.0, "high": 111.0} for _ in range(40)]
        self.assertIsNotNone(opposing_order_block(candles, "LONG"))

    @patch("simple_mtf_strategy.latest_order_block")
    def test_retested_order_block_is_rejected(self, detect):
        detect.return_value = {"side": "SHORT", "index": 20, "detected_at_index": 25,
                               "low": 100.0, "high": 101.0, "invalidated": False}
        candles = [{"low": 110.0, "high": 111.0} for _ in range(40)]
        candles[35] = {"low": 100.5, "high": 102.0}
        self.assertIsNone(opposing_order_block(candles, "LONG"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
