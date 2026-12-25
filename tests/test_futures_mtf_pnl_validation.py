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
        rows = self.rows(move="none")
        for i in range(8, 45):
            rows.append({"time": i * 900_000, "open": 100.0, "high": 100.1,
                         "low": 99.9, "close": 100.0, "volume": 1.0})
        funding = [{"time": 28_800_000, "rate": 0.001}]
        long_trade = _simulate_trade(
            self.event("LONG"), rows, funding, 0, 0, horizon_bars=40
        )
        short_trade = _simulate_trade(
            self.event("SHORT"), rows, funding, 0, 0, horizon_bars=40
        )
        self.assertEqual(long_trade["funding_events"], 1)
        self.assertGreater(long_trade["funding_cost_per_unit"], 0)
        self.assertLess(short_trade["funding_cost_per_unit"], 0)

    def test_entry_timestamp_funding_is_not_charged_before_position_exists(self):
        funding = [{"time": 1_800_000, "rate": 0.001}]
        trade = _simulate_trade(self.event("LONG"), self.rows(), funding, 0, 0)
        self.assertEqual(trade["funding_events"], 0)

    def test_missing_candle_inside_execution_window_rejects_trade(self):
        rows = self.rows()
        del rows[3]
        trade = _simulate_trade(self.event(), rows, [], 0, 0)
        self.assertIsNone(trade)

    def test_exit_policy_supports_asymmetric_target_and_stop(self):
        rows = self.rows(move="target")
        rows[3].update({"high": 101.7, "low": 100.1, "close": 101.6})
        trade = _simulate_trade(
            self.event(), rows, [], 0, 0, target_atr=0.75, stop_atr=0.5, horizon_bars=4
        )
        self.assertEqual(trade["outcome"], "TARGET")
        self.assertAlmostEqual(trade["gross_r"], 1.5, places=5)

    def test_aggregate_counts_and_net_r(self):
        trade = _simulate_trade(self.event(), self.rows(), [], 5, 2)
        summary = _aggregate([trade])
        self.assertEqual(summary["trades"], 1)
        self.assertIsNotNone(summary["net_r_avg"])

    def test_aggregate_context_groups_preserve_sample_count(self):
        from futures_mtf_pnl_validation import _context_groups
        trades = [
            {"net_r": 0.2, "gross_r": 0.3, "risk_per_unit": 1.0, "fees_per_unit": 0.1,
             "funding_cost_per_unit": 0.0, "funding_complete": True, "funding_events": 0,
             "outcome": "TARGET", "body_quality": "BODY_GE_0.6"},
            {"net_r": -0.2, "gross_r": -0.1, "risk_per_unit": 1.0, "fees_per_unit": 0.1,
             "funding_cost_per_unit": 0.0, "funding_complete": True, "funding_events": 0,
             "outcome": "STOP", "body_quality": "BODY_LT_0.6"},
        ]
        groups = _context_groups(trades, "body_quality")
        self.assertEqual(groups["BODY_GE_0.6"]["trades"], 1)
        self.assertEqual(groups["BODY_LT_0.6"]["trades"], 1)


if __name__ == "__main__":
    unittest.main()
