import math
import unittest

from futures_mtf_research import (
    evaluate_futures_mtf_research,
    futures_regime_1h,
    futures_regime_4h,
)


def make_candles(count, interval_ms, base=100.0, slope=0.015):
    rows = []
    for i in range(count):
        close = base + slope * i + 1.8 * math.sin(i / 4.0)
        open_price = close - 0.15 * math.cos(i / 3.0)
        rows.append({
            "time": i * interval_ms,
            "open": open_price,
            "high": max(open_price, close) + 0.8,
            "low": min(open_price, close) - 0.8,
            "close": close,
            "volume": 100.0 + (i % 7) * 5.0,
        })
    return rows


class FuturesMtfResearchTests(unittest.TestCase):
    def test_1h_regime_needs_warmup(self):
        self.assertEqual(futures_regime_1h(make_candles(40, 3_600_000)), "UNKNOWN")

    def test_4h_regime_needs_warmup(self):
        self.assertEqual(futures_regime_4h(make_candles(50, 14_400_000)), "UNKNOWN")

    def test_1h_flat_market_is_not_called_bullish(self):
        flat = [{
            "time": i * 3_600_000, "open": 100.0, "high": 101.0,
            "low": 99.0, "close": 100.0, "volume": 100.0,
        } for i in range(80)]
        self.assertEqual(futures_regime_1h(flat), "NEUTRAL")

    def test_research_context_assigns_features_to_futures_timeframes(self):
        rows_4h = make_candles(100, 14_400_000, slope=0.06)
        rows_1h = make_candles(180, 3_600_000, slope=0.02)
        rows_15m = make_candles(240, 900_000, slope=0.005)
        result = evaluate_futures_mtf_research(rows_4h, rows_1h, rows_15m)
        self.assertEqual(result["status"], "OK")
        self.assertEqual(result["timeframes"]["regime"], "4h")
        self.assertEqual(result["timeframes"]["structure"], "1h")
        self.assertEqual(result["timeframes"]["breakout_confirmation"], "15m")
        self.assertEqual(result["timeframes"]["flag_pattern"], "4h")
        self.assertFalse(result["execution_eligible"])
        self.assertIn("levels", result["support_resistance_1h"])
        self.assertIn("setups", result["stochastic_reversal_1h"])

    def test_non_chronological_input_is_rejected(self):
        rows_4h = make_candles(80, 14_400_000)
        rows_1h = make_candles(100, 3_600_000)
        rows_15m = make_candles(100, 900_000)
        rows_15m[-1]["time"] = rows_15m[-2]["time"]
        with self.assertRaises(ValueError):
            evaluate_futures_mtf_research(rows_4h, rows_1h, rows_15m)


if __name__ == "__main__":
    unittest.main()
