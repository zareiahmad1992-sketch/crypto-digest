import unittest

from research.btc_lab.mark_price_execution_replay import (
    make_structure_plan,
    resolve_mark_bar,
    simulate_mark_trade,
)


def history(n=80):
    rows = []
    for index in range(n):
        centre = 100 + index * 0.1
        rows.append({
            "high": centre + 1.0,
            "low": centre - 1.0,
            "close": centre,
        })
    # A confirmed local swing low at index 75, with two right-side bars.
    rows[75]["low"] = 106.0
    return rows


class MarkPriceExecutionReplayTests(unittest.TestCase):
    def test_long_structure_stop_is_below_swing_with_atr_buffer(self):
        rows = history()
        plan = make_structure_plan(rows, entry=110.0, side="LONG", atr=2.0, atr_buffer=0.25)
        self.assertIsNotNone(plan)
        self.assertLess(plan["stop_loss"], plan["swing_reference"])
        self.assertAlmostEqual(
            plan["stop_loss"], plan["swing_reference"] - 0.5
        )
        self.assertAlmostEqual(plan["targets"]["2R"], 110.0 + 2 * plan["risk_per_btc"])

    def test_short_structure_stop_is_above_swing_with_atr_buffer(self):
        rows = history()
        rows[75]["high"] = 115.0
        plan = make_structure_plan(rows, entry=110.0, side="SHORT", atr=2.0, atr_buffer=0.25)
        self.assertIsNotNone(plan)
        self.assertAlmostEqual(plan["stop_loss"], plan["swing_reference"] + 0.5)

    def test_no_confirmed_swing_returns_no_plan(self):
        rows = [{"high": 110 + i, "low": 90 + i, "close": 100 + i} for i in range(20)]
        self.assertIsNone(make_structure_plan(rows, entry=150, side="LONG", atr=2))

    def test_same_bar_stop_and_target_uses_stop_first(self):
        bar = {"open": 100, "high": 112, "low": 88, "close": 100}
        fill, reason = resolve_mark_bar("LONG", bar, stop=90, target=110)
        self.assertEqual(fill, 90)
        self.assertEqual(reason, "STOP_SAME_BAR_AMBIGUITY")

    def test_gap_through_long_stop_fills_at_worse_open(self):
        bar = {"open": 88, "high": 92, "low": 85, "close": 90}
        fill, reason = resolve_mark_bar("LONG", bar, stop=90, target=110)
        self.assertEqual(fill, 88)
        self.assertEqual(reason, "STOP_GAP")

    def test_gap_through_short_stop_fills_at_worse_open(self):
        bar = {"open": 112, "high": 115, "low": 108, "close": 110}
        fill, reason = resolve_mark_bar("SHORT", bar, stop=110, target=90)
        self.assertEqual(fill, 112)
        self.assertEqual(reason, "STOP_GAP")

    def test_trade_costs_reduce_net_r(self):
        plan = {
            "side": "LONG",
            "stop_loss": 90.0,
            "risk_per_btc": 10.0,
        }
        bars = [{
            "open_time_ms": 1001,
            "close_time_ms": 1001 + 15 * 60_000 - 1,
            "open": 100.0,
            "high": 112.0,
            "low": 99.0,
            "close": 111.0,
        }]
        result = simulate_mark_trade(
            bars,
            entry_index=0,
            signal_close_time_ms=1000,
            horizon_hours=1,
            plan=plan,
            target_r=1.0,
            fee_bps_per_side=5.0,
            slippage_bps_per_side=2.0,
        )
        self.assertEqual(result["status"], "CLOSED")
        self.assertEqual(result["exit_reason"], "TARGET")
        self.assertGreater(result["gross_r"], result["net_r_assumed"])

    def test_trade_is_marked_incomplete_when_a_bar_gap_precedes_exit(self):
        plan = {"side": "LONG", "stop_loss": 90.0, "risk_per_btc": 10.0}
        bars = [
            {
                "open_time_ms": 1001,
                "close_time_ms": 1001 + 15 * 60_000 - 1,
                "open": 100.0, "high": 103.0, "low": 99.0, "close": 101.0,
            },
            {
                "open_time_ms": 1001 + 2 * 15 * 60_000,
                "close_time_ms": 1001 + 3 * 15 * 60_000 - 1,
                "open": 101.0, "high": 103.0, "low": 99.0, "close": 102.0,
            },
        ]
        result = simulate_mark_trade(
            bars, entry_index=0, signal_close_time_ms=1000,
            horizon_hours=1, plan=plan, target_r=2.0,
        )
        self.assertEqual(result["status"], "INCOMPLETE_DATA_GAP")


if __name__ == "__main__":
    unittest.main()
