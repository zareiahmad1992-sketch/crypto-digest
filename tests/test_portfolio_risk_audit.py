import unittest

from portfolio_risk_audit import aggregate_portfolio_snapshots


def snap(ts, setup, *, realized=0, unrealized=0, fee=0, slip=0,
         funding=0, risk=1, opened=True):
    return {
        "timestamp_ms": ts, "setup_id": setup, "realized_r": realized,
        "unrealized_r": unrealized, "fee_cost_r": fee,
        "slippage_cost_r": slip, "funding_cost_r": funding,
        "open_risk_r": risk if opened else 0, "is_open": opened,
    }


class PortfolioRiskAuditTests(unittest.TestCase):
    def test_overlapping_positions_aggregate_mark_to_market_and_costs(self):
        rows = [
            snap(1, "A", unrealized=-0.4, fee=0.1, risk=1),
            snap(2, "B", unrealized=-0.3, fee=0.1, risk=1),
            snap(3, "A", realized=-0.5, unrealized=0, fee=0.1, slip=0.05,
                 funding=0.02, opened=False),
            snap(4, "B", realized=-0.2, unrealized=0, fee=0.1, slip=0.05,
                 funding=-0.01, opened=False),
        ]
        result = aggregate_portfolio_snapshots(rows)
        self.assertEqual(result["max_concurrent_positions"], 2)
        self.assertEqual(result["peak_open_risk_r"], 2)
        self.assertAlmostEqual(result["curve"][1]["portfolio_equity_r"], -0.8)
        self.assertAlmostEqual(result["final_equity_r"], -1.11)
        self.assertAlmostEqual(result["max_floating_drawdown_r"], 1.11)
        self.assertEqual(result["unit"], "R")

    def test_closed_trade_remains_in_ledger_after_close(self):
        rows = [
            snap(1, "A", realized=0.8, fee=0.1, opened=False),
            snap(2, "B", unrealized=-0.2, fee=0.1),
        ]
        result = aggregate_portfolio_snapshots(rows)
        self.assertAlmostEqual(result["curve"][-1]["realized_net_r"], 0.6)
        self.assertAlmostEqual(result["curve"][-1]["portfolio_equity_r"], 0.4)

    def test_funding_receipt_reduces_cost(self):
        result = aggregate_portfolio_snapshots([
            snap(1, "A", realized=0.2, fee=0.1, funding=-0.05, opened=False)
        ])
        self.assertAlmostEqual(result["final_equity_r"], 0.15)

    def test_duplicate_timestamp_per_setup_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate snapshot"):
            aggregate_portfolio_snapshots([snap(1, "A"), snap(1, "A")])

    def test_closed_position_cannot_retain_open_risk_or_unrealized(self):
        with self.assertRaisesRegex(ValueError, "closed position"):
            aggregate_portfolio_snapshots([snap(1, "A", unrealized=0.1, opened=False)])

    def test_non_finite_and_negative_risk_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "finite"):
            aggregate_portfolio_snapshots([snap(1, "A", unrealized=float("nan"))])
        with self.assertRaisesRegex(ValueError, "cannot be negative"):
            aggregate_portfolio_snapshots([snap(1, "A", risk=-1)])

    def test_empty_input_is_safe(self):
        result = aggregate_portfolio_snapshots([])
        self.assertEqual(result["curve"], [])
        self.assertEqual(result["final_equity_r"], 0.0)


if __name__ == "__main__":
    unittest.main()
