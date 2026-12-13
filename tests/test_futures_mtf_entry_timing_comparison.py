import unittest

from futures_mtf_entry_timing_comparison import _trade


class EntryTimingComparisonTests(unittest.TestCase):
    def rows(self):
        return [{"time": i * 900_000, "open": 100.0, "high": 100.1,
                 "low": 99.9, "close": 100.0, "volume": 1.0} for i in range(10)]

    def event(self, side="LONG"):
        return {"symbol": "btc_usdt", "side": side, "period": "out_of_sample_30d",
                "atr_at_confirmation": 2.0}

    def test_outcome_starts_after_entry_bar(self):
        rows = self.rows()
        rows[3].update({"high": 101.2, "low": 100.1, "close": 101.0})
        trade = _trade(self.event(), rows, [], 2, 100.0, rows[2]["time"], 3)
        self.assertEqual(trade["outcome"], "TARGET")

    def test_missing_or_short_forward_window_rejected(self):
        self.assertIsNone(_trade(self.event(), self.rows()[:5], [], 2, 100, 1_800_000, 5))

    def test_same_bar_ambiguity_assumed_stop(self):
        rows = self.rows()
        rows[3].update({"high": 101.2, "low": 98.8})
        trade = _trade(self.event(), rows, [], 2, 100, rows[2]["time"], 3)
        self.assertEqual(trade["outcome"], "AMBIGUOUS")
        self.assertLess(trade["net_r"], 0)

    def test_short_side_uses_correct_barriers(self):
        rows = self.rows()
        rows[3].update({"high": 99.9, "low": 98.8})
        trade = _trade(self.event("SHORT"), rows, [], 2, 100, rows[2]["time"], 3)
        self.assertEqual(trade["outcome"], "TARGET")


if __name__ == "__main__":
    unittest.main()
