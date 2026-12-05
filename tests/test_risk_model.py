import unittest

from futures_alerts import compute_position_size


class CrossMarginRiskTests(unittest.TestCase):
    def test_stop_loss_risk_is_capped_at_one_percent_equity(self):
        equity = 10_000.0
        sized = compute_position_size(100.0, 98.0, "LONG", equity_usd=equity, leverage=100)
        self.assertIsNotNone(sized)
        self.assertLessEqual(sized["risk_usd"], equity * 0.01 + 1e-8)
        self.assertAlmostEqual(sized["risk_pct_equity"], 1.0, places=3)
        self.assertEqual(sized["safe_leverage"], 100)
        self.assertEqual(sized["margin_mode"], "CROSS")

    def test_margin_cap_reduces_notional_and_risk(self):
        sized = compute_position_size(100.0, 99.99, "LONG", equity_usd=100.0, leverage=100)
        self.assertIsNotNone(sized)
        self.assertTrue(sized["size_limited_by_margin"])
        self.assertLessEqual(sized["margin_utilization_pct"], 50.0)
        self.assertLessEqual(sized["risk_pct_equity"], 1.0)

    def test_invalid_prices_are_rejected(self):
        self.assertIsNone(compute_position_size(0, 99, "LONG", equity_usd=1000))
        self.assertIsNone(compute_position_size(100, 100, "LONG", equity_usd=1000))
        self.assertIsNone(compute_position_size(100, 101, "LONG", equity_usd=1000))


if __name__ == "__main__":
    unittest.main()
