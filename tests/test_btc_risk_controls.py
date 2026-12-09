import unittest

from research.btc_lab.risk_controls import RiskLimits, calculate_research_position


def size(**overrides):
    args = dict(
        equity=10_000.0,
        entry=100_000.0,
        stop=99_000.0,
        side="LONG",
        daily_realized_pnl=0.0,
        open_risk_amount=0.0,
        open_positions=0,
        spread_bps=1.0,
        data_age_seconds=10,
    )
    args.update(overrides)
    return calculate_research_position(**args)


class RiskControlTests(unittest.TestCase):
    def test_size_is_capped_by_trade_risk_budget(self):
        result = size()
        self.assertEqual(result["status"], "SIZED_RESEARCH_ONLY")
        self.assertLessEqual(result["equity_risk_fraction"], 0.0025)
        self.assertLessEqual(result["notional_equity_multiple"], 1.0)
        self.assertFalse(result["order_submitted"])

    def test_wrong_side_stop_blocks(self):
        self.assertEqual(size(stop=100_001)["reason"], "STOP_ON_WRONG_SIDE")
        self.assertEqual(size(side="SHORT", stop=99_999)["reason"], "STOP_ON_WRONG_SIDE")

    def test_daily_loss_limit_blocks(self):
        self.assertEqual(size(daily_realized_pnl=-100)["reason"], "DAILY_LOSS_LIMIT_REACHED")

    def test_open_position_limit_blocks(self):
        self.assertEqual(size(open_positions=1)["reason"], "MAX_OPEN_POSITIONS_REACHED")

    def test_open_risk_budget_blocks(self):
        self.assertEqual(size(open_risk_amount=50)["reason"], "OPEN_RISK_BUDGET_EXHAUSTED")

    def test_stale_data_blocks(self):
        self.assertEqual(size(data_age_seconds=121)["reason"], "STALE_MARKET_DATA")

    def test_wide_spread_blocks(self):
        self.assertEqual(size(spread_bps=5.01)["reason"], "SPREAD_LIMIT_EXCEEDED")

    def test_invalid_and_nonfinite_inputs_block(self):
        self.assertEqual(size(equity=float("nan"))["reason"], "INVALID_EQUITY_OR_PRICE")
        self.assertEqual(size(fee_bps_per_side=float("inf"))["reason"], "NONFINITE_RISK_INPUT")

    def test_invalid_custom_limits_fail_closed(self):
        invalid = RiskLimits(max_trade_risk_fraction=2.0)
        result = calculate_research_position(
            equity=10_000, entry=100_000, stop=99_000, side="LONG",
            daily_realized_pnl=0, open_risk_amount=0, open_positions=0,
            spread_bps=1, data_age_seconds=10, limits=invalid,
        )
        self.assertEqual(result["reason"], "INVALID_RISK_LIMITS")

    def test_zero_position_limit_fails_closed(self):
        invalid = RiskLimits(max_positions=0)
        result = calculate_research_position(
            equity=10_000, entry=100_000, stop=99_000, side="LONG",
            daily_realized_pnl=0, open_risk_amount=0, open_positions=0,
            spread_bps=1, data_age_seconds=10, limits=invalid,
        )
        self.assertEqual(result["reason"], "INVALID_RISK_LIMITS")

    def test_custom_limits_are_respected(self):
        limits = RiskLimits(max_trade_risk_fraction=0.001, max_notional_fraction=0.5)
        result = calculate_research_position(
            equity=10_000, entry=100_000, stop=99_000, side="LONG",
            daily_realized_pnl=0, open_risk_amount=0, open_positions=0,
            spread_bps=1, data_age_seconds=10, limits=limits,
        )
        self.assertLessEqual(result["equity_risk_fraction"], 0.001)
        self.assertLessEqual(result["notional_equity_multiple"], 0.5)


if __name__ == "__main__":
    unittest.main()
