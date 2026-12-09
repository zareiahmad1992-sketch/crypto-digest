import unittest
from datetime import datetime, timezone
import tempfile
from pathlib import Path

from research.btc_lab.paper_ledger import PaperLedger
from research.btc_lab.paper_safety_latch import PaperSafetyLatch
from research.btc_lab.paper_portfolio_risk import (
    calculate_paper_risk,
    portfolio_metrics,
)


def seed_plan(signal_id):
    return {
        "status": "READY_FOR_PAPER", "signal_id": signal_id,
        "policy_id": "btc-forward-v1", "candidate": "donchian20",
        "horizon_hours": 1, "setup_close_time_ms": 1000,
        "signal_close_time_ms": 2000, "entry_open_time_ms": 2001,
        "side": "LONG", "entry_reference": 100000.0, "stop_loss": 99000.0,
        "risk_per_btc": 1000.0, "quantity_btc": 0.01,
        "risk_result": {
            "status": "SIZED_RESEARCH_ONLY",
            "estimated_loss_including_assumed_costs": 12.0,
            "quantity_btc": 0.01,
            "entry_reference": 100000.0,
            "stop_reference": 99000.0,
            "order_submitted": False,
        },
        "execution_mode": "PAPER_ONLY", "order_submitted": False,
    }


def seed_position(plan):
    return {
        **plan, "status": "PAPER_OPEN",
        "entry_fill_mark_price": 100000.0,
        "entry_fill_time_ms": 2001,
        "risk_per_btc_actual": 1000.0,
        "execution_source": "binance_usdm_mark_price",
        "order_submitted": False,
    }


def utc_ms(year, month, day, hour=12):
    return int(datetime(year, month, day, hour, tzinfo=timezone.utc).timestamp() * 1000)


class PaperPortfolioRiskTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.ledger = PaperLedger(Path(self.temp.name) / "paper.jsonl")
        self.now = utc_ms(2026, 12, 9)

    def tearDown(self):
        self.temp.cleanup()

    def add_open(self, signal_id):
        plan = seed_plan(signal_id)
        self.ledger.record_plan(plan)
        self.ledger.record_fill(seed_position(plan))

    def add_closed(self, signal_id, pnl_per_btc, exit_time):
        plan = seed_plan(signal_id)
        self.ledger.record_plan(plan)
        self.ledger.record_fill(seed_position(plan))
        self.ledger.record_exit({
            "status": "PAPER_CLOSED", "signal_id": signal_id,
            "target_r": 1, "order_submitted": False,
            "trade": {
                "status": "CLOSED", "exit_time_ms": exit_time,
                "net_pnl_per_btc_assumed": pnl_per_btc,
            },
        })

    def test_open_exposure_is_recovered_from_ledger(self):
        self.add_open("a" * 64)
        metrics = portfolio_metrics(self.ledger, as_of_ms=self.now)
        self.assertEqual(metrics["open_positions"], 1)
        self.assertEqual(metrics["open_risk_amount"], 12.0)
        self.assertFalse(metrics["order_submitted"])

    def test_multiple_open_positions_are_all_reconciled(self):
        self.add_open("1" * 64)
        self.add_open("2" * 64)
        metrics = portfolio_metrics(self.ledger, as_of_ms=self.now)
        self.assertEqual(metrics["open_positions"], 2)
        self.assertEqual(metrics["open_risk_amount"], 24.0)

    def test_multiple_open_positions_and_incomplete_exit_are_aggregated(self):
        self.add_open("3" * 64)
        plan = seed_plan("4" * 64)
        self.ledger.record_plan(plan)
        self.ledger.record_fill(seed_position(plan))
        self.ledger.record_exit({
            "status": "PAPER_EXIT_INCOMPLETE", "signal_id": "4" * 64,
            "order_submitted": False, "reason": "DATA_GAP",
            "trade": {"status": "INCOMPLETE_DATA_GAP"},
        })
        metrics = portfolio_metrics(self.ledger, as_of_ms=self.now)
        self.assertEqual(metrics["open_positions"], 2)
        self.assertEqual(metrics["open_risk_amount"], 24.0)

    def test_kill_switch_blocks_before_sizing(self):
        result = calculate_paper_risk(
            self.ledger, equity=10000, entry=100000, stop=99000, side="LONG",
            spread_bps=1, data_age_seconds=1, as_of_ms=self.now,
            kill_switch_active=True,
        )
        self.assertEqual(result["reason"], "KILL_SWITCH_ACTIVE")

    def test_missing_kill_switch_state_fails_closed(self):
        result = calculate_paper_risk(
            self.ledger, equity=10000, entry=100000, stop=99000, side="LONG",
            spread_bps=1, data_age_seconds=1, as_of_ms=self.now,
            kill_switch_active=None,
        )
        self.assertEqual(result["reason"], "KILL_SWITCH_STATE_REQUIRED")

    def test_persistent_latch_active_blocks_and_survives_restart(self):
        latch = PaperSafetyLatch(Path(self.temp.name) / "persistent-latch.json")
        latch.activate("paper safety test")
        restarted = PaperSafetyLatch(Path(self.temp.name) / "persistent-latch.json")
        result = calculate_paper_risk(
            self.ledger, equity=10000, entry=100000, stop=99000, side="LONG",
            spread_bps=1, data_age_seconds=1, as_of_ms=self.now,
            kill_switch_latch=restarted,
        )
        self.assertEqual(result["reason"], "KILL_SWITCH_ACTIVE")

    def test_persistent_latch_missing_or_corrupt_blocks(self):
        latch = PaperSafetyLatch(Path(self.temp.name) / "missing-latch.json")
        result = calculate_paper_risk(
            self.ledger, equity=10000, entry=100000, stop=99000, side="LONG",
            spread_bps=1, data_age_seconds=1, as_of_ms=self.now,
            kill_switch_latch=latch,
        )
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("PERSISTENT_KILL_SWITCH_UNAVAILABLE", result["reason"])

    def test_persistent_latch_inactive_requires_explicit_reset(self):
        latch = PaperSafetyLatch(Path(self.temp.name) / "reset-latch.json")
        latch.activate("initial block")
        latch.reset(
            acknowledgement=PaperSafetyLatch.reset_acknowledgement(),
            reason="reviewed test reset",
        )
        result = calculate_paper_risk(
            self.ledger, equity=10000, entry=100000, stop=99000, side="LONG",
            spread_bps=1, data_age_seconds=1, as_of_ms=self.now,
            kill_switch_latch=latch,
        )
        self.assertEqual(result["status"], "SIZED_RESEARCH_ONLY")

    def test_explicit_equity_required_no_default_balance(self):
        result = calculate_paper_risk(
            self.ledger, equity=None, entry=100000, stop=99000, side="LONG",
            spread_bps=1, data_age_seconds=1, as_of_ms=self.now,
            kill_switch_active=False,
        )
        self.assertEqual(result["reason"], "INVALID_EQUITY_OR_PRICE")

    def test_existing_open_position_blocks_second_position(self):
        self.add_open("a" * 64)
        result = calculate_paper_risk(
            self.ledger, equity=10000, entry=100000, stop=99000, side="LONG",
            spread_bps=1, data_age_seconds=1, as_of_ms=self.now,
            kill_switch_active=False,
        )
        self.assertEqual(result["reason"], "MAX_OPEN_POSITIONS_REACHED")
        self.assertEqual(result["portfolio_snapshot"]["open_positions"], 1)

    def test_realized_pnl_counts_only_current_utc_day(self):
        self.add_closed("b" * 64, 100.0, self.now - 1000)
        self.add_closed("c" * 64, -500.0, self.now - 86_400_000)
        metrics = portfolio_metrics(self.ledger, as_of_ms=self.now)
        self.assertAlmostEqual(metrics["daily_realized_pnl"], 1.0)
        self.assertEqual(metrics["open_positions"], 0)

    def test_daily_loss_lock_uses_closed_net_pnl(self):
        self.add_closed("d" * 64, -200000.0, self.now - 1000)
        result = calculate_paper_risk(
            self.ledger, equity=10000, entry=100000, stop=99000, side="LONG",
            spread_bps=1, data_age_seconds=1, as_of_ms=self.now,
            kill_switch_active=False,
        )
        self.assertEqual(result["reason"], "DAILY_LOSS_LIMIT_REACHED")

    def test_persisted_risk_quantity_mismatch_fails_closed(self):
        plan = seed_plan("f" * 64)
        plan["risk_result"]["quantity_btc"] = 0.02
        self.ledger.record_plan(plan)
        self.ledger.record_fill(seed_position(plan))
        result = calculate_paper_risk(
            self.ledger, equity=10000, entry=100000, stop=99000, side="LONG",
            spread_bps=1, data_age_seconds=1, as_of_ms=self.now,
            kill_switch_active=False,
        )
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("PERSISTED_RISK_QUANTITY_MISMATCH", result["reason"])

    def test_incomplete_exit_remains_open_risk(self):
        plan = seed_plan("e" * 64)
        self.ledger.record_plan(plan)
        self.ledger.record_fill(seed_position(plan))
        self.ledger.record_exit({
            "status": "PAPER_EXIT_INCOMPLETE", "signal_id": "e" * 64,
            "order_submitted": False, "reason": "DATA_GAP",
            "trade": {"status": "INCOMPLETE_DATA_GAP"},
        })
        metrics = portfolio_metrics(self.ledger, as_of_ms=self.now)
        self.assertEqual(metrics["open_positions"], 1)
        self.assertEqual(metrics["open_risk_amount"], 12.0)


if __name__ == "__main__":
    unittest.main()
