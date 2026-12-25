import unittest
import htma_loss_attribution as attribution


class LossAttributionTests(unittest.TestCase):
    def test_summary_separates_cost_from_gross_performance(self):
        rows = [
            {"gross_r": 1.0, "cost_r": 0.1, "net_r": 0.9, "mfe_r": 1.2,
             "mae_r": 0.2, "bars_held": 4, "exit_stage": "TP1_then_breakeven"},
            {"gross_r": -1.0, "cost_r": 0.1, "net_r": -1.1, "mfe_r": 0.3,
             "mae_r": 1.1, "bars_held": 2, "exit_stage": "stopped_before_TP1"},
        ]
        result = attribution.summarize(rows)
        self.assertEqual(result["trades"], 2)
        self.assertAlmostEqual(result["gross_expectancy_r"], 0.0)
        self.assertAlmostEqual(result["average_cost_r"], 0.1)
        self.assertAlmostEqual(result["net_expectancy_r"], -0.1)
        self.assertEqual(result["exit_stage_counts"]["stopped_before_TP1"], 1)

    def test_empty_summary(self):
        self.assertEqual(attribution.summarize([]), {"trades": 0})

    def test_grouping_keeps_long_short_and_timeframes_separate(self):
        rows = [
            {"timeframe": "15m", "direction": "LONG", "period": "oos",
             "gross_r": 1, "cost_r": .1, "net_r": .9, "mfe_r": 1, "mae_r": .1,
             "bars_held": 1, "exit_stage": "all_targets_hit"},
            {"timeframe": "1h", "direction": "SHORT", "period": "oos",
             "gross_r": -1, "cost_r": .1, "net_r": -1.1, "mfe_r": .1, "mae_r": 1,
             "bars_held": 1, "exit_stage": "stopped_before_TP1"},
        ]
        groups = attribution.group_summaries(rows, ["timeframe", "period", "direction"])
        self.assertEqual(len(groups), 2)
        self.assertEqual({x["direction"] for x in groups}, {"LONG", "SHORT"})


if __name__ == "__main__":
    unittest.main()
