import unittest

import support_resistance_backtest as bt


class SupportResistanceBacktestTests(unittest.TestCase):
    def test_resample_requires_complete_contiguous_groups(self):
        rows = [
            {"time": i * bt.INTERVAL_MS, "open": 100 + i, "high": 102 + i,
             "low": 99 + i, "close": 101 + i, "volume": 2}
            for i in range(4)
        ]
        rows.pop(2)
        self.assertEqual(bt.resample(rows, 4), [])
        rows.insert(2, {"time": 2 * bt.INTERVAL_MS, "open": 102, "high": 104,
                        "low": 101, "close": 103, "volume": 2})
        hourly = bt.resample(rows, 4)
        self.assertEqual(len(hourly), 1)
        self.assertEqual(hourly[0]["open"], 100)
        self.assertEqual(hourly[0]["close"], 104)
        self.assertEqual(hourly[0]["volume"], 8)

    def test_grouped_levels_exposes_pivot_cluster_strength(self):
        groups = bt.grouped_levels([100.0, 100.05, 101.0], 0.1)
        self.assertEqual(groups[0]["touches"], 2)
        self.assertAlmostEqual(groups[0]["price"], 100.025)
        self.assertEqual(groups[1]["touches"], 1)

    def test_outcome_keeps_both_sides_hit_separate(self):
        event = {"level": 100, "side": "support", "price": 100,
                 "atr": 2}
        future = [
            {"high": 102, "low": 99},
            {"high": 101, "low": 98},
            {"high": 103, "low": 99},
            {"high": 101, "low": 99},
        ]
        outcome, favorable, adverse = bt.classify_outcome(event, future)
        self.assertEqual(outcome, "both_sides_hit")
        self.assertEqual(favorable, 1.5)
        self.assertEqual(adverse, 1.0)

    def test_intrabar_touch_uses_candle_range_and_tolerance(self):
        self.assertEqual(
            bt.bar_touch_distance({"low": 99, "high": 101}, 100, 0.2), 0.0
        )
        self.assertAlmostEqual(
            bt.bar_touch_distance({"low": 100.1, "high": 101}, 100, 0.2), 0.1
        )
        self.assertIsNone(
            bt.bar_touch_distance({"low": 100.3, "high": 101}, 100, 0.2)
        )

    def test_outcome_horizon_scales_with_level_timeframe(self):
        self.assertEqual(bt.OUTCOME_HORIZON_BARS, {"30m": 8, "1h": 16, "4h": 64})

    def test_levels_need_sixty_closed_candles(self):
        self.assertIsNone(bt.find_levels([{
            "time": i * bt.INTERVAL_MS, "open": 100, "high": 101,
            "low": 99, "close": 100, "volume": 1
        } for i in range(59)]))


if __name__ == "__main__":
    unittest.main()
