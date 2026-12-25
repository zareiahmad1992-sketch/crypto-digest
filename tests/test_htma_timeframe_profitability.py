import unittest
import htma_timeframe_profitability as bt


class TimeframeProfitabilityTests(unittest.TestCase):
    def candle(self, ts, op, hi, lo, close):
        return {"timestamp_ms": ts, "open": op, "high": hi, "low": lo, "close": close, "volume": 10.0}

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

    def test_next_bar_open_is_entry_and_stop_wins_ambiguous_bar(self):
        bars = [
            self.candle(0, 100, 101, 99, 100),
            self.candle(900000, 100, 103, 97, 100),
            self.candle(1800000, 100, 101, 99, 100),
        ]
        signal = {"direction": "LONG", "timestamp_ms": 0, "atr": 1.0}
        trade = bt._trade_one(bars, 0, signal, "15m", max_hold_hours=1)
        self.assertEqual(trade["entry"], 100)
        self.assertEqual(trade["exit_reason"], "SL")
        self.assertAlmostEqual(trade["gross_r"], -1.0)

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
