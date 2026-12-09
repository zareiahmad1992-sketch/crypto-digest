import unittest
from v5_audit import add_equity_drawdown, build_run_metadata, compare_stop_acceptance, config_hash, make_setup_id, portfolio_snapshot

class V5AuditTests(unittest.TestCase):
    def setup_row(self):
        return {"symbol":"BTC_USDT","side":"long","h1_ob_confirmation_time":1000,
                "m15_bos_confirmation_time":2000,"entry_time":3000,"stop_price":95.0,"rr":1.4}
    def test_config_hash_is_order_independent_and_sensitive(self):
        self.assertEqual(config_hash({"a":1,"b":2}), config_hash({"b":2,"a":1}))
        self.assertNotEqual(config_hash({"a":1}), config_hash({"a":2}))
    def test_setup_id_ignores_stop_rr_and_outcome(self):
        a=self.setup_row(); b={**a,"stop_price":90.0,"rr":2.0,"outcome":"SL"}
        self.assertEqual(make_setup_id(a),make_setup_id(b))
    def test_setup_id_changes_with_identity(self):
        self.assertNotEqual(make_setup_id(self.setup_row()),make_setup_id({**self.setup_row(),"entry_time":3001}))
    def test_common_set_is_intersection_of_accepted_setups(self):
        sr=[{"setup_id":"a","accepted":True},{"setup_id":"b","accepted":True},{"setup_id":"c","accepted":False}]
        ob=[{"setup_id":"a","accepted":True},{"setup_id":"b","accepted":False},{"setup_id":"d","accepted":True}]
        result=compare_stop_acceptance(sr,ob)
        self.assertEqual(result["common_setup_ids"],["a"])
        self.assertEqual(result["sr_only_setup_ids"],["b"])
        self.assertEqual(result["ob_only_setup_ids"],["d"])
    def test_common_set_rejects_duplicate_ids(self):
        with self.assertRaises(ValueError):
            compare_stop_acceptance([{"setup_id":"x","accepted":True},{"setup_id":"x","accepted":True}],[])
    def test_common_set_rejects_non_boolean_acceptance(self):
        with self.assertRaises(ValueError):
            compare_stop_acceptance([{"setup_id":"x","accepted":"false"}],[])
    def test_linear_portfolio_risk_and_equity(self):
        row=portfolio_snapshot(1000,[{"symbol":"BTC_USDT","side":"LONG","entry":100,"mark_price":105,
            "stop_price":95,"quantity":2,"estimated_exit_cost":1}],realized_pnl=10,fees_paid=2,
            funding_net_cost=1,initial_capital=1000)
        self.assertAlmostEqual(row["unrealized_pnl"],10)
        self.assertAlmostEqual(row["risk_to_stop"],11)
        self.assertAlmostEqual(row["equity"],1017)
        self.assertAlmostEqual(row["risk_to_stop_pct_equity"],100*11/1017)
    def test_inverse_contract_mark_to_market(self):
        row=portfolio_snapshot(1000,[{"symbol":"BTCUSD","side":"SHORT","entry":100,"mark_price":80,
            "stop_price":120,"quantity":2,"contract_multiplier":10,"contract_type":"inverse"}])
        self.assertAlmostEqual(row["unrealized_pnl"],2*10*(1/100-1/80)*-1)
        # Inverse contract exposure is face value, not mark-price times contracts.
        self.assertAlmostEqual(row["gross_exposure"],20)
    def test_drawdown_uses_chronological_peaks(self):
        rows=add_equity_drawdown([{"timestamp_ms":3,"equity":90},{"timestamp_ms":1,"equity":100},{"timestamp_ms":2,"equity":110}])
        self.assertEqual([r["timestamp_ms"] for r in rows],[1,2,3])
        self.assertEqual(rows[-1]["peak_equity"],110)
        self.assertAlmostEqual(rows[-1]["drawdown_pct"],100*20/110)
    def test_metadata_rejects_invalid_period(self):
        with self.assertRaises(ValueError):
            build_run_metadata(experiment_id="x",experiment_type="y",variant="z",commit_sha="abc",
                effective_config={},symbols=["btc_usdt"],start_ms=10,end_ms=5,split_ms=7)
    def test_metadata_hash_and_funding_coverage(self):
        meta=build_run_metadata(experiment_id="v5_exp1_no_trendline",experiment_type="trendline_ablation",
            variant="no_trendline",commit_sha="abc",effective_config={"trendline_enabled":False},
            symbols=["btc_usdt","eth_usdt"],start_ms=1,end_ms=100,split_ms=60,
            funding_by_symbol={"btc_usdt":{"coverage_complete":True},"eth_usdt":{"coverage_complete":False}})
        self.assertEqual(meta["source"]["config_hash"],config_hash({"trendline_enabled":False}))
        self.assertEqual(meta["funding"]["complete_symbol_count"],1)
        self.assertFalse(meta["status"]["live_trading_enabled"])
        self.assertFalse(meta["period"]["holdout_accessed"])


    def test_acceptance_gate_requires_both_cost_scenarios(self):
        from v5_audit import evaluate_acceptance_gate
        good = {"n": 30, "expectancy_r": 0.01, "profit_factor": 1.2}
        result = evaluate_acceptance_gate({"1.0x": good, "1.5x": good})
        self.assertTrue(result["passed"])
        self.assertEqual(result["required_cost_scenarios"], ["1.0x", "1.5x"])

    def test_acceptance_gate_fails_closed_on_missing_or_weak_scenario(self):
        from v5_audit import evaluate_acceptance_gate
        good = {"n": 30, "expectancy_r": 0.1, "profit_factor": 1.3}
        weak = {"n": 29, "expectancy_r": 0.1, "profit_factor": 1.3}
        result = evaluate_acceptance_gate({"1.0x": good, "1.5x": weak})
        self.assertFalse(result["passed"])
        self.assertIn("insufficient_oos_trades", result["by_cost"]["1.5x"]["reasons"])
        missing = evaluate_acceptance_gate({"1.0x": good})
        self.assertFalse(missing["passed"])
        self.assertIn("missing_cost_scenario", missing["by_cost"]["1.5x"]["reasons"])

    def test_acceptance_gate_rejects_zero_expectancy_and_low_profit_factor(self):
        from v5_audit import evaluate_acceptance_gate
        weak = {"n": 30, "expectancy_r": 0.0, "profit_factor": 1.19}
        result = evaluate_acceptance_gate({"1.0x": weak, "1.5x": weak})
        self.assertFalse(result["passed"])
        self.assertIn("non_positive_or_below_threshold_expectancy", result["by_cost"]["1.0x"]["reasons"])
        self.assertIn("profit_factor_below_threshold", result["by_cost"]["1.0x"]["reasons"])

    def test_acceptance_gate_rejects_invalid_numeric_values(self):
        from v5_audit import evaluate_acceptance_gate
        bad = {"n": 30, "expectancy_r": float("nan"), "profit_factor": "unknown"}
        result = evaluate_acceptance_gate({"1.0x": bad, "1.5x": bad})
        self.assertFalse(result["passed"])
        self.assertIn("invalid_profit_factor", result["by_cost"]["1.0x"]["reasons"])

    def test_metadata_never_preapproves_strategy_or_live_execution(self):
        meta = build_run_metadata(experiment_id="x", experiment_type="y", variant="z",
            commit_sha="abc", effective_config={}, symbols=["btc_usdt"],
            start_ms=1, end_ms=100, split_ms=60)
        self.assertFalse(meta["status"]["strategy_approved"])
        self.assertFalse(meta["status"]["selection_eligible"])
        self.assertFalse(meta["status"]["live_trading_enabled"])

if __name__ == "__main__": unittest.main()
