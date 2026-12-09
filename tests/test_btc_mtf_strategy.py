import unittest

from research.btc_lab.mtf_strategy import (
    build_mtf_setup, classify_trend, detect_order_blocks_30m,
    TIMEFRAME_MS,
)


def bars(interval, n, trend="up", start=None):
    step = TIMEFRAME_MS[interval]
    start = (1_700_000_000_000 // step) * step if start is None else start
    out = []
    for i in range(n):
        base = 100 + i * (0.5 if trend == "up" else -0.5)
        if trend == "flat":
            base = 100
        out.append({
            "open_time_ms": start + i * step,
            "close_time_ms": start + (i + 1) * step - 1,
            "open": base - 0.1, "high": base + 0.4,
            "low": base - 0.4, "close": base,
        })
    return out


class MTFStrategyTests(unittest.TestCase):
    def test_trend_requires_50_closed_bars(self):
        with self.assertRaises(ValueError):
            classify_trend(bars("4h", 49), "4h")
        self.assertEqual(classify_trend(bars("4h", 60), "4h")["direction"], "BULLISH")
        self.assertEqual(classify_trend(bars("4h", 60, "down"), "4h")["direction"], "BEARISH")

    def test_gapped_candles_fail_closed(self):
        rows = bars("30m", 20)
        rows[-1]["open_time_ms"] += TIMEFRAME_MS["30m"]
        rows[-1]["close_time_ms"] += TIMEFRAME_MS["30m"]
        with self.assertRaises(ValueError):
            detect_order_blocks_30m(rows)

    def test_neutral_higher_timeframe_blocks_setup(self):
        result = build_mtf_setup(
            bars("4h", 60, "flat"), bars("1h", 60),
            bars("30m", 60), bars("15m", 60),
        )
        self.assertEqual(result["reason"], "HTF_TREND_NOT_ALIGNED")

    def test_conflicting_higher_timeframes_block_setup(self):
        result = build_mtf_setup(
            bars("4h", 60, "up"), bars("1h", 60, "down"),
            bars("30m", 60), bars("15m", 60),
        )
        self.assertEqual(result["reason"], "HTF_TREND_NOT_ALIGNED")

    def test_no_entry_authorization_or_order_submission(self):
        # A valid trend alone never produces authorization.
        result = build_mtf_setup(
            bars("4h", 60), bars("1h", 60),
            bars("30m", 60), bars("15m", 60),
        )
        self.assertFalse(result.get("trade_entry_authorized", False))
        self.assertFalse(result.get("order_submitted", False))


if __name__ == "__main__":
    unittest.main()
