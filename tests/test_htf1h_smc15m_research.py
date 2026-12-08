import unittest
from unittest.mock import patch

from htf1h_smc15m_research import resample_1h, make_entry_variant, overlap_diagnostics, confirmed_trendline, strategy_rows_for_backtest, candle_snapshot_enabled, resolve_end_ms, trendline_filter_enabled, resolve_stop_mode, structural_stop_for_mode
from strategy_experiments import simulate_custom
from candle_memory_snapshot import last_completed_hour_open_ms


class Htf1hSmcTests(unittest.TestCase):
    def test_confirmed_rising_support_trendline(self):
        rows = []
        lows = [10, 10, 8, 10, 10, 10, 10, 9, 10, 10, 10, 10]
        for i, low in enumerate(lows):
            rows.append({"time": i * 3600000, "open": 11.0, "high": 13.0,
                         "low": float(low), "close": 12.0, "volume": 1.0})
        line = confirmed_trendline(rows, len(rows) - 1, "LONG")
        self.assertIsNotNone(line)
        self.assertEqual(line["kind"], "rising_support")
        self.assertGreater(line["projected_price"], 9.0)

    def test_confirmed_falling_resistance_trendline(self):
        highs = [20, 20, 22, 20, 20, 20, 20, 21, 20, 20, 20, 20]
        rows = []
        for i, high in enumerate(highs):
            rows.append({"time": i * 3600000, "open": 15.0, "high": float(high),
                         "low": 12.0, "close": 14.0, "volume": 1.0})
        line = confirmed_trendline(rows, len(rows) - 1, "SHORT")
        self.assertIsNotNone(line)
        self.assertEqual(line["kind"], "falling_resistance")
        self.assertLess(line["projected_price"], 21.0)

    def test_fixed_backtest_end_timestamp_is_respected(self):
        with patch.dict("os.environ", {"BACKTEST_END_MS": "1796774400000"}):
            self.assertEqual(resolve_end_ms(), 1796774400000)

    def test_backtest_end_timestamp_defaults_to_exchange_clock(self):
        with patch.dict("os.environ", {}, clear=True), patch("htf1h_smc15m_research.fa.now_ms", return_value=123456):
            self.assertEqual(resolve_end_ms(), 123456)



    def test_snapshot_hour_cutoff_only_returns_closed_hours(self):
        hour = 3_600_000
        self.assertEqual(last_completed_hour_open_ms(14 * hour + 30 * 60_000), 13 * hour)
        self.assertEqual(last_completed_hour_open_ms(15 * hour), 14 * hour)

    def test_report_metadata_tracks_actual_history_window_and_ablation(self):
        from htf1h_smc15m_research import (
            universe_history_requirement, trendline_definition, selected_stop_definition,
        )
        self.assertIn("292 days", universe_history_requirement(292))
        self.assertNotIn("360-day", universe_history_requirement(292))
        self.assertIn("DISABLED", trendline_definition(False))
        self.assertIn("rising support", trendline_definition(True))
        self.assertIn("OB-only", selected_stop_definition("ob"))
        self.assertIn("confirmed 1H swing support", selected_stop_definition("sr"))
        with self.assertRaises(ValueError):
            selected_stop_definition("unknown")

    def test_ablation_defaults_preserve_frozen_baseline(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertTrue(trendline_filter_enabled())
            self.assertEqual(resolve_stop_mode(), "sr")

    def test_trendline_filter_can_be_disabled_for_isolated_ablation(self):
        with patch.dict("os.environ", {"TRENDLINE_FILTER_ENABLED": "false"}):
            self.assertFalse(trendline_filter_enabled())
        with patch.dict("os.environ", {"TRENDLINE_FILTER_ENABLED": "true"}):
            self.assertTrue(trendline_filter_enabled())

    def test_stop_mode_is_validated(self):
        with patch.dict("os.environ", {"STOP_MODE": "ob"}):
            self.assertEqual(resolve_stop_mode(), "ob")
        with patch.dict("os.environ", {"STOP_MODE": "invalid"}):
            with self.assertRaises(ValueError):
                resolve_stop_mode()

    def test_ob_only_stop_ignores_confirmed_sr(self):
        ob = {"low": 100.0, "high": 105.0}
        sr_stop, _ = structural_stop_for_mode(103.0, ob, "LONG", 4.0,
                                               support=98.0, mode="sr")
        ob_stop, _ = structural_stop_for_mode(103.0, ob, "LONG", 4.0,
                                               support=98.0, mode="ob")
        self.assertAlmostEqual(sr_stop, 97.0)
        self.assertAlmostEqual(ob_stop, 99.0)

    def test_candle_snapshot_is_disabled_by_default(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertFalse(candle_snapshot_enabled())

    def test_candle_snapshot_requires_explicit_opt_in(self):
        with patch.dict("os.environ", {"CANDLE_SNAPSHOT_ENABLED": "true"}):
            self.assertTrue(candle_snapshot_enabled())
        with patch.dict("os.environ", {"CANDLE_SNAPSHOT_ENABLED": "false"}):
            self.assertFalse(candle_snapshot_enabled())

    def test_snapshot_extra_preroll_is_not_fed_into_strategy_rows(self):
        start_ms = 1_800_000_000_000
        rows = [
            {"time": start_ms - 175 * 3_600_000 + i * 900_000,
             "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1}
            for i in range(175 * 4 + 1)
        ]
        selected = strategy_rows_for_backtest(rows, start_ms)
        self.assertEqual(selected[0]["time"], start_ms - 55 * 3_600_000)
        self.assertEqual(len(selected), 55 * 4 + 1)

    def test_resample_only_complete_four_15m_bars(self):
        rows = []
        for i in range(4):
            rows.append({
                "time": i * 900000, "open": 10 + i, "high": 12 + i,
                "low": 9 + i, "close": 11 + i, "volume": 2,
            })
        self.assertEqual(len(resample_1h(rows)), 1)
        self.assertEqual(resample_1h(rows)[0]["high"], 15)
        self.assertEqual(resample_1h(rows[:-1]), [])

    def test_resample_rejects_nonconsecutive_or_duplicate_bars(self):
        rows = [
            {"time": 0, "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1},
            {"time": 900000, "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1},
            {"time": 2700000, "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1},
            {"time": 2700000, "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1},
        ]
        self.assertEqual(resample_1h(rows), [])

    def test_one_bar_delay_uses_next_closed_bar_open(self):
        rows = [
            {"time": i * 900000, "open": 100.0 + i, "high": 102.0 + i,
             "low": 99.0 + i, "close": 101.0 + i, "volume": 1.0}
            for i in range(5)
        ]
        candidate = {"entry_ms": 0, "entry": 100.0, "side": "LONG", "atr_1h": 1.0, "ob": {"low": 95.0, "high": 98.0}}
        variant, status, waited = make_entry_variant(candidate, rows, "B_delay_1bar")
        self.assertEqual(status, "filled")
        self.assertEqual(waited, 1)
        self.assertEqual(variant["entry_ms"], 900000)
        self.assertEqual(variant["entry"], 101.0)

    def test_ob_limit_fill_and_unfilled_accounting(self):
        rows = [
            {"time": 0, "open": 102.0, "high": 103.0, "low": 101.0, "close": 102.0, "volume": 1.0},
            {"time": 900000, "open": 101.0, "high": 102.0, "low": 99.5, "close": 100.5, "volume": 1.0},
            {"time": 1800000, "open": 100.5, "high": 101.0, "low": 100.0, "close": 100.5, "volume": 1.0},
            {"time": 2700000, "open": 100.5, "high": 101.0, "low": 100.0, "close": 100.5, "volume": 1.0},
            {"time": 3600000, "open": 100.5, "high": 101.0, "low": 100.0, "close": 100.5, "volume": 1.0},
        ]
        candidate = {"entry_ms": 0, "entry": 102.0, "side": "LONG", "atr_1h": 1.0, "ob": {"low": 95.0, "high": 100.0}}
        variant, status, waited = make_entry_variant(candidate, rows, "C_OB_limit", wait_bars=4)
        self.assertEqual(status, "filled")
        self.assertEqual(waited, 1)
        self.assertEqual(variant["entry"], 100.0)
        for bar in rows:
            bar["low"] = max(bar["low"], 100.5)
        variant, status, waited = make_entry_variant(candidate, rows, "C_OB_limit", wait_bars=4)
        self.assertIsNone(variant)
        self.assertEqual(status, "unfilled_timeout")

    def test_ob_limit_cancelled_if_stop_touched_before_or_same_bar_fill(self):
        rows = [
            {"time": 0, "open": 102.0, "high": 103.0, "low": 94.0, "close": 99.0, "volume": 1.0},
            {"time": 900000, "open": 101.0, "high": 102.0, "low": 100.0, "close": 100.5, "volume": 1.0},
            {"time": 1800000, "open": 100.5, "high": 101.0, "low": 100.0, "close": 100.5, "volume": 1.0},
            {"time": 2700000, "open": 100.5, "high": 101.0, "low": 100.0, "close": 100.5, "volume": 1.0},
        ]
        candidate = {"entry_ms": 0, "entry": 102.0, "side": "LONG", "atr_1h": 1.0,
                     "ob": {"low": 95.0, "high": 100.0}}
        variant, status, waited = make_entry_variant(candidate, rows, "C_OB_limit", wait_bars=4)
        self.assertIsNone(variant)
        self.assertEqual(status, "cancelled_stop_touched")
        # Stop and limit are both touched in the first pending candle;
        # conservative same-bar handling cancels immediately (offset 0).
        self.assertEqual(waited, 0)

    def test_overlap_diagnostics_deduplicates_cost_rows_and_counts_pairs(self):
        trades = [
            {"setup_id": "xrp:1", "symbol": "xrp", "side": "LONG", "entry_ms": 0, "close_ms": 1800000},
            {"setup_id": "xrp:1", "symbol": "xrp", "side": "LONG", "entry_ms": 0, "close_ms": 1800000},
            {"setup_id": "link:2", "symbol": "link", "side": "LONG", "entry_ms": 900000, "close_ms": 2700000},
        ]
        result = overlap_diagnostics(trades)
        self.assertEqual(result["unique_trades"], 2)
        self.assertEqual(result["max_concurrent_positions"], 2)
        self.assertEqual(result["overlap_pair_count"], 1)
        self.assertEqual(result["overlap_pairs"][0]["overlap_minutes"], 15.0)
        self.assertTrue(result["overlap_pairs"][0]["same_direction"])

    def test_delayed_entry_cancelled_when_stop_touched(self):
        rows = [
            # The first bar is the actual one-bar waiting period; its low
            # touches the structural stop, so the delayed order must cancel.
            {"time": 0, "open": 102.0, "high": 103.0, "low": 94.0, "close": 99.0, "volume": 1.0},
            {"time": 900000, "open": 101.0, "high": 102.0, "low": 100.0, "close": 100.5, "volume": 1.0},
            {"time": 1800000, "open": 100.5, "high": 101.0, "low": 100.0, "close": 100.5, "volume": 1.0},
        ]
        candidate = {"entry_ms": 0, "entry": 102.0, "side": "LONG", "atr_1h": 1.0,
                     "ob": {"low": 95.0, "high": 100.0}}
        variant, status, waited = make_entry_variant(candidate, rows, "B_delay_1bar")
        self.assertIsNone(variant)
        self.assertEqual(status, "cancelled_stop_touched")
        self.assertEqual(waited, 1)

    def test_custom_backtest_honors_structural_stop_and_fib_prices(self):
        rows = [
            {"time": i * 900000, "open": 100.0, "high": 101.0,
             "low": 99.0, "close": 100.0, "volume": 1.0}
            for i in range(193)
        ]
        candidate = {
            "symbol": "btc_usdt", "side": "LONG", "entry": 100.0,
            "entry_ms": 0, "trigger_ms": 0, "atr_15m": 1.0,
        }
        trade = simulate_custom(
            candidate, rows, 0.0004, stop_atr_mult=1.5,
            tp1_r=1, tp2_r=2, tp3_r=3, tp_count=3,
            exit_policy="be_after_tp1", max_hold_hours=48,
            funding_records=[], funding_coverage_complete=False,
            structural_stop_price=98.0, target_prices=[103.0, 105.0, 108.0],
        )
        self.assertIsNotNone(trade)
        self.assertAlmostEqual(trade["stop_pct"], 0.02, places=6)
        self.assertAlmostEqual(trade["tp1_r"], 1.5, places=6)
        self.assertAlmostEqual(trade["tp2_r"], 2.5, places=6)
        self.assertAlmostEqual(trade["tp3_r"], 4.0, places=6)


if __name__ == "__main__":
    unittest.main()
