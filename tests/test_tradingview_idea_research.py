import unittest

import tradingview_idea_research as tv


def candles(count=16, start=100.0, step=1.0):
    rows = []
    for i in range(count):
        close = start + i * step
        rows.append({"time": i * 900_000, "open": close - 0.2,
                     "high": close + 0.5, "low": close - 0.5,
                     "close": close, "volume": 10.0})
    return rows


class TradingViewIdeaResearchTests(unittest.TestCase):
    def test_efficiency_ratio_trending_series(self):
        self.assertAlmostEqual(tv.efficiency_ratio([1, 2, 3, 4, 5]), 1.0)

    def test_choppiness_is_lower_for_directional_series(self):
        rows = candles(16)
        value = tv.choppiness_index(rows, 14)
        self.assertIsNotNone(value)
        self.assertLess(value, 55)

    def test_rsi_rising_series(self):
        self.assertEqual(tv.rsi_value(list(range(1, 20)), 14), 100.0)

    def test_donchian_breakout_uses_prior_channel_and_ema200(self):
        rows = candles(210, start=100.0, step=0.05)
        rows[-1]["close"] = 130.0
        rows[-1]["open"] = 129.0
        rows[-1]["high"] = 131.0
        candidate = {"side": "LONG", "trigger_ms": rows[-1]["time"]}
        self.assertTrue(tv.passes_donchian_ema200(candidate, rows))

    def test_donchian_does_not_use_future_candles(self):
        rows = candles(210, start=100.0, step=0.05)
        rows[-1]["close"] = 130.0
        rows[-1]["high"] = 131.0
        candidate = {"side": "LONG", "trigger_ms": rows[-2]["time"]}
        self.assertFalse(tv.passes_donchian_ema200(candidate, rows))

    def test_new_filters_reject_insufficient_history(self):
        rows = candles(40)
        candidate = {"side": "LONG", "trigger_ms": rows[-1]["time"]}
        self.assertFalse(tv.passes_donchian_ema200(candidate, rows))
        self.assertFalse(tv.passes_squeeze_release(candidate, rows))
        self.assertFalse(tv.passes_adaptive_momentum(candidate, rows))

    def test_limit_buy_waits_for_touch_and_fills_at_limit(self):
        rows = [
            {"time": 100, "open": 101, "high": 102, "low": 100.5, "close": 101, "volume": 1},
            {"time": 200, "open": 100.5, "high": 101, "low": 99.8, "close": 100, "volume": 1},
        ]
        candidate = {"symbol": "btc_usdt", "side": "LONG", "entry_ms": 100,
                     "entry": 101, "trigger_close": 100, "trigger_ms": 0}
        result = tv.limit_fill(candidate, rows)
        self.assertEqual(result["entry"], 100)
        self.assertEqual(result["entry_ms"], 200)

    def test_limit_sell_gap_through_fills_at_better_open(self):
        rows = [{"time": 100, "open": 101, "high": 102, "low": 100, "close": 101, "volume": 1}]
        candidate = {"symbol": "btc_usdt", "side": "SHORT", "entry_ms": 100,
                     "entry": 99, "trigger_close": 100, "trigger_ms": 0}
        result = tv.limit_fill(candidate, rows)
        self.assertEqual(result["entry"], 101)

    def test_limit_unfilled_returns_none(self):
        rows = [{"time": i, "open": 101, "high": 102, "low": 100.5, "close": 101, "volume": 1}
                for i in range(5)]
        candidate = {"symbol": "btc_usdt", "side": "LONG", "entry_ms": 0,
                     "entry": 101, "trigger_close": 100, "trigger_ms": 0}
        self.assertIsNone(tv.limit_fill(candidate, rows))


if __name__ == "__main__":
    unittest.main()
