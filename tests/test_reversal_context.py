import unittest
from unittest.mock import patch

from reversal_context import classify_reversal_context


def candles_from_closes(closes):
    return [
        {"open": close, "high": 100.0, "low": 0.0, "close": close, "volume": 100.0}
        for close in closes
    ]


BEARISH_CLOUD = {
    "cloud_top": 80.0, "cloud_bottom": 70.0,
    "senkou_a": 72.0, "senkou_b": 78.0,
}


class ReversalContextTests(unittest.TestCase):
    def snapshot(self, low=49.0, high=51.0):
        return {
            "atr": 2.0,
            "levels": [{
                "role": "SUPPORT", "status": "ACTIVE",
                "low": low, "high": high, "center": (low + high) / 2,
                "score": 80.0, "timeframe": "1h",
            }],
        }

    @patch("reversal_context.ichimoku_values", side_effect=[BEARISH_CLOUD, BEARISH_CLOUD])
    def test_bullish_stochastic_reversal_is_labeled_countertrend(self, _cloud):
        closes = [10.0] * 20 + [50.0]
        result = classify_reversal_context(
            candles_from_closes(closes), candles_from_closes([60.0] * 80),
            self.snapshot(),
        )
        self.assertEqual(result["status"], "SETUP_FOUND")
        setup = result["setups"][0]
        self.assertEqual(setup["side"], "LONG")
        self.assertEqual(setup["status"], "POTENTIAL_REVERSAL")
        self.assertEqual(setup["trend_alignment"], "COUNTERTREND")
        self.assertTrue(setup["stochastic"]["exiting_oversold"])

    @patch("reversal_context.ichimoku_values", side_effect=[BEARISH_CLOUD, BEARISH_CLOUD])
    def test_oversold_at_support_is_watch_until_closed_bar_trigger(self, _cloud):
        result = classify_reversal_context(
            candles_from_closes([10.0] * 22),
            candles_from_closes([60.0] * 80), self.snapshot(low=9.0, high=11.0),
        )
        self.assertEqual(result["setups"][0]["status"], "WATCH")

    @patch("reversal_context.ichimoku_values", side_effect=[BEARISH_CLOUD, BEARISH_CLOUD])
    def test_far_support_does_not_create_setup(self, _cloud):
        result = classify_reversal_context(
            candles_from_closes([10.0] * 22),
            candles_from_closes([60.0] * 80), self.snapshot(low=1.0, high=2.0),
        )
        self.assertEqual(result["status"], "NO_SETUP")
        self.assertEqual(result["setups"], [])


    @patch("reversal_context.ichimoku_values", side_effect=[BEARISH_CLOUD, BEARISH_CLOUD])
    def test_mid_range_stochastic_cross_is_not_a_reversal_trigger(self, _cloud):
        result = classify_reversal_context(
            candles_from_closes([10.0] * 18 + [50.0] * 4),
            candles_from_closes([60.0] * 80), self.snapshot(),
        )
        self.assertEqual(result["status"], "NO_SETUP")

    def test_invalid_distance_threshold_rejected(self):
        with self.assertRaises(ValueError):
            classify_reversal_context([], [], {}, near_atr=0)


if __name__ == "__main__":
    unittest.main()
