import unittest
from staged_signal_research import (ema_series, adx_di, ichimoku, supertrend, entry_votes,
                                    closed_hour_index, agreed_side, ema_regime, evaluate_staged_acceptance_gate, resolve_universe, COHORT_15, in_study_window, staged_csv_fieldnames)


def candles(n=180):
    out=[]
    for i in range(n):
        c=100+i*0.25
        out.append({"time":i*900000,"open":c-0.1,"high":c+0.5,"low":c-0.5,
                    "close":c,"volume":100+i})
    return out


class StagedResearchTests(unittest.TestCase):
    def test_ema_has_warmup_and_trend(self):
        rows=candles(80)
        values=ema_series([x["close"] for x in rows],20)
        self.assertIsNone(values[18])
        self.assertGreater(values[-1],values[-2])

    def test_ema_regime_waits_until_both_averages_are_ready(self):
        self.assertEqual(ema_regime(123.0, None), "NEUTRAL")
        self.assertEqual(ema_regime(None, 120.0), "NEUTRAL")
        self.assertEqual(ema_regime(123.0, 120.0), "BULL")
        self.assertEqual(ema_regime(117.0, 120.0), "BEAR")
        self.assertEqual(ema_regime(120.0, 120.0), "NEUTRAL")

    def test_adx_di_are_bounded_and_directional(self):
        a,p,m=adx_di(candles(120))
        self.assertIsNotNone(a[-1])
        self.assertGreaterEqual(a[-1],0)
        self.assertLessEqual(a[-1],100)
        self.assertGreater(p[-1],m[-1])

    def test_ichimoku_waits_for_displaced_cloud(self):
        out=ichimoku(candles(100))
        self.assertIsNone(out[76])
        self.assertTrue(out[77]["bull"])

    def test_supertrend_returns_direction(self):
        out=supertrend(candles(100))
        self.assertEqual(out[-1],1)

    def test_entry_votes_use_previous_20_bars_for_breakout(self):
        rows=candles(100)
        rows[80]["close"]=rows[80]["high"]+2
        rows[80]["high"]=rows[80]["close"]+0.1
        votes=entry_votes(rows)
        self.assertIn("BREAKOUT_LONG",votes[80])
        self.assertTrue(votes[80]["BREAKOUT_LONG"])

    def test_hourly_lookup_uses_only_fully_closed_candles(self):
        ends=[100,200,300]
        self.assertEqual(closed_hour_index(ends,99),-1)
        self.assertEqual(closed_hour_index(ends,199),0)
        self.assertEqual(closed_hour_index(ends,200),1)

    def test_coin_direction_is_not_forced_to_copy_btc(self):
        self.assertEqual(agreed_side("BULL","BULL","BEAR","BEAR"),"LONG")
        self.assertEqual(agreed_side("BEAR","BEAR","BULL","BULL"),"SHORT")
        self.assertIsNone(agreed_side("BULL","BEAR","BEAR","BEAR"))

    def test_ichimoku_uses_displaced_cloud_and_no_future_bars(self):
        rows=candles(140)
        out=ichimoku(rows)
        self.assertIsNone(out[76])
        self.assertIsNotNone(out[77])
        baseline=out[90]
        changed=[dict(x) for x in rows]
        for row in changed[91:]:
            row["high"]+=1000
            row["low"]+=1000
            row["close"]+=1000
        self.assertEqual(ichimoku(changed)[90],baseline)


    def test_staged_gate_requires_both_1_5x_and_2x_scenarios(self):
        passing = {
            "1.5x": {"oos_corr_capped": {"n": 30, "expectancy_r": 0.01, "profit_factor": 1.2}},
            "2.0x": {"oos_corr_capped": {"n": 30, "expectancy_r": 0.02, "profit_factor": 1.25}},
        }
        self.assertTrue(evaluate_staged_acceptance_gate(passing,funding_complete=True)["passed"])
        failing = {
            "1.5x": {"oos_corr_capped": {"n": 30, "expectancy_r": 0.01, "profit_factor": 1.2}},
            "2.0x": {"oos_corr_capped": {"n": 30, "expectancy_r": -0.01, "profit_factor": 1.25}},
        }
        result = evaluate_staged_acceptance_gate(failing,funding_complete=True)
        self.assertFalse(result["passed"])
        self.assertIn("non_positive_expectancy", result["by_cost"]["2.0x"]["reasons"])

    def test_staged_gate_fails_closed_for_missing_or_invalid_scenario(self):
        self.assertFalse(evaluate_staged_acceptance_gate({})["passed"])
        invalid = {
            "1.5x": {"oos_corr_capped": {"n": 30, "expectancy_r": float("nan"), "profit_factor": 1.5}},
            "2.0x": {"oos_corr_capped": {"n": 29, "expectancy_r": 0.1, "profit_factor": 1.5}},
        }
        result = evaluate_staged_acceptance_gate(invalid)
        self.assertFalse(result["passed"])
        self.assertIn("invalid_expectancy", result["by_cost"]["1.5x"]["reasons"])
        self.assertIn("insufficient_oos_trades", result["by_cost"]["2.0x"]["reasons"])


    def test_staged_gate_rejects_incomplete_funding_even_when_cost_metrics_pass(self):
        passing = {
            "1.5x": {"oos_corr_capped": {"n": 30, "expectancy_r": 0.01, "profit_factor": 1.3}},
            "2.0x": {"oos_corr_capped": {"n": 30, "expectancy_r": 0.01, "profit_factor": 1.3}},
        }
        result = evaluate_staged_acceptance_gate(passing,funding_complete=False)
        self.assertFalse(result["passed"])
        self.assertIn("historical_funding_coverage_incomplete", result["by_cost"]["1.5x"]["reasons"])

    def test_fixed_universe_is_exact_frozen_15_symbol_cohort(self):
        self.assertEqual(resolve_universe(50,fixed_cohort=True),list(COHORT_15))
        self.assertEqual(len(resolve_universe(50,fixed_cohort=True)),15)


    def test_study_window_includes_start_and_excludes_end(self):
        self.assertFalse(in_study_window(99,100,200))
        self.assertTrue(in_study_window(100,100,200))
        self.assertTrue(in_study_window(199,100,200))
        self.assertFalse(in_study_window(200,100,200))

    def test_staged_csv_fieldnames_has_one_variant_column(self):
        fields = staged_csv_fieldnames([
            {"variant": "A", "symbol": "btc_usdt"},
            {"variant": "B", "side": "LONG"},
        ])
        self.assertEqual(fields.count("variant"),1)
        self.assertEqual(fields[0],"variant")


if __name__=="__main__":
    unittest.main()
