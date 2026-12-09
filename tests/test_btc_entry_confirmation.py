import unittest

from research.btc_lab.entry_confirmation import (
    authorize_mark_price_entry,
    evaluate_entry_confirmation,
    BAR_15M_MS,
)


def candle(index, open_price=100.0, high=105.0, low=95.0, close=100.0):
    open_time = index * BAR_15M_MS
    return {
        "open_time_ms": open_time,
        "close_time_ms": open_time + BAR_15M_MS - 1,
        "open": open_price,
        "high": high,
        "low": low,
        "close": close,
    }


def mark_bar(open_time, price=106.0):
    return {
        "symbol": "BTCUSDT",
        "source": "binance_usdm_mark_price",
        "interval": "15m",
        "open_time_ms": open_time,
        "close_time_ms": open_time + BAR_15M_MS - 1,
        "open": price,
        "high": price + 1,
        "low": price - 1,
        "close": price,
    }


class EntryConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.base = [candle(i) for i in range(5)]

    def test_long_requires_bullish_close_above_prior_range_then_mark_entry(self):
        bars = self.base + [candle(5, 104, 107, 103, 106)]
        expected_open = bars[5]["close_time_ms"] + 1
        result = authorize_mark_price_entry(
            bars, [mark_bar(expected_open)], setup_index=4, side="LONG"
        )
        self.assertEqual(result["status"], "ENTRY_READY")
        self.assertTrue(result["trade_entry_authorized"])
        self.assertEqual(result["entry_open_time_ms"], expected_open)
        self.assertEqual(result["entry_mark_price"], 106.0)
        self.assertFalse(result["order_submitted"])

    def test_short_requires_bearish_close_below_prior_range(self):
        bars = self.base + [candle(5, 96, 97, 93, 94)]
        result = evaluate_entry_confirmation(bars, setup_index=4, side="SHORT")
        self.assertEqual(result["status"], "CONFIRMED")
        self.assertEqual(result["trigger_level"], 95.0)

    def test_intrabar_wick_without_close_break_does_not_confirm(self):
        bars = self.base + [candle(5, 100, 108, 99, 104)]
        result = evaluate_entry_confirmation(
            bars, setup_index=4, side="LONG", max_wait_bars=4
        )
        self.assertEqual(result["status"], "WAITING")
        self.assertFalse("confirmation_index" in result)

    def test_opposite_break_invalidates_setup(self):
        bars = self.base + [candle(5, 100, 101, 93, 94)]
        result = evaluate_entry_confirmation(bars, setup_index=4, side="LONG")
        self.assertEqual(result["status"], "INVALIDATED")

    def test_setup_expires_after_four_closed_bars(self):
        bars = self.base + [candle(i, 100, 104, 96, 100) for i in range(5, 9)]
        result = evaluate_entry_confirmation(
            bars, setup_index=4, side="LONG", max_wait_bars=4
        )
        self.assertEqual(result["status"], "EXPIRED")
        self.assertEqual(result["bars_elapsed"], 4)

    def test_insufficient_future_bars_remain_waiting_not_expired(self):
        bars = self.base + [candle(5, 100, 104, 96, 100)]
        result = evaluate_entry_confirmation(
            bars, setup_index=4, side="LONG", max_wait_bars=4
        )
        self.assertEqual(result["status"], "WAITING")
        self.assertEqual(result["bars_remaining"], 3)

    def test_missing_interval_blocks_confirmation(self):
        bars = self.base + [candle(6, 104, 107, 103, 106)]
        result = evaluate_entry_confirmation(bars, setup_index=4, side="LONG")
        self.assertEqual(result["status"], "DATA_GAP")

    def test_missing_mark_price_blocks_entry_after_confirm(self):
        bars = self.base + [candle(5, 104, 107, 103, 106)]
        result = authorize_mark_price_entry(
            bars, [], setup_index=4, side="LONG"
        )
        self.assertEqual(result["status"], "MISSING_ENTRY_MARK_PRICE")
        self.assertFalse(result["trade_entry_authorized"])

    def test_last_price_cannot_be_used_as_mark_price_entry(self):
        bars = self.base + [candle(5, 104, 107, 103, 106)]
        expected_open = bars[5]["close_time_ms"] + 1
        wrong_source = mark_bar(expected_open)
        wrong_source["source"] = "binance_usdm"
        result = authorize_mark_price_entry(
            bars, [wrong_source], setup_index=4, side="LONG"
        )
        self.assertEqual(result["status"], "INVALID_MARK_PRICE_DATA")
        self.assertFalse(result["trade_entry_authorized"])

    def test_invalid_side_and_parameters_are_rejected(self):
        with self.assertRaises(ValueError):
            evaluate_entry_confirmation(self.base, setup_index=4, side="FLAT")
        with self.assertRaises(ValueError):
            evaluate_entry_confirmation(
                self.base, setup_index=4, side="LONG", max_wait_bars=0
            )


if __name__ == "__main__":
    unittest.main()
