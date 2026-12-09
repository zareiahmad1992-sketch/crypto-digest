import unittest
from unittest.mock import patch

import backtest_xt as bt
import futures_alerts as fa


class XtBacktestTests(unittest.TestCase):
    def test_resample_requires_four_complete_quarter_hour_bars(self):
        rows = [
            {"time": i * 900_000, "open": 100 + i, "high": 102 + i,
             "low": 99 + i, "close": 101 + i, "volume": 10}
            for i in range(4)
        ]
        hourly = bt.resample_1h(rows)
        self.assertEqual(len(hourly), 1)
        self.assertEqual(hourly[0]["open"], 100)
        self.assertEqual(hourly[0]["close"], 104)
        self.assertEqual(hourly[0]["volume"], 40)

    def test_close_costs_include_two_sided_slippage_and_component_breakdown(self):
        old = (fa.ROUNDTRIP_FEE, fa.SLIPPAGE_RESERVE, fa.FUNDING_RESERVE)
        try:
            fa.ROUNDTRIP_FEE = 0.0012
            fa.SLIPPAGE_RESERVE = 0.0005
            fa.FUNDING_RESERVE = 0.0005
            pos = {
                "side": "LONG", "entry": 100.0, "initial_sl": 99.0,
                "remaining": 1.0, "realized_r": 0.0, "risk_usd": 1.0,
                "legs": [],
            }
            fa._close_remaining(pos, 101.0, "TEST_EXIT", 123)
            self.assertAlmostEqual(pos["fee_cost_r"], 0.12)
            self.assertAlmostEqual(pos["slippage_cost_r"], 0.10)
            self.assertAlmostEqual(pos["funding_reserve_r"], 0.05)
            self.assertAlmostEqual(pos["fee_r"], 0.27)
            self.assertAlmostEqual(pos["r_net"], 0.73)
        finally:
            fa.ROUNDTRIP_FEE, fa.SLIPPAGE_RESERVE, fa.FUNDING_RESERVE = old

    def test_walk_forward_position_uses_historical_funding_when_coverage_is_complete(self):
        old = (fa.ROUNDTRIP_FEE, fa.SLIPPAGE_RESERVE, fa.FUNDING_RESERVE)
        try:
            fa.ROUNDTRIP_FEE = 0.0012
            fa.SLIPPAGE_RESERVE = 0.0005
            fa.FUNDING_RESERVE = 0.0005
            pos = fa.normalize_position("btc_usdt", {
                "id": "funding-test", "side": "LONG", "entry": 100.0,
                "sl": 98.0, "initial_sl": 98.0, "tp1": 110.0,
                "tp2": 120.0, "tp3": 130.0, "risk_usd": 1.0,
                "open_ms": 0, "last_check_ms": 0, "last_price": 100.0,
            })
            pos.update({
                "funding_history_complete": True,
                "funding_records": [{"time": 900000, "funding_rate": 0.001}],
                "funding_index": 0,
                "funding_cost_r": 0.0,
            })
            fa.advance_position(pos, [{
                "time": 900000, "open": 100.5, "high": 101.0,
                "low": 100.0, "close": 100.5,
            }])
            self.assertAlmostEqual(pos["funding_cost_r"], 0.001 * 100.5 / 2.0)
            fa.force_close(pos, 100.5, "TEST_EXIT", 1800000)
            self.assertEqual(pos["funding_source"], "historical_xt")
            self.assertEqual(pos["funding_reserve_r"], 0.0)
            self.assertAlmostEqual(pos["fee_r"], pos["fee_cost_r"] + pos["slippage_cost_r"] + pos["funding_cost_r"])
        finally:
            fa.ROUNDTRIP_FEE, fa.SLIPPAGE_RESERVE, fa.FUNDING_RESERVE = old

    def test_metrics_are_net_r_and_drawdown_chronological(self):
        result = bt.metrics([
            {"r_net": 1.0}, {"r_net": -0.5}, {"r_net": 0.5}
        ])
        self.assertEqual(result["n"], 3)
        self.assertAlmostEqual(result["total_r"], 1.0)
        self.assertAlmostEqual(result["expectancy_r"], 1.0 / 3.0, places=4)
        self.assertAlmostEqual(result["gross_expectancy_r"], 1.0 / 3.0, places=4)
        self.assertAlmostEqual(result["average_cost_r"], 0.0, places=4)
        self.assertAlmostEqual(result["max_drawdown_r"], 0.5)

    def test_feature_sweeps_report_train_and_oos_separately(self):
        trades = []
        for i in range(40):
            trades.append({
                "symbol": "btc_usdt", "side": "SHORT",
                "entry_ms": 1_700_000_000_000 + i * 86_400_000,
                "close_ms": 1_700_000_000_000 + (i + 1) * 86_400_000,
                "r_net": 0.2, "score": 80, "ratio": 0.8,
                "confirmations": 4, "available": 5,
                "vol_ratio": 1.8, "close_loc": 0.8,
                "ext_atr": 0.8, "stop_pct": 1.0,
                "soft_rejects": [],
            })
        start = 1_700_006_400_000
        sweeps = bt.filter_sweeps(trades, start, start + 40 * 86_400_000, {})
        self.assertIn("short_volume15_close75_stop08", sweeps)
        self.assertGreater(sweeps["A_current"]["out_of_sample"]["n"], 0)

    def test_symbol_stability_requires_30_positive_oos_trades_and_pf(self):
        trades = []
        start = 1_700_000_000_000
        for i in range(100):
            trades.append({
                "symbol": "btc_usdt", "side": "SHORT",
                "entry_ms": start + i * 86_400_000,
                "close_ms": start + (i + 1) * 86_400_000,
                "r_net": 0.3, "score": 80, "ratio": 0.8,
                "soft_rejects": [],
            })
        stable = bt.symbol_stability(trades, start, start + 100 * 86_400_000)
        self.assertTrue(stable["A"]["btc_usdt"]["oos_qualified"])

    def test_cost_sensitivity_scales_execution_costs_but_not_historical_funding(self):
        trade = {
            "r_net": 0.75, "r_gross": 1.0, "fee_cost_r": 0.1,
            "slippage_cost_r": 0.1, "funding_cost_r": 0.05,
            "funding_reserve_r": 0.0, "funding_source": "historical_xt",
        }
        result = bt.cost_sensitivity([trade])
        self.assertAlmostEqual(result["1.0x"]["expectancy_r"], 0.75)
        self.assertAlmostEqual(result["1.5x"]["expectancy_r"], 0.65)
        self.assertAlmostEqual(result["2.0x"]["expectancy_r"], 0.55)

    def test_loss_attribution_splits_side_regime_and_hour(self):
        start = 1_700_006_400_000
        trades = [
            {"symbol": "btc_usdt", "side": "LONG", "entry_ms": start,
             "r_net": -0.2, "r_gross": 0.1, "fee_cost_r": 0.1,
             "slippage_cost_r": 0.1, "funding_cost_r": 0.0,
             "sym_trend": "BULLISH", "btc_trend": "BULLISH", "exit_reason": "SL"},
            {"symbol": "eth_usdt", "side": "SHORT", "entry_ms": start + 3_600_000,
             "r_net": 0.3, "r_gross": 0.5, "fee_cost_r": 0.1,
             "slippage_cost_r": 0.1, "funding_cost_r": 0.0,
             "sym_trend": "BEARISH", "btc_trend": "BEARISH", "exit_reason": "TP3"},
        ]
        result = bt.loss_attribution(trades)
        self.assertEqual(result["side"]["LONG"]["n"], 1)
        self.assertEqual(result["market_regime"]["BEARISH"]["n"], 1)
        self.assertIn("00", result["hour_utc"])
        self.assertEqual(result["symbol"]["btc_usdt"]["gross_expectancy_r"], 0.1)

    def test_b_watch_profile_is_not_a_live_walk_forward_choice(self):
        trades = []
        start = 1_700_000_000_000
        for i in range(100):
            trades.append({
                "entry_ms": start + i * 86_400_000,
                "close_ms": start + (i + 1) * 86_400_000,
                "score": 70, "ratio": 0.8, "soft_rejects": [],
                "r_net": 0.5, "symbol": "btc_usdt", "side": "LONG",
            })
        windows = bt.walk_forward(trades, start, start + 100 * 86_400_000, 45, 15, 2)
        self.assertTrue(windows)
        self.assertTrue(all(x["selected_profile"] in {"A", "A_plus"} for x in windows))


