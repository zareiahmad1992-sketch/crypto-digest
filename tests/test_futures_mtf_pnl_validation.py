import unittest

from futures_mtf_pnl_validation import _simulate_trade, _aggregate


class ExecutionPnlTests(unittest.TestCase):
    def rows(self, side="LONG", move="target"):
        rows = []
        for i in range(8):
            price = 100.0
            rows.append({"time": i * 900_000, "open": price, "high": 100.1,
                         "low": 99.9, "close": price, "volume": 1.0})
        # Confirmation close at 15m candle index 1; entry occurs at next open.
        if move == "target":
            rows[3].update({"high": 101.2, "low": 100.1, "close": 101.0})
        elif move == "stop":
            rows[3].update({"high": 99.9, "low": 98.8, "close": 99.0})
        elif move == "both":
            rows[3].update({"high": 101.2, "low": 98.8, "close": 100.0})
        return rows

    def event(self, side="LONG"):
        return {"symbol": "btc_usdt", "side": side, "confirmation_time": 1_800_000,
                "atr_at_confirmation": 2.0}

    def test_entry_uses_next_bar_open_and_costs_are_charged(self):
        trade = _simulate_trade(self.event(), self.rows(), [], 5, 2)
        self.assertIsNotNone(trade)
        self.assertEqual(trade["entry_time"], 1_800_000)
        self.assertGreater(trade["fees_per_unit"], 0)
        self.assertGreater(trade["gross_pnl_per_unit"], 0)
        self.assertLess(trade["net_pnl_per_unit"], trade["gross_pnl_per_unit"])

    def test_short_side_uses_adverse_slippage(self):
        trade = _simulate_trade(self.event("SHORT"), self.rows("SHORT", "target"), [], 5, 2)
        self.assertLess(trade["entry_fill"], 100.0)
        self.assertGreater(trade["fees_per_unit"], 0)

    def test_same_bar_ambiguity_is_assumed_stop(self):
        trade = _simulate_trade(self.event(), self.rows(move="both"), [], 5, 0)
        self.assertEqual(trade["outcome"], "AMBIGUOUS")
        self.assertLess(trade["gross_pnl_per_unit"], 0)

    def test_funding_debits_long_and_credits_short(self):
        funding = [{"time": 2_700_000, "rate": 0.001}]
        long_trade = _simulate_trade(self.event("LONG"), self.rows(), funding, 0, 0)
        short_trade = _simulate_trade(self.event("SHORT"), self.rows("SHORT"), funding, 0, 0)
        self.assertGreater(long_trade["funding_cost_per_unit"], 0)
        self.assertLess(short_trade["funding_cost_per_unit"], 0)

    def test_aggregate_counts_and_net_r(self):
        trade = _simulate_trade(self.event(), self.rows(), [], 5, 2)
        summary = _aggregate([trade])
        self.assertEqual(summary["trades"], 1)
        self.assertIsNotNone(summary["net_r_avg"])


if __name__ == "__main__":
    unittest.main()
