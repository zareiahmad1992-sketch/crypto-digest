import unittest
from boswaves_historical_net_pnl_backtest import (evaluate_trade, ALLOCATIONS, diagnostic_group, build_exit_diagnostics)


class NetPnlScenarioTests(unittest.TestCase):
    def event(self, direction="LONG"):
        long = direction == "LONG"
        entry = 100.0
        return {
            "symbol": "abc_usdt", "direction": direction, "candle_open_ms": 100,
            "signal_price": entry, "stop": 90.0 if long else 110.0,
            "trade_id": "abc:100",
            "targets": [
                {"index": 1, "price": 110.0 if long else 90.0},
                {"index": 2, "price": 120.0 if long else 80.0},
                {"index": 3, "price": 130.0 if long else 70.0},
                {"index": 4, "price": 140.0 if long else 60.0},
            ],
        }

    def candles(self, *rows):
        return [{"timestamp_ms": ts, "open": op, "high": hi, "low": lo, "close": cl}
                for ts, op, hi, lo, cl in rows]

    def test_tp1_then_same_candle_breakeven_stop_closes_remaining_long(self):
        candles = self.candles((100,100,101,99,100), (101,100,111,99,108))
        row = evaluate_trade(self.event("LONG"), candles, {}, ALLOCATIONS["equal_25_each"], 0, 0)
        self.assertEqual(row["outcome"], "SL_after_TP")
        self.assertEqual(row["tp_hits"], [1])
        self.assertAlmostEqual(row["gross_r"], 0.25)
        self.assertEqual(row["fills"][-1]["type"], "stop_after_same_candle_tp")

    def test_tp1_then_same_candle_breakeven_stop_closes_remaining_short(self):
        candles = self.candles((100,100,101,99,100), (101,100,101,89,92))
        row = evaluate_trade(self.event("SHORT"), candles, {}, ALLOCATIONS["equal_25_each"], 0, 0)
        self.assertEqual(row["outcome"], "SL_after_TP")
        self.assertEqual(row["tp_hits"], [1])
        self.assertAlmostEqual(row["gross_r"], 0.25)

    def test_original_stop_wins_same_candle_target_ambiguity_long(self):
        candles = self.candles((100,100,101,99,100), (101,100,111,89,105))
        row = evaluate_trade(self.event("LONG"), candles, {}, ALLOCATIONS["equal_25_each"], 0, 0)
        self.assertEqual(row["outcome"], "SL_before_TP")
        self.assertAlmostEqual(row["gross_r"], -1.0)
        self.assertEqual(row["tp_hits"], [])

    def test_original_stop_wins_same_candle_target_ambiguity_short(self):
        candles = self.candles((100,100,101,99,100), (101,100,111,89,95))
        row = evaluate_trade(self.event("SHORT"), candles, {}, ALLOCATIONS["equal_25_each"], 0, 0)
        self.assertEqual(row["outcome"], "SL_before_TP")
        self.assertAlmostEqual(row["gross_r"], -1.0)
        self.assertEqual(row["tp_hits"], [])

    def test_gap_through_stop_fills_at_open_long(self):
        candles = self.candles((100,100,101,99,100), (101,85,95,80,90))
        row = evaluate_trade(self.event("LONG"), candles, {}, ALLOCATIONS["equal_25_each"], 0, 0)
        self.assertEqual(row["outcome"], "SL_before_TP")
        self.assertEqual(row["fills"][0]["price"], 85.0)
        self.assertAlmostEqual(row["gross_r"], -1.5)

    def test_gap_through_stop_fills_at_open_short(self):
        candles = self.candles((100,100,101,99,100), (101,115,120,105,110))
        row = evaluate_trade(self.event("SHORT"), candles, {}, ALLOCATIONS["equal_25_each"], 0, 0)
        self.assertEqual(row["outcome"], "SL_before_TP")
        self.assertEqual(row["fills"][0]["price"], 115.0)
        self.assertAlmostEqual(row["gross_r"], -1.5)

    def test_opposite_flip_exits_remaining_at_flip_close(self):
        candles = self.candles((100,100,101,99,100), (101,100,105,95,102), (102,102,106,98,104))
        row = evaluate_trade(self.event("LONG"), candles, {102: 104.0},
                             ALLOCATIONS["equal_25_each"], 0, 0)
        self.assertEqual(row["outcome"], "reversal")
        self.assertEqual(row["fills"][-1]["type"], "reversal")
        self.assertEqual(row["fills"][-1]["price"], 104.0)


    def test_diagnostic_group_reports_reversal_duration_and_direction(self):
        rows = [{
            "net_r": 0.5, "gross_r": 0.6, "cost_r": 0.1, "outcome": "reversal",
            "entry_ts": 1000, "exit_ts": 3601000, "direction": "LONG",
            "fills": [{"type": "reversal"}], "tp_hits": [1],
        }]
        result = diagnostic_group(rows)
        self.assertEqual(result["trades"], 1)
        self.assertEqual(result["avg_duration_hours"], 1.0)
        self.assertEqual(result["by_direction"]["LONG"]["trades"], 1)
        self.assertEqual(result["by_tp_progress"]["1"]["trades"], 1)

    def test_exit_diagnostics_separates_same_candle_and_later_partial_stops(self):
        base = {
            "net_r": -0.1, "gross_r": 0.0, "cost_r": 0.1, "outcome": "SL_after_TP",
            "entry_ts": 1000, "exit_ts": 3601000, "direction": "SHORT",
            "tp_hits": [1], "symbol": "abc_usdt", "fills": [],
        }
        same = {**base, "fills": [{"type": "TP1"}, {"type": "stop_after_same_candle_tp"}]}
        later = {**base, "fills": [{"type": "TP1"}, {"type": "stop"}]}
        reversal = {**base, "outcome": "reversal", "fills": [{"type": "reversal"}]}
        ranked = [{"symbol": "abc_usdt", "expectancy_r": -0.1}]
        result = build_exit_diagnostics([same, later, reversal], ranked)
        self.assertEqual(result["partial_tp_then_stop"]["trades"], 2)
        self.assertEqual(result["partial_tp_then_stop"]["same_candle_stop"]["trades"], 1)
        self.assertEqual(result["partial_tp_then_stop"]["later_candle_stop"]["trades"], 1)
        self.assertEqual(result["reversal"]["trades"], 1)
        self.assertIn("abc_usdt", result["top_five_symbols_by_prior_base_case_expectancy"])


if __name__ == "__main__":
    unittest.main()
