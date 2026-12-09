import unittest

from research.btc_lab.btc_candidate_lab import (
    atr_wilder,
    donchian,
    ema,
    metrics,
    rsi_wilder,
)


class BTCCandidateLabUnitTests(unittest.TestCase):
    def test_ema_uses_sma_seed_and_recursive_update(self):
        values = [10.0, 12.0, 14.0, 16.0]
        result = ema(values, 2)
        self.assertIsNone(result[0])
        self.assertAlmostEqual(result[1], 11.0)
        self.assertAlmostEqual(result[2], 13.0)
        self.assertAlmostEqual(result[3], 15.0)

    def test_wilder_atr_has_seed_then_recursive_update(self):
        rows = [
            {"high": 11.0, "low": 9.0, "close": 10.0},
            {"high": 13.0, "low": 10.0, "close": 12.0},
            {"high": 14.0, "low": 11.0, "close": 13.0},
        ]
        result = atr_wilder(rows, period=2)
        self.assertIsNone(result[0])
        self.assertAlmostEqual(result[1], 2.5)
        self.assertAlmostEqual(result[2], 2.75)

    def test_rsi_wilder_bounds_and_monotonic_series(self):
        rising = [float(i) for i in range(20)]
        result = rsi_wilder(rising, period=5)
        self.assertIsNone(result[4 - 1])
        self.assertAlmostEqual(result[-1], 100.0)
        self.assertTrue(all(value is None or 0 <= value <= 100 for value in result))

    def test_donchian_excludes_current_candle(self):
        rows = [
            {"high": 10.0, "low": 5.0},
            {"high": 12.0, "low": 4.0},
            {"high": 30.0, "low": 1.0},
        ]
        high, low = donchian(rows, lookback=2)
        self.assertIsNone(high[1])
        self.assertEqual(high[2], 12.0)
        self.assertEqual(low[2], 4.0)

    def test_always_neutral_baseline_and_directional_metrics(self):
        predictions = ["NEUTRAL", "BULLISH", "BEARISH", "BULLISH"]
        actuals = ["NEUTRAL", "BULLISH", "NEUTRAL", "BEARISH"]
        result = metrics(predictions, actuals)
        self.assertEqual(result["n"], 4)
        self.assertAlmostEqual(result["accuracy"], 0.5)
        self.assertAlmostEqual(result["always_neutral_accuracy"], 0.5)
        self.assertAlmostEqual(result["delta_vs_always_neutral_pp"], 0.0)
        self.assertAlmostEqual(result["signal_rate"], 0.75)
        self.assertAlmostEqual(
            result["directional_precision_including_neutral_misses"], 1 / 3
        )
        self.assertAlmostEqual(
            result["sign_accuracy_when_outcome_is_directional"], 0.5
        )
        self.assertAlmostEqual(result["directional_event_coverage"], 0.5)

    def test_invalid_or_empty_metrics_are_handled(self):
        self.assertEqual(metrics([], []), {"n": 0})


if __name__ == "__main__":
    unittest.main()
