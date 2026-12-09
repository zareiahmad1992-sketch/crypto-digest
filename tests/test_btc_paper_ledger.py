import json
import tempfile
import unittest
from pathlib import Path

from research.btc_lab.paper_ledger import PaperLedger, PaperLedgerError


SIGNAL_ID = "a" * 64


def plan(**overrides):
    value = {
        "status": "READY_FOR_PAPER",
        "signal_id": SIGNAL_ID,
        "policy_id": "btc-forward-v1",
        "candidate": "donchian20",
        "horizon_hours": 1,
        "setup_close_time_ms": 1000,
        "entry_open_time_ms": 2001,
        "side": "LONG",
        "stop_loss": 99.0,
        "quantity_btc": 0.01,
        "execution_mode": "PAPER_ONLY",
        "order_submitted": False,
    }
    value.update(overrides)
    return value


def position(**overrides):
    value = {
        "status": "PAPER_OPEN",
        "signal_id": SIGNAL_ID,
        "policy_id": "btc-forward-v1",
        "execution_source": "binance_usdm_mark_price",
        "entry_fill_mark_price": 100.0,
        "candidate": "donchian20",
        "horizon_hours": 1,
        "setup_close_time_ms": 1000,
        "entry_open_time_ms": 2001,
        "entry_fill_time_ms": 2001,
        "side": "LONG",
        "stop_loss": 99.0,
        "quantity_btc": 0.01,
        "order_submitted": False,
    }
    value.update(overrides)
    return value


def closed(**overrides):
    value = {
        "status": "PAPER_CLOSED",
        "signal_id": SIGNAL_ID,
        "target_r": 1,
        "trade": {"status": "CLOSED"},
        "order_submitted": False,
    }
    value.update(overrides)
    return value


class PaperLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "paper_book.jsonl"
        self.ledger = PaperLedger(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_plan_persists_and_recovers_after_new_instance(self):
        self.assertEqual(self.ledger.record_plan(plan())["status"], "APPENDED")
        recovered = PaperLedger(self.path).recover()
        self.assertEqual(recovered["status"], "RECOVERED")
        self.assertEqual(recovered["positions"][SIGNAL_ID]["status"], "READY_FOR_PAPER")
        self.assertFalse(recovered["order_submitted"])

    def test_exact_duplicate_event_is_idempotent(self):
        self.ledger.record_plan(plan())
        result = self.ledger.record_plan(plan())
        self.assertEqual(result["status"], "DUPLICATE_IGNORED")
        self.assertEqual(self.ledger.recover()["events"], 1)

    def test_different_plan_for_existing_signal_is_rejected(self):
        self.ledger.record_plan(plan())
        with self.assertRaisesRegex(PaperLedgerError, "SIGNAL_ALREADY_EXISTS"):
            self.ledger.record_plan(plan(candidate="ema4h_rsi65"))

    def test_open_requires_previously_persisted_plan(self):
        with self.assertRaisesRegex(PaperLedgerError, "POSITION_OPEN_REQUIRES_PLAN"):
            self.ledger.record_fill(position())

    def test_plan_to_open_to_close_recovers_complete_position(self):
        self.ledger.record_plan(plan())
        self.ledger.record_fill(position())
        self.ledger.record_exit(closed())
        recovered = self.ledger.recover()
        state = recovered["positions"][SIGNAL_ID]
        self.assertEqual(state["status"], "PAPER_CLOSED")
        self.assertEqual(state["position"]["entry_fill_mark_price"], 100.0)
        self.assertEqual(state["exit"]["target_r"], 1)
        self.assertEqual(recovered["events"], 3)

    def test_incomplete_exit_can_be_retried_and_then_closed(self):
        self.ledger.record_plan(plan())
        self.ledger.record_fill(position())
        incomplete = {
            "status": "PAPER_EXIT_INCOMPLETE",
            "signal_id": SIGNAL_ID,
            "order_submitted": False,
            "reason": "INCOMPLETE_DATA_GAP",
            "trade": {"status": "INCOMPLETE_DATA_GAP"},
        }
        self.ledger.record_exit(incomplete)
        self.ledger.record_exit(closed())
        self.assertEqual(
            self.ledger.recover()["positions"][SIGNAL_ID]["status"],
            "PAPER_CLOSED",
        )

    def test_fill_must_match_persisted_plan(self):
        self.ledger.record_plan(plan())
        with self.assertRaisesRegex(PaperLedgerError, "OPEN_PLAN_MISMATCH:entry_open_time_ms"):
            self.ledger.record_fill(position(entry_open_time_ms=999))

    def test_closed_event_requires_closed_replay_result(self):
        self.ledger.record_plan(plan())
        self.ledger.record_fill(position())
        with self.assertRaisesRegex(PaperLedgerError, "INVALID_CLOSED_EXIT"):
            self.ledger.record_exit(closed(trade={"status": "INCOMPLETE_DATA_GAP"}))

    def test_last_price_fill_is_rejected(self):
        self.ledger.record_plan(plan())
        with self.assertRaisesRegex(PaperLedgerError, "FILL_SOURCE_NOT_MARK_PRICE"):
            self.ledger.record_fill(position(execution_source="binance_usdm_last_trade_ohlc"))

    def test_live_order_flag_true_is_rejected(self):
        with self.assertRaisesRegex(PaperLedgerError, "LIVE_ORDER_FLAG_NOT_FALSE"):
            self.ledger.record_plan(plan(order_submitted=True))

    def test_corrupt_line_fails_closed(self):
        self.path.write_text('{"version":1}\nnot-json\n', encoding="utf-8")
        with self.assertRaisesRegex(PaperLedgerError, "CORRUPT_LEDGER_LINE:2"):
            self.ledger.recover()

    def test_event_tampering_is_detected(self):
        self.ledger.record_plan(plan())
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        raw["payload"]["candidate"] = "tampered"
        self.path.write_text(json.dumps(raw) + "\n", encoding="utf-8")
        with self.assertRaisesRegex(PaperLedgerError, "EVENT_HASH_MISMATCH"):
            self.ledger.recover()


if __name__ == "__main__":
    unittest.main()
