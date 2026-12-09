import unittest

from strategy_experiments import adx, atr, pullback_entry, simulate_custom, replay_window


class StrategyExperimentTests(unittest.TestCase):
    def candles(self, closes):
        rows = []
        for i, close in enumerate(closes):
            rows.append({"time": i * 900000, "open": close - 0.5, "high": close + 1.0,
                         "low": close - 1.0, "close": close, "volume": 100.0})
        return rows

    def test_adx_requires_enough_closed_candles(self):
        self.assertIsNone(adx(self.candles(list(range(20)))))
        value = adx(self.candles([100 + i * 2 for i in range(80)]))
        self.assertIsNotNone(value)
        self.assertGreaterEqual(value, 0)
        self.assertLessEqual(value, 100)

    def test_atr_is_positive(self):
        value = atr(self.candles([100 + i for i in range(30)]))
        self.assertGreater(value, 0)

    def test_pullback_enters_after_reclaim_not_on_signal_candle(self):
        rows = [
            {"time": 0, "open": 100, "high": 102, "low": 99, "close": 101, "volume": 1},
            {"time": 900000, "open": 101, "high": 102, "low": 99, "close": 100.5, "volume": 1},
            {"time": 1800000, "open": 100.5, "high": 103, "low": 100, "close": 102, "volume": 1},
            {"time": 2700000, "open": 102.5, "high": 104, "low": 102, "close": 103, "volume": 1},
        ]
        candidate = {"symbol": "btc_usdt", "side": "LONG", "trigger_ms": 0,
                     "entry_ms": 900000, "entry": 101, "ema20_15m": 101,
                     "atr_15m": 1.0}
        result = pullback_entry(candidate, rows, max_wait=3)
        self.assertIsNotNone(result)
        self.assertEqual(result["entry_ms"], 2700000)
        self.assertEqual(result["entry"], 102.5)
        self.assertEqual(result["entry_type"], "EMA20_PULLBACK")

    def test_min_stop_filter_rejects_tight_stop_without_changing_stop(self):
        rows = [
            {"time": 900000, "open": 100, "high": 101, "low": 99.5, "close": 100.5, "volume": 1},
            {"time": 1800000, "open": 100.5, "high": 102, "low": 100, "close": 101.5, "volume": 1},
            {"time": 2700000, "open": 101.5, "high": 103, "low": 101, "close": 102.5, "volume": 1},
        ]
        candidate = {"symbol": "btc_usdt", "side": "LONG", "trigger_ms": 0,
                     "entry_ms": 900000, "entry": 100, "atr_15m": 0.5}
        self.assertIsNone(simulate_custom(candidate, rows, 0.0006,
                                          stop_atr_mult=1.0, min_stop_pct=0.008,
                                          max_hold_hours=0.5))
        accepted = simulate_custom(candidate, rows, 0.0006,
                                   stop_atr_mult=2.0, min_stop_pct=0.008,
                                   max_hold_hours=0.5)
        self.assertIsNotNone(accepted)
        self.assertAlmostEqual(accepted["stop_pct"], 0.01)

    def test_two_target_exit_splits_half_and_half(self):
        rows = [
            {"time": 900000, "open": 100, "high": 102, "low": 100.5, "close": 101.5, "volume": 1},
            {"time": 1800000, "open": 101.5, "high": 103.5, "low": 101.5, "close": 103, "volume": 1},
        ]
        candidate = {"symbol": "btc_usdt", "side": "LONG", "trigger_ms": 0,
                     "entry_ms": 900000, "entry": 100, "atr_15m": 1.0}
        result = simulate_custom(candidate, rows, 0.0006, stop_atr_mult=1.0,
                                 tp1_r=1.5, tp2_r=3.0, tp_count=2,
                                 tp1_fraction=0.5, max_hold_hours=0.5)
        self.assertIsNotNone(result)
        self.assertEqual(result["exit_reason"], "TP2")
        self.assertAlmostEqual(result["r_gross"], 2.25)
        self.assertEqual(result["tp_count"], 2)

    def test_custom_simulator_accounts_for_costs_and_atr_stop(self):
        rows = [
            {"time": 900000, "open": 100, "high": 101, "low": 99.5, "close": 100.5, "volume": 1},
            {"time": 1800000, "open": 100.5, "high": 102.5, "low": 100.2, "close": 102, "volume": 1},
            {"time": 2700000, "open": 102, "high": 104, "low": 101.5, "close": 103.5, "volume": 1},
            {"time": 3600000, "open": 103.5, "high": 103.8, "low": 101.5, "close": 102.0, "volume": 1},
        ]
        candidate = {"symbol": "btc_usdt", "side": "LONG", "trigger_ms": 0,
                     "entry_ms": 900000, "entry": 100, "atr_15m": 1.0}
        result = simulate_custom(candidate, rows, 0.0006, stop_atr_mult=1.5,
                                 tp1_r=1.0, tp2_r=2.0, tp3_r=3.0,
                                 max_hold_hours=1.0)
        self.assertIsNotNone(result)
        self.assertEqual(result["stop_atr_mult"], 1.5)
        self.assertGreater(result["fee_r"], 0)
        self.assertAlmostEqual(
            result["fee_r"],
            result["fee_cost_r"] + result["slippage_cost_r"] + result["funding_reserve_r"],
        )
        self.assertAlmostEqual(result["fee_cost_r"], 2 * 0.0006 * 100 / 1.5)
        self.assertAlmostEqual(result["slippage_cost_r"], 2 * 0.0005 * 100 / 1.5)
        self.assertAlmostEqual(result["funding_reserve_r"], 0.0005 * 100 / 1.5)
        self.assertEqual(result["cost_multiplier"], 1.0)
        stressed = simulate_custom(candidate, rows, 0.0006, stop_atr_mult=1.5,
                                    tp1_r=1.0, tp2_r=2.0, tp3_r=3.0,
                                    max_hold_hours=1.0, cost_multiplier=2.0)
        self.assertIsNotNone(stressed)
        self.assertEqual(stressed["cost_multiplier"], 2.0)
        self.assertAlmostEqual(stressed["fee_r"], 2.0 * result["fee_r"])
        self.assertLess(result["r_net"], result["r_gross"])
        with_funding = simulate_custom(
            candidate, rows, 0.0006, stop_atr_mult=1.5,
            tp1_r=1.0, tp2_r=2.0, tp3_r=3.0,
            max_hold_hours=1.0,
            funding_records=[{"time": 1800000, "funding_rate": 0.001}],
            funding_coverage_complete=True,
        )
        self.assertIsNotNone(with_funding)
        self.assertEqual(with_funding["funding_source"], "historical_xt")
        self.assertAlmostEqual(with_funding["funding_cost_r"], 0.001 * 100.5 / 1.5)
        self.assertEqual(with_funding["funding_reserve_r"], 0.0)

        # Stress execution costs, but keep observed XT historical funding unchanged.
        stressed_historical_funding = simulate_custom(
            candidate, rows, 0.0006, stop_atr_mult=1.5,
            tp1_r=1.0, tp2_r=2.0, tp3_r=3.0,
            max_hold_hours=1.0, cost_multiplier=2.0,
            funding_records=[{"time": 1800000, "funding_rate": 0.001}],
            funding_coverage_complete=True,
        )
        self.assertIsNotNone(stressed_historical_funding)
        self.assertEqual(stressed_historical_funding["funding_source"], "historical_xt")
        self.assertAlmostEqual(
            stressed_historical_funding["funding_cost_r"], with_funding["funding_cost_r"]
        )
        self.assertAlmostEqual(
            stressed_historical_funding["fee_cost_r"], 2.0 * with_funding["fee_cost_r"]
        )
        self.assertAlmostEqual(
            stressed_historical_funding["slippage_cost_r"],
            2.0 * with_funding["slippage_cost_r"],
        )


    def test_exit_policies_distinguish_be_after_tp1_and_no_be(self):
        rows = [
            {"time": 900000, "open": 100, "high": 101.2, "low": 100.5, "close": 101, "volume": 1},
            {"time": 1800000, "open": 101, "high": 101.5, "low": 98.8, "close": 99, "volume": 1},
            {"time": 2700000, "open": 99, "high": 99.5, "low": 98.8, "close": 99, "volume": 1},
        ]
        candidate = {"symbol": "btc_usdt", "side": "LONG", "trigger_ms": 0,
                     "entry_ms": 900000, "entry": 100, "atr_15m": 1.0}
        common = dict(stop_atr_mult=1.0, tp1_r=1.0, tp2_r=2.0, tp3_r=3.0,
                      tp_count=3, tp1_fraction=0.5, max_hold_hours=0.5)
        early = simulate_custom(candidate, rows, 0.0006, exit_policy="be_after_tp1", **common)
        late = simulate_custom(candidate, rows, 0.0006, exit_policy="be_after_tp2", **common)
        none = simulate_custom(candidate, rows, 0.0006, exit_policy="no_be", **common)
        self.assertEqual(early["exit_reason"], "BE_STOP")
        self.assertEqual(late["exit_reason"], "POST_TP1_FULL_SL")
        self.assertEqual(none["exit_reason"], "POST_TP1_FULL_SL")
        self.assertGreater(early["r_gross"], late["r_gross"])
        self.assertAlmostEqual(late["r_gross"], none["r_gross"])

    def test_be_after_tp2_moves_remaining_stop_to_tp1(self):
        rows = [
            {"time": 900000, "open": 100, "high": 101.2, "low": 100.5, "close": 101, "volume": 1},
            {"time": 1800000, "open": 101, "high": 102.2, "low": 101.5, "close": 102, "volume": 1},
            {"time": 2700000, "open": 102, "high": 102.5, "low": 100.8, "close": 101, "volume": 1},
        ]
        candidate = {"symbol": "btc_usdt", "side": "LONG", "trigger_ms": 0,
                     "entry_ms": 900000, "entry": 100, "atr_15m": 1.0}
        result = simulate_custom(candidate, rows, 0.0006, stop_atr_mult=1.0,
                                 tp1_r=1.0, tp2_r=2.0, tp3_r=3.0,
                                 tp_count=3, tp1_fraction=0.5,
                                 exit_policy="be_after_tp2", max_hold_hours=1.0)
        self.assertEqual(result["exit_reason"], "TP1_LOCK_STOP")
        self.assertAlmostEqual(result["r_gross"], 1.25)

    def test_be_after_tp2_rejects_two_target_ladder(self):
        candidate = {"symbol": "btc_usdt", "side": "LONG", "trigger_ms": 0,
                     "entry_ms": 900000, "entry": 100, "atr_15m": 1.0}
        rows = [{"time": 900000, "open": 100, "high": 101, "low": 99.5,
                 "close": 100.5, "volume": 1}]
        with self.assertRaises(ValueError):
            simulate_custom(candidate, rows, 0.0006, tp_count=2,
                            exit_policy="be_after_tp2", max_hold_hours=0.25)


    def test_replay_window_uses_inclusive_entry_and_exclusive_end(self):
        rows = self.candles([100, 101, 102, 103, 104])
        window = replay_window(rows, 900000, 3600000)
        self.assertEqual([row["time"] for row in window], [900000, 1800000, 2700000])

if __name__ == "__main__":
    unittest.main()
