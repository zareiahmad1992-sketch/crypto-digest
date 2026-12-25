import unittest
from unittest.mock import patch
import htma_timeframe_profitability as bt


class TimeframeProfitabilityTests(unittest.TestCase):
    def candle(self, ts, op, hi, lo, close):
        return {"timestamp_ms": ts, "open": op, "high": hi, "low": lo, "close": close, "volume": 10.0}

    def signal(self, direction="LONG"):
        return {"direction": direction, "timestamp_ms": 0, "atr": 1.0}

    def test_resample_uses_only_four_complete_quarters(self):
        rows = [self.candle(i * 900000, 100+i, 102+i, 99+i, 101+i) for i in range(4)]
        out = bt.resample_1h(rows)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["open"], 100)
        self.assertEqual(out[0]["close"], 104)
        self.assertEqual(out[0]["volume"], 40)

    def test_resample_drops_incomplete_hour(self):
        rows = [self.candle(i * 900000, 100+i, 102+i, 99+i, 101+i) for i in range(3)]
        self.assertEqual(bt.resample_1h(rows), [])

    def test_next_bar_open_entry_and_stop_first_on_ambiguous_bar(self):
        bars = [self.candle(0,100,101,99,100), self.candle(900000,100,103,97,100)]
        trade = bt._trade_one(bars, 0, self.signal(), "15m")
        self.assertEqual(trade["entry"], 100)
        self.assertEqual(trade["exit_reason"], "SL")
        self.assertAlmostEqual(trade["gross_r"], -1.0)

    def test_tp1_moves_remaining_stop_to_breakeven_on_next_bar(self):
        bars = [
            self.candle(0,100,101,99,100),
            self.candle(900000,100,102,99.5,101),
            self.candle(1800000,100.5,101,99.9,100.2),
        ]
        trade = bt._trade_one(bars, 0, self.signal(), "15m")
        self.assertEqual(trade["exit_reason"], "BE")
        self.assertAlmostEqual(trade["gross_r"], 1/3, places=6)

    def test_tp2_moves_remaining_stop_to_tp1(self):
        bars = [
            self.candle(0,100,101,99,100),
            self.candle(900000,100,104,99,103),
            self.candle(1800000,103,103.5,101.9,102.5),
        ]
        trade = bt._trade_one(bars, 0, self.signal(), "15m")
        self.assertEqual(trade["exit_reason"], "TP1_STOP")
        self.assertAlmostEqual(trade["gross_r"], 4/3, places=6)

    def test_tp3_closes_all_three_equal_tranches(self):
        bars = [self.candle(0,100,101,99,100), self.candle(900000,100,106,99,105)]
        trade = bt._trade_one(bars, 0, self.signal(), "15m")
        self.assertEqual(trade["exit_reason"], "TP3")
        self.assertAlmostEqual(trade["gross_r"], 2.0, places=6)

    def test_unresolved_trade_is_censored_not_falsely_closed(self):
        bars = [self.candle(0,100,101,99,100), self.candle(900000,100,101,99,100)]
        trade = bt._trade_one(bars, 0, self.signal(), "15m")
        self.assertTrue(trade["censored"])

    def test_cost_stress_reduces_net_expectancy(self):
        trades = [{"direction":"LONG","gross_r":1.0,"fee_base_r":0.1,"slippage_base_r":0.05,"entry_ms":1}]
        one = bt.metrics(trades, 1.0)
        two = bt.metrics(trades, 2.0)
        self.assertGreater(one["net_expectancy_r"], two["net_expectancy_r"])

    def test_pagination_continues_when_boundary_filter_reduces_page_to_1499(self):
        step, start = 900000, (1700000000000 // 900000) * 900000
        end = start + 3001 * step
        def fake_fetch(url, params, timeout=25):
            cursor = int(params["startTime"])
            stamps = list(range(max(0, cursor-step), end, step))[:1500]
            return {"returnCode": 0, "result": [
                {"s":"test_usdt","t":ts,"o":"100","h":"101","l":"99","c":"100","v":"10"}
                for ts in stamps
            ]}
        rows = bt.fetch_15m_history("test_usdt", start, end, fetch_json=fake_fetch, sleep=lambda _: None)
        self.assertEqual(len(rows), 3001)
        self.assertEqual(rows[0]["timestamp_ms"], start)
        self.assertEqual(rows[-1]["timestamp_ms"], end-step)

    def test_directional_routes_keep_long_and_filter_short_with_trend_macd(self):
        bars = [
            self.candle(1700000000000,100,101,99,100),
            self.candle(1700000900000,100,101,99,100),
            self.candle(1700001800000,100,101,99,100),
        ]
        signals = [
            {"direction":"LONG","timestamp_ms":bars[0]["timestamp_ms"],"atr":1.0},
            {"direction":"SHORT","timestamp_ms":bars[1]["timestamp_ms"],"atr":1.0},
            {"direction":"SHORT","timestamp_ms":bars[2]["timestamp_ms"],"atr":1.0},
        ]
        filters = {"trend_bear":[False,True,True],"macd_bear":[False,True,False]}
        with patch.object(bt, "calculate", return_value={"signals":signals}), \
             patch.object(bt, "trend_macd_indicators", return_value=filters):
            selected = bt.build_signal_map(bars)
        self.assertIn(bars[0]["timestamp_ms"], selected)  # LONG is unchanged
        self.assertIn(bars[1]["timestamp_ms"], selected)  # confirmed SHORT
        self.assertNotIn(bars[2]["timestamp_ms"], selected)  # unconfirmed SHORT

    def test_validation_rejects_missing_intervals(self):
        rows = [self.candle(0,100,101,99,100), self.candle(1800000,100,101,99,100)]
        ok, reason = bt.validate_series(rows, "15m", 0, 2700000)
        self.assertFalse(ok)
        self.assertEqual(reason, "missing_or_duplicate_interval")


if __name__ == "__main__":
    unittest.main()
