import unittest

import backtest_xt as bt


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

    def test_metrics_are_net_r_and_drawdown_chronological(self):
        result = bt.metrics([
            {"r_net": 1.0}, {"r_net": -0.5}, {"r_net": 0.5}
        ])
        self.assertEqual(result["n"], 3)
        self.assertAlmostEqual(result["total_r"], 1.0)
        self.assertAlmostEqual(result["expectancy_r"], 1.0 / 3.0, places=4)
        self.assertAlmostEqual(result["max_drawdown_r"], 0.5)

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


if __name__ == "__main__":
    unittest.main()
