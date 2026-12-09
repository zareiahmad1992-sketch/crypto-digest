import unittest

from research.btc_lab.threshold_sweep import _candidate_predictions


class BTCThresholdSweepTests(unittest.TestCase):
    def test_breakout_without_filter_preserves_breakout_direction(self):
        row = {"breakout_20": "BULLISH", "ema4h": "BEARISH", "roc4h_24h": -0.01}
        self.assertEqual(_candidate_predictions(row, 20, "none", 0.0), "BULLISH")

    def test_ema_filter_requires_timeframe_agreement(self):
        row = {"breakout_20": "BULLISH", "ema4h": "BEARISH", "roc4h_24h": 0.01}
        self.assertEqual(_candidate_predictions(row, 20, "ema4h", 0.0), "NEUTRAL")
        row["ema4h"] = "BULLISH"
        self.assertEqual(_candidate_predictions(row, 20, "ema4h", 0.0), "BULLISH")

    def test_roc_filter_requires_threshold_and_same_direction(self):
        row = {"breakout_20": "BULLISH", "ema4h": "BULLISH", "roc4h_24h": 0.001}
        self.assertEqual(_candidate_predictions(row, 20, "roc4h", 0.0025), "NEUTRAL")
        row["roc4h_24h"] = 0.01
        self.assertEqual(_candidate_predictions(row, 20, "roc4h", 0.0025), "BULLISH")
        row["roc4h_24h"] = -0.01
        self.assertEqual(_candidate_predictions(row, 20, "roc4h", 0.0025), "NEUTRAL")


if __name__ == "__main__":
    unittest.main()
