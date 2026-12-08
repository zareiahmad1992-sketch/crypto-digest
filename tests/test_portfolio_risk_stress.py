import unittest

from portfolio_risk_stress import apply_stress


def row(ts, setup, *, realized=0.0, unrealized=0.0, fee=0.1,
        slip=0.02, funding=0.01, opened=True):
    return {
        "timestamp_ms": ts,
        "setup_id": setup,
        "realized_r": realized,
        "unrealized_r": unrealized,
        "fee_cost_r": fee,
        "slippage_cost_r": slip,
        "funding_cost_r": funding,
        "open_risk_r": 1.0 if opened else 0.0,
        "is_open": opened,
    }


class PortfolioRiskStressTests(unittest.TestCase):
    def test_cost_multiplier_scales_all_debits(self):
        rows = [row(1, "A", realized=0.5, opened=False)]
        base = apply_stress(rows, 1.0)
        stressed = apply_stress(rows, 2.0)
        self.assertAlmostEqual(base["portfolio"]["final_equity_r"], 0.37)
        self.assertAlmostEqual(stressed["portfolio"]["final_equity_r"], 0.24)

    def test_one_position_cap_skips_overlapping_later_entry(self):
        rows = [
            row(1, "A", unrealized=-0.2),
            row(2, "B", unrealized=-0.3),
            row(3, "A", realized=-0.5, unrealized=0.0, opened=False),
            row(4, "B", realized=-0.4, unrealized=0.0, opened=False),
        ]
        result = apply_stress(rows, 1.0, 1)
        self.assertEqual(result["accepted_setups"], ["A"])
        self.assertEqual(result["skipped_setups"], ["B"])
        self.assertEqual(result["portfolio"]["max_concurrent_positions"], 1)

    def test_slot_released_when_previous_trade_closes_at_entry_time(self):
        rows = [
            row(1, "A", realized=0.2, opened=False),
            row(1, "B", unrealized=-0.1),
            row(2, "B", realized=-0.1, unrealized=0.0, opened=False),
        ]
        result = apply_stress(rows, 1.0, 1)
        self.assertEqual(set(result["accepted_setups"]), {"A", "B"})
        self.assertEqual(result["skipped_setups"], [])

    def test_invalid_cost_multiplier_rejected(self):
        for value in (0, -1, float("inf"), float("nan")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                apply_stress([row(1, "A", opened=False)], value)

    def test_concurrency_cap_must_be_positive_integer(self):
        for value in (0, -1, 1.5, True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                apply_stress([row(1, "A", opened=False)], 1.0, value)


if __name__ == "__main__":
    unittest.main()
