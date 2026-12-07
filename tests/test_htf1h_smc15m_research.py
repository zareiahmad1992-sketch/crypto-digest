import unittest

from htf1h_smc15m_research import resample_1h
from strategy_experiments import simulate_custom


class Htf1hSmcTests(unittest.TestCase):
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
