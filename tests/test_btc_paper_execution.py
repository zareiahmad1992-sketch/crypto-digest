import tempfile
import unittest
from pathlib import Path

from research.btc_lab.paper_ledger import PaperLedger
from research.btc_lab.paper_execution import (
    apply_paper_fill, prepare_paper_order, simulate_paper_exit,
)


def signal(**overrides):
    result = {
        "policy_id": "btc-forward-v1",
        "candidate": "donchian20",
        "horizon_hours": 1,
        "setup_close_time_ms": 1000,
        "confirmation_close_time_ms": 2000,
        "entry_open_time_ms": 2001,
        "side": "LONG",
        "confirmation_status": "CONFIRMED",
        "authorization_status": "ENTRY_READY",
        "entry_mark_price": 100.0,
        "risk_plan": {"side": "LONG", "stop_loss": 99.0},
    }
    result.update(overrides)
    return result


def risk(**overrides):
    result = {
        "status": "SIZED_RESEARCH_ONLY",
        "quantity_btc": 0.01,
        "entry_reference": 100.0,
        "stop_reference": 99.0,
        "order_submitted": False,
    }
    result.update(overrides)
    return result


def mark_bar(open_time, o, h, l, c):
    return {
        "symbol": "BTCUSDT", "source": "binance_usdm_mark_price",
        "interval": "15m", "open_time_ms": open_time,
        "close_time_ms": open_time + 899_999,
        "open": o, "high": h, "low": l, "close": c,
    }


class PaperExecutionTests(unittest.TestCase):
    def test_confirmation_is_mandatory(self):
        result = prepare_paper_order(signal(confirmation_status="WAITING"), risk())
        self.assertEqual(result["reason"], "ENTRY_CONFIRMATION_REQUIRED")

    def test_entry_authorization_is_mandatory(self):
        result = prepare_paper_order(signal(authorization_status="BLOCKED"), risk())
        self.assertEqual(result["reason"], "MARK_PRICE_ENTRY_NOT_AUTHORIZED")

    def test_risk_gate_is_mandatory(self):
        result = prepare_paper_order(signal(), risk(status="BLOCKED"))
        self.assertEqual(result["reason"], "RISK_GATE_BLOCKED")

    def test_plan_is_paper_only_and_idempotently_identified(self):
        result = prepare_paper_order(signal(), risk())
        self.assertEqual(result["status"], "READY_FOR_PAPER")
        self.assertFalse(result["order_submitted"])
        self.assertIsNone(result["exchange_order_id"])
        self.assertEqual(result["targets"], {"1R": 101.0, "2R": 102.0, "3R": 103.0})
        self.assertEqual(result["signal_id"], prepare_paper_order(signal(), risk())["signal_id"])

    def test_risk_entry_reference_must_match_mark_price_entry(self):
        result = prepare_paper_order(signal(), risk(entry_reference=101))
        self.assertEqual(result["reason"], "RISK_ENTRY_REFERENCE_MISMATCH")

    def test_risk_stop_reference_must_match_structural_stop(self):
        result = prepare_paper_order(signal(), risk(stop_reference=98.0))
        self.assertEqual(result["reason"], "RISK_STOP_REFERENCE_MISMATCH")

    def test_fill_requires_exact_mark_price_bar(self):
        plan = prepare_paper_order(signal(), risk())
        result = apply_paper_fill({}, plan, mark_bar(2000, 100, 101, 99, 100))
        self.assertEqual(result["reason"], "MISSING_EXPECTED_MARK_PRICE_OPEN")

    def test_fill_rejects_last_price_source(self):
        plan = prepare_paper_order(signal(), risk())
        bar = mark_bar(2001, 100, 101, 99, 100)
        bar["source"] = "binance_usdm"
        result = apply_paper_fill({}, plan, bar)
        self.assertEqual(result["reason"], "WRONG_EXECUTION_DATA_SOURCE")

    def test_duplicate_signal_cannot_open_twice(self):
        plan = prepare_paper_order(signal(), risk())
        book = {}
        fill = apply_paper_fill(book, plan, mark_bar(2001, 100, 101, 99, 100))
        self.assertEqual(fill["status"], "PAPER_OPEN")
        duplicate = apply_paper_fill(book, plan, mark_bar(2001, 100, 101, 99, 100))
        self.assertEqual(duplicate["reason"], "DUPLICATE_SIGNAL")

    def test_exit_simulation_is_mark_price_only(self):
        plan = prepare_paper_order(signal(), risk())
        position = apply_paper_fill({}, plan, mark_bar(2001, 100, 100.5, 99.5, 100.2))
        bars = [
            mark_bar(2001, 100, 100.5, 99.5, 100.2),
            mark_bar(902001, 100.2, 101.2, 100.0, 101.0),
            mark_bar(1802001, 101.0, 101.3, 100.8, 101.1),
            mark_bar(2702001, 101.1, 101.3, 100.9, 101.0),
        ]
        result = simulate_paper_exit(position, bars, target_r=1)
        self.assertEqual(result["status"], "PAPER_CLOSED")
        self.assertFalse(result["order_submitted"])
        self.assertEqual(result["trade"]["exit_reason"], "TARGET")

    def test_durable_ledger_recovers_and_blocks_duplicate_after_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "paper.jsonl"
            ledger = PaperLedger(path)
            plan = prepare_paper_order(signal(), risk(), ledger=ledger)
            reopened_ledger = PaperLedger(path)
            book = {}
            position = apply_paper_fill(
                book, plan, mark_bar(2001, 100, 100.5, 99.5, 100.2),
                ledger=reopened_ledger,
            )
            self.assertEqual(position["status"], "PAPER_OPEN")
            duplicate = apply_paper_fill(
                {}, plan, mark_bar(2001, 100, 100.5, 99.5, 100.2),
                ledger=PaperLedger(path),
            )
            self.assertEqual(duplicate["reason"], "DUPLICATE_SIGNAL")
            bars = [
                mark_bar(2001, 100, 100.5, 99.5, 100.2),
                mark_bar(902001, 100.2, 101.2, 100.0, 101.0),
                mark_bar(1802001, 101.0, 101.3, 100.8, 101.1),
                mark_bar(2702001, 101.1, 101.3, 100.9, 101.0),
            ]
            exit_result = simulate_paper_exit(
                position, bars, target_r=1, ledger=PaperLedger(path),
            )
            self.assertEqual(exit_result["status"], "PAPER_CLOSED")
            recovered = PaperLedger(path).recover()
            self.assertEqual(recovered["positions"][plan["signal_id"]]["status"], "PAPER_CLOSED")
            self.assertFalse(recovered["order_submitted"])

    def test_missing_mark_gap_keeps_exit_incomplete(self):
        plan = prepare_paper_order(signal(), risk())
        position = apply_paper_fill({}, plan, mark_bar(2001, 100, 100.5, 99.5, 100.2))
        bars = [
            mark_bar(2001, 100, 100.5, 99.5, 100.2),
            mark_bar(1802001, 101, 101.2, 100.8, 101),
        ]
        result = simulate_paper_exit(position, bars, target_r=3)
        self.assertEqual(result["status"], "PAPER_EXIT_INCOMPLETE")
        self.assertEqual(result["trade"]["status"], "INCOMPLETE_DATA_GAP")


if __name__ == "__main__":
    unittest.main()
