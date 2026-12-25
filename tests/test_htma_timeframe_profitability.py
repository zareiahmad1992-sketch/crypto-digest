import unittest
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

    def test_validation_rejects_missing_intervals(self):
        rows = [self.candle(0,100,101,99,100), self.candle(1800000,100,101,99,100)]
        ok, reason = bt.validate_series(rows, "15m", 0, 3600000)
        self.assertFalse(ok)
        self.assertEqual(reason, "missing_or_duplicate_interval")


if __name__ == "__main__":
    unittest.main()
