import unittest
from unittest.mock import patch

from futures_alerts import entry_capacity, scan_for_entries


class EntryCapacityTests(unittest.TestCase):
    def pos(self, stage="OPEN"):
        return {"stage": stage}

    def test_tp1_position_stays_tracked_but_frees_full_risk_slot(self):
        capacity = entry_capacity({"trx_usdt": self.pos("TP1_HIT")})
        self.assertEqual(capacity["total_open"], 1)
        self.assertEqual(capacity["full_risk"], 0)
        self.assertEqual(capacity["entry_slots"], 1)

    def test_two_full_risk_positions_block_new_entry(self):
        capacity = entry_capacity({
            "btc_usdt": self.pos("OPEN"),
            "eth_usdt": self.pos("OPEN"),
        })
        self.assertEqual(capacity["free_full_risk_slots"], 0)
        self.assertEqual(capacity["entry_slots"], 0)

    def test_total_position_limit_blocks_entry_even_if_risk_slots_are_free(self):
        positions = {f"coin{i}_usdt": self.pos("TP1_HIT") for i in range(8)}
        capacity = entry_capacity(positions)
        self.assertEqual(capacity["free_position_slots"], 0)
        self.assertEqual(capacity["entry_slots"], 0)

    def test_open_and_partial_positions_leave_one_full_risk_slot(self):
        capacity = entry_capacity({
            "btc_usdt": self.pos("OPEN"),
            "trx_usdt": self.pos("TP1_HIT"),
        })
        self.assertEqual(capacity["full_risk"], 1)
        self.assertEqual(capacity["entry_slots"], 1)

    def test_tp2_also_frees_full_risk_slot(self):
        capacity = entry_capacity({"trx_usdt": self.pos("TP2_HIT")})
        self.assertEqual(capacity["entry_slots"], 1)


class CandidateScanGateTests(unittest.TestCase):
    def candidate(self):
        return {
            "symbol": "eth_usdt",
            "side": "LONG",
            "entry": 100.0,
            "sl": 99.0,
            "tp1": 101.2,
            "tp2": 102.5,
            "tp3": 104.0,
            "trigger_time": 123456789,
            "trigger_age_min": 1,
            "features": {"confluence_score": 90, "confirmation_count": 8,
                         "vol_ratio": 2.0, "stop_pct": 1.0},
            "sizing": {"risk_usd": 2.0, "required_margin": 10.0,
                       "safe_leverage": 10, "notional": 100.0},
        }

    @patch("futures_alerts.append_signal_archive")
    @patch("futures_alerts.tg_send")
    @patch("futures_alerts.evaluate_setup")
    @patch("futures_alerts.closed_only")
    @patch("futures_alerts.get_klines")
    @patch("futures_alerts.now_ms", return_value=2000000000000)
    def test_paused_entry_gate_still_archives_candidate_without_sending(
        self, _now, klines, closed, evaluate, send, archive
    ):
        from futures_alerts import SYMBOLS
        candidate = self.candidate()
        klines.return_value = []
        closed.return_value = []
        evaluate.return_value = (candidate, None)
        state = {"counter": 0, "cooldowns": {}, "last_signal": {}, "outbox": []}

        with patch("futures_alerts.SYMBOLS", ["btc_usdt", "eth_usdt"]):
            scan_for_entries({}, state, "BEARISH", True, {},
                             allow_entries=False, pause_reason="daily_loss_limit")

        archive.assert_called_once_with(candidate)
        send.assert_not_called()
        self.assertEqual(state["counter"], 0)

    @patch("futures_alerts.append_signal_archive")
    @patch("futures_alerts.tg_send", return_value=True)
    @patch("futures_alerts.format_entry_signal", return_value="entry")
    @patch("futures_alerts.evaluate_setup")
    @patch("futures_alerts.closed_only")
    @patch("futures_alerts.get_klines")
    @patch("futures_alerts.now_ms", return_value=2000000000000)
    def test_tp1_position_does_not_block_a_different_fresh_candidate(
        self, _now, klines, closed, evaluate, _format, send, _archive
    ):
        candidate = self.candidate()
        klines.return_value = []
        closed.return_value = []
        evaluate.return_value = (candidate, None)
        positions = {"trx_usdt": {"stage": "TP1_HIT"}}
        state = {"counter": 0, "cooldowns": {}, "last_signal": {}, "outbox": {}}

        with patch("futures_alerts.SYMBOLS", ["trx_usdt", "eth_usdt"]):
            changed = scan_for_entries(positions, state, "BEARISH", False, {})

        self.assertTrue(changed)
        self.assertIn("eth_usdt", positions)
        self.assertIn("trx_usdt", positions)
        send.assert_called_once()

if __name__ == "__main__":
    unittest.main()
