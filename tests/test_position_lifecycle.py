import random
import unittest

import futures_alerts as engine


def make_position(stage="OPEN", side="LONG"):
    entry = 100.0
    sl = 99.0 if side == "LONG" else 101.0
    return engine.normalize_position("test_usdt", {
        "id": "T-test", "side": side, "entry": entry, "sl": sl,
        "initial_sl": sl, "tp1": 101.2 if side == "LONG" else 98.8,
        "tp2": 102.5 if side == "LONG" else 97.5,
        "tp3": 104.0 if side == "LONG" else 96.0,
        "stage": stage, "remaining": {"OPEN": 1.0, "TP1_HIT": 0.5, "TP2_HIT": 0.25}[stage],
        "realized_r": 0.0, "legs": [], "risk_usd": 2.0,
        "open_ms": 1_000, "last_check_ms": 1_000,
    })


class AdmissionCapacityTests(unittest.TestCase):
    def test_one_open_position_does_not_block_another_symbol(self):
        positions = {"btc_usdt": make_position()}
        self.assertEqual(engine.available_entry_slots(positions), 1)

    def test_two_full_risk_positions_reach_risk_cap(self):
        positions = {"btc_usdt": make_position(), "eth_usdt": make_position()}
        self.assertEqual(engine.available_entry_slots(positions), 0)

    def test_tp1_releases_full_risk_slot_but_keeps_position_tracked(self):
        positions = {"btc_usdt": make_position("TP1_HIT"), "eth_usdt": make_position()}
        self.assertEqual(len(positions), 2)
        self.assertEqual(engine.count_full_risk_positions(positions), 1)
        self.assertEqual(engine.available_entry_slots(positions), 1)

    def test_total_position_cap_is_independent_of_risk_cap(self):
        positions = {f"coin{i}_usdt": make_position("TP1_HIT") for i in range(engine.MAX_OPEN_POSITIONS)}
        self.assertEqual(engine.count_full_risk_positions(positions), 0)
        self.assertEqual(engine.available_entry_slots(positions), 0)

    def test_closed_positions_do_not_consume_capacity(self):
        p = make_position()
        p["closed"] = True
        positions = {"btc_usdt": p}
        self.assertEqual(engine.count_full_risk_positions(positions), 0)
        self.assertEqual(engine.available_entry_slots(positions), 1)

    def test_capacity_never_negative_over_1000_random_portfolios(self):
        rng = random.Random(20261206)
        stages = ["OPEN", "TP1_HIT", "TP2_HIT"]
        for _ in range(1000):
            n = rng.randrange(0, 20)
            positions = {f"s{i}_usdt": make_position(rng.choice(stages)) for i in range(n)}
            slots = engine.available_entry_slots(positions)
            self.assertGreaterEqual(slots, 0)
            self.assertLessEqual(slots, engine.MAX_NEW_PER_RUN)
            if len(positions) >= engine.MAX_OPEN_POSITIONS or engine.count_full_risk_positions(positions) >= engine.MAX_FULL_RISK_POSITIONS:
                self.assertEqual(slots, 0)
            else:
                self.assertLessEqual(len(positions) + slots, engine.MAX_OPEN_POSITIONS)
                self.assertLessEqual(engine.count_full_risk_positions(positions) + slots,
                                     engine.MAX_FULL_RISK_POSITIONS)


class PositionLifecycleTests(unittest.TestCase):
    def test_tp1_moves_stop_to_break_even(self):
        p = make_position()
        events = engine.advance_position(p, [{
            "time": 2_000, "open": 100.0, "high": 101.3, "low": 100.2, "close": 101.0
        }])
        self.assertEqual(p["stage"], "TP1_HIT")
        self.assertTrue(p["be_applied"])
        self.assertAlmostEqual(p["sl"], 100.15)
        self.assertEqual(events[0]["name"], "TP1")
        self.assertAlmostEqual(p["remaining"], 0.5)

    def test_tp2_locks_stop_at_tp1(self):
        p = make_position("TP1_HIT")
        events = engine.advance_position(p, [{
            "time": 3_000, "open": 101.0, "high": 102.6, "low": 100.5, "close": 102.0
        }])
        self.assertEqual(p["stage"], "TP2_HIT")
        self.assertAlmostEqual(p["sl"], p["tp1"])
        self.assertEqual(events[0]["name"], "TP2")
        self.assertAlmostEqual(p["remaining"], 0.25)

    def test_tp3_closes_position_and_realizes_remaining_leg(self):
        p = make_position("TP2_HIT")
        events = engine.advance_position(p, [{
            "time": 4_000, "open": 102.5, "high": 104.1, "low": 102.0, "close": 104.0
        }])
        self.assertTrue(p["closed"])
        self.assertEqual(p["exit_reason"], "TP3")
        self.assertEqual(p["remaining"], 0.0)
        self.assertEqual(events[-1]["type"], "EXIT")

    def test_short_tp1_moves_stop_down_to_break_even_offset(self):
        p = make_position(side="SHORT")
        events = engine.advance_position(p, [{
            "time": 5_000, "open": 100.0, "high": 99.8, "low": 98.7, "close": 99.0
        }])
        self.assertEqual(p["stage"], "TP1_HIT")
        self.assertAlmostEqual(p["sl"], 99.85)
        self.assertEqual(events[0]["name"], "TP1")

    def test_gap_through_stop_uses_worse_open_price(self):
        p = make_position()
        events = engine.advance_position(p, [{
            "time": 6_000, "open": 98.5, "high": 99.0, "low": 98.0, "close": 98.7
        }])
        self.assertTrue(p["closed"])
        self.assertEqual(p["exit_reason"], "SL")
        self.assertEqual(p["exit_price"], 98.5)
        self.assertEqual(events[0]["type"], "EXIT")


class SizingTests(unittest.TestCase):
    def test_200_usd_equity_never_exceeds_one_percent_risk_budget(self):
        result = engine.compute_position_size(100.0, 99.0, "LONG", equity_usd=200, leverage=100)
        self.assertIsNotNone(result)
        self.assertLessEqual(result["risk_usd"], 2.0)
        self.assertFalse(result["live_execution_allowed"])

    def test_invalid_stop_geometry_is_rejected(self):
        self.assertIsNone(engine.compute_position_size(100.0, 101.0, "LONG", equity_usd=200))


if __name__ == "__main__":
    unittest.main(verbosity=2)
