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

    def test_30m_displacement_and_bos_create_unmitigated_order_block(self):
        rows = bars("30m", 20, "flat")
        rows[14].update({"open": 100.5, "high": 100.7, "low": 99.8, "close": 100.0})
        rows[15].update({"open": 100.1, "high": 103.2, "low": 100.0, "close": 103.0})
        zones = detect_order_blocks_30m(rows)
        self.assertTrue(any(z["type"] == "BULLISH" for z in zones))
        rows[-1].update({"open": 100.0, "high": 100.2, "low": 99.4, "close": 99.7})
        zones_after_mitigation = detect_order_blocks_30m(rows)
        self.assertFalse(any(z["type"] == "BULLISH" for z in zones_after_mitigation))

    def test_higher_timeframe_candle_after_historical_trigger_is_rejected(self):
        step15 = TIMEFRAME_MS["15m"]
        start15 = (1_700_000_000_000 // step15) * step15
        rows15 = bars("15m", 60, start=start15)
        trigger_close = rows15[40]["close_time_ms"]
        final_close = rows15[-1]["close_time_ms"]
        step4h = TIMEFRAME_MS["4h"]
        future_4h_close = ((trigger_close + 1) // step4h + 1) * step4h - 1
        self.assertLess(future_4h_close, final_close)
        rows4h = bars("4h", 50, start=future_4h_close - 50 * step4h + 1)
        step1h = TIMEFRAME_MS["1h"]
        future_1h_close = ((trigger_close + 1) // step1h + 1) * step1h - 1
        rows1h = bars("1h", 50, start=future_1h_close - 50 * step1h + 1)
        step30 = TIMEFRAME_MS["30m"]
        last30_close = ((trigger_close + 1) // step30) * step30 - 1
        rows30 = bars("30m", 16, start=last30_close - 16 * step30 + 1)
        result = build_mtf_setup(rows4h, rows1h, rows30, rows15, entry_index=40)
        self.assertEqual(result["reason"], "FUTURE_HTF_CANDLE")


if __name__ == "__main__":
    unittest.main()
