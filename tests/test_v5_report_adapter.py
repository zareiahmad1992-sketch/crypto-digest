import unittest

from v5_report_adapter import adapt_v4_report
from htf1h_ob_ichimoku_fib import COHORT_15


class V5ReportAdapterTests(unittest.TestCase):
    def report(self, *, n=30, expectancy=0.01, pf=1.2, holdout=False, complete_funding=False):
        funding = {symbol: {"coverage_complete": complete_funding} for symbol in COHORT_15}
        funding["btc_usdt"]["coverage_complete"] = True
        return {
            "frozen_cohort": list(COHORT_15),
            "split": {"split_timestamp_ms": 60, "holdout_accessed": holdout},
            "portfolio_summary": {
                "1.0x": {"oos_corr_capped": {
                    "n": n, "expectancy_r": expectancy, "profit_factor": pf}},
                "1.5x": {"oos_corr_capped": {
                    "n": n, "expectancy_r": expectancy, "profit_factor": pf}},
            },
            "funding_coverage_summary": {"per_symbol": funding},
            "experiment_configuration": {"trendline_filter_enabled": True, "stop_mode": "sr"},
        }

    def trade(self, **overrides):
        row = {
            "symbol": "btc_usdt", "side": "LONG", "ob_available_ms": 100,
            "trigger_ms": 200, "entry_ms": 300, "entry_model": "A_next_open",
            "cost_scenario": "1.0x", "r_net": 0.2,
        }
        row.update(overrides)
        return row

    def adapt(self, report=None, trades=None):
        return adapt_v4_report(
            report or self.report(), trades if trades is not None else [self.trade()],
            experiment_id="v5_adapter_test", experiment_type="integration",
            variant="baseline", commit_sha="abc123", start_ms=1, end_ms=100,
        )

    def test_maps_closed_h1_bos_and_entry_times_to_stable_setup_id(self):
        result = self.adapt()
        row = result["trades"][0]
        self.assertEqual(len(row["v5_setup_id"]), 64)
        self.assertEqual(result["trade_count"], 1)
        self.assertTrue(result["acceptance_gate"]["passed"])

    def test_passing_gate_does_not_approve_or_enable_execution(self):
        result = self.adapt()
        status = result["run_metadata"]["status"]
        self.assertFalse(status["selection_eligible"])
        self.assertIn("historical_funding_coverage_incomplete", result["selection_blockers"])
        self.assertFalse(status["strategy_approved"])
        self.assertFalse(status["live_trading_enabled"])
        self.assertFalse(status["automation_enabled"])

    def test_complete_funding_and_passing_gate_allow_selection_eligibility_only(self):
        result = self.adapt(self.report(complete_funding=True))
        status = result["run_metadata"]["status"]
        self.assertTrue(status["selection_eligible"])
        self.assertFalse(status["strategy_approved"])
        self.assertFalse(status["live_trading_enabled"])

    def test_weak_cost_scenario_fails_closed(self):
        result = self.adapt(self.report(n=29, complete_funding=True))
        self.assertFalse(result["acceptance_gate"]["passed"])
        self.assertFalse(result["run_metadata"]["status"]["selection_eligible"])

    def test_incomplete_funding_is_not_promoted_to_complete(self):
        funding = self.adapt()["run_metadata"]["funding"]
        self.assertTrue(funding["coverage_by_symbol"]["btc_usdt"])
        self.assertFalse(funding["coverage_by_symbol"]["eth_usdt"])

    def test_rejects_holdout_access(self):
        with self.assertRaises(ValueError):
            self.adapt(self.report(holdout=True))

    def test_rejects_wrong_cohort(self):
        report = self.report()
        report["frozen_cohort"] = ["btc_usdt"]
        with self.assertRaises(ValueError):
            self.adapt(report)

    def test_rejects_missing_identity_fields(self):
        with self.assertRaises(ValueError):
            self.adapt(trades=[{"symbol": "btc_usdt"}])

    def test_rejects_duplicate_identity_in_same_model_and_cost(self):
        with self.assertRaises(ValueError):
            self.adapt(trades=[self.trade(), self.trade()])


if __name__ == "__main__":
    unittest.main()