class CandidateGenerationDiagnosticsTests(unittest.TestCase):
    @staticmethod
    def rows(count=61):
        return [
            {"time": i * bt.IV, "open": 100.0, "high": 101.0,
             "low": 99.0, "close": 100.5, "volume": 10.0}
            for i in range(count)
        ]

    def test_non_directional_btc_regime_is_counted_as_early_funnel_rejection(self):
        rows = self.rows()
        diagnostics = {}
        with patch.object(bt, "trend_at", return_value="NEUTRAL"):
            candidates = bt.candidate_signals("eth_usdt", rows, rows, diagnostics=diagnostics)
        self.assertEqual(candidates, [])
        self.assertEqual(diagnostics["bars_evaluated"], 1)
        self.assertEqual(diagnostics["btc_non_directional_bars"], 1)
        self.assertEqual(diagnostics["btc_trend_counts"]["NEUTRAL"], 1)
        self.assertEqual(diagnostics["matching_1h_regime_bars"], 0)

    def test_asset_btc_regime_mismatch_is_counted_without_evaluating_setup(self):
        rows = self.rows()
        diagnostics = {}
        with patch.object(bt, "trend_at", side_effect=["BULLISH", "BEARISH"]), \
             patch.object(bt.fa, "evaluate_setup") as evaluate:
            candidates = bt.candidate_signals("eth_usdt", rows, rows, diagnostics=diagnostics)
        self.assertEqual(candidates, [])
        self.assertEqual(diagnostics["btc_directional_bars"], 1)
        self.assertEqual(diagnostics["regime_mismatch_bars"], 1)
        evaluate.assert_not_called()

    def test_setup_rejection_reason_is_counted(self):
        rows = self.rows()
        diagnostics = {}
        with patch.object(bt, "trend_at", return_value="BULLISH"), \
             patch.object(bt.fa, "evaluate_setup", return_value=(None, "chase")):
            candidates = bt.candidate_signals("eth_usdt", rows, rows, diagnostics=diagnostics)
        self.assertEqual(candidates, [])
        self.assertEqual(diagnostics["matching_1h_regime_bars"], 1)
        self.assertEqual(diagnostics["setup_rejected"], 1)
        self.assertEqual(diagnostics["evaluate_setup_reason_counts"]["chase"], 1)

    def test_returned_setup_preserves_soft_gate_and_is_counted(self):
        rows = self.rows()
        diagnostics = {}
        setup = {
            "side": "LONG", "trigger_time": rows[59]["time"],
            "entry": 100.5, "sl": 99.0, "tp1": 102.0,
            "tp2": 103.0, "tp3": 104.0,
            "features": {"gate_reasons": ["volume"]},
        }
        with patch.object(bt, "trend_at", return_value="BULLISH"), \
             patch.object(bt.fa, "evaluate_setup", return_value=(setup, "volume")):
            candidates = bt.candidate_signals("eth_usdt", rows, rows, diagnostics=diagnostics)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["soft_rejects"], ["volume"])
        self.assertEqual(diagnostics["setups_returned"], 1)
        self.assertEqual(diagnostics["returned_with_soft_gates"], 1)
        self.assertEqual(diagnostics["returned_base_gate"], 0)

    def test_diagnostic_merge_adds_nested_buckets_and_integer_counters(self):
        total = {"bars_evaluated": 5, "btc_trend_counts": {"BULLISH": 3}}
        merged = bt.merge_candidate_diagnostics(total, {
            "bars_evaluated": 7,
            "btc_trend_counts": {"BULLISH": 2, "NEUTRAL": 5},
            "setup_rejected": 4,
        })
        self.assertEqual(merged["bars_evaluated"], 12)
        self.assertEqual(merged["btc_trend_counts"], {"BULLISH": 5, "NEUTRAL": 5})
        self.assertEqual(merged["setup_rejected"], 4)




if __name__ == "__main__":
    unittest.main()
