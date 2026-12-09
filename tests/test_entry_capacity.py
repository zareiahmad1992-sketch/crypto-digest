import unittest
from unittest.mock import patch

import futures_alerts as engine


def candidate(symbol="eth_usdt", score=88, confirmations=8, trigger=1_796_774_400_000):
    return {
        "symbol": symbol,
        "side": "LONG",
        "entry": 100.0,
        "sl": 98.0,
        "tp1": 102.4,
        "tp2": 105.0,
        "tp3": 108.0,
        "trigger_time": trigger,
        "trigger_age_min": 1.0,
        "features": {
            "confluence_score": score,
            "confirmation_count": confirmations,
            "available_confirmation_count": 9,
            "required_confirmation_count": 7,
            "vol_ratio": 1.8,
            "stop_pct": 2.0,
            "gate_reasons": [],
        },
        "sizing": {
            "risk_usd": 2.0,
            "required_margin": 10.0,
            "safe_leverage": 10,
            "notional": 100.0,
            "risk_pct_equity": 1.0,
        },
    }


class EntryCapacityTests(unittest.TestCase):
    def position(self, stage="OPEN", closed=False):
        return {"stage": stage, "closed": closed}

    def test_tp1_and_tp2_positions_remain_tracked_but_release_full_risk_slots(self):
        capacity = engine.entry_capacity({
            "btc_usdt": self.position("OPEN"),
            "eth_usdt": self.position("TP1_HIT"),
            "sol_usdt": self.position("TP2_HIT"),
        })
        self.assertEqual(capacity["total_open"], 3)
        self.assertEqual(capacity["full_risk"], 1)
        self.assertEqual(capacity["entry_slots"], 1)

    def test_two_full_risk_positions_block_new_entries(self):
        capacity = engine.entry_capacity({
            "btc_usdt": self.position("OPEN"),
            "eth_usdt": self.position("OPEN"),
        })
        self.assertEqual(capacity["free_full_risk_slots"], 0)
        self.assertEqual(capacity["entry_slots"], 0)

    def test_total_tracked_position_cap_is_independent_of_full_risk_cap(self):
        positions = {f"coin{i}_usdt": self.position("TP1_HIT") for i in range(engine.MAX_OPEN_POSITIONS)}
        capacity = engine.entry_capacity(positions)
        self.assertEqual(capacity["free_position_slots"], 0)
        self.assertEqual(capacity["entry_slots"], 0)

    def test_closed_positions_consume_neither_capacity_limit(self):
        capacity = engine.entry_capacity({"btc_usdt": self.position("OPEN", closed=True)})
        self.assertEqual(capacity["total_open"], 0)
        self.assertEqual(capacity["full_risk"], 0)
        self.assertEqual(engine.available_entry_slots({"btc_usdt": self.position("OPEN", closed=True)}), 1)

    def test_entry_capacity_is_never_negative_over_1000_portfolios(self):
        import random
        rng = random.Random(20261209)
        stages = ["OPEN", "TP1_HIT", "TP2_HIT"]
        for _ in range(1000):
            positions = {
                f"coin{i}_usdt": self.position(rng.choice(stages), closed=(rng.random() < 0.1))
                for i in range(rng.randrange(0, 20))
            }
            slots = engine.available_entry_slots(positions)
            self.assertGreaterEqual(slots, 0)
            self.assertLessEqual(slots, engine.MAX_NEW_PER_RUN)
            capacity = engine.entry_capacity(positions)
            if capacity["total_open"] >= engine.MAX_OPEN_POSITIONS:
                self.assertEqual(slots, 0)
            else:
                self.assertLessEqual(capacity["total_open"] + slots, engine.MAX_OPEN_POSITIONS)
            if capacity["full_risk"] >= engine.MAX_FULL_RISK_POSITIONS:
                self.assertEqual(slots, 0)
            else:
                self.assertLessEqual(capacity["full_risk"] + slots, engine.MAX_FULL_RISK_POSITIONS)


class CandidateScanCapacityTests(unittest.TestCase):
    def _scan(self, positions, setup, *, allow_entries=True, daily_locked=False):
        state = {"counter": 0, "cooldowns": {}, "last_signal": {}, "last_watch_alert": {}, "outbox": []}
        with (
            patch.object(engine, "now_ms", return_value=1_796_774_500_000),
            patch.object(engine, "get_liquid_symbols", return_value=["eth_usdt"]),
            patch.object(engine, "get_klines", side_effect=lambda sym, interval, limit: [
                {"time": 1_796_774_500_000 - engine.INTERVAL_MS[interval] * (80 - i) - 1000,
                 "open": 99.0, "high": 101.0, "low": 98.0, "close": 100.0, "volume": 200.0}
                for i in range(80)
            ]),
            patch.object(engine, "closed_only", side_effect=lambda rows, interval, now=None: rows),
            patch.object(engine, "trend_from_closed_1h", return_value="BULLISH"),
            patch.object(engine, "evaluate_setup", return_value=(setup, "ok")),
            patch.object(engine, "append_signal_archive") as archive,
            patch.object(engine, "tg_send", return_value=True) as send,
            patch.object(engine, "format_entry_signal", return_value="entry"),
            patch.object(engine, "get_xt_trade_button", return_value={}),
        ):
            changed = engine.scan_for_entries(
                positions, state, "BULLISH", True, {},
                daily_locked=daily_locked,
                allow_entries=allow_entries,
                pause_reason="test pause",
                watch_alerts_enabled=False,
            )
        return changed, state, archive, send

    def test_paused_entry_gate_still_archives_but_never_sends_entry(self):
        positions = {}
        changed, state, archive, send = self._scan(
            positions, candidate(), allow_entries=False
        )
        archive.assert_called_once()
        send.assert_called_once()
        self.assertIn("هنوز هیچ ورودی", send.call_args.args[0])
        self.assertEqual(positions, {})
        self.assertEqual(state["counter"], 0)
        self.assertTrue(changed)
        self.assertEqual(state["last_watch_alert"]["eth_usdt"], str(candidate()["trigger_time"]))
        self.assertEqual(state.get("pending_approvals"), {})

    def test_capacity_pause_archives_candidate_and_does_not_send_signal(self):
        positions = {
            "btc_usdt": self.position("OPEN"),
            "sol_usdt": self.position("OPEN"),
        }
        changed, state, archive, send = self._scan(
            positions, candidate(), allow_entries=True
        )
        archive.assert_called_once()
        send.assert_called_once()
        self.assertIn("هنوز هیچ ورودی", send.call_args.args[0])
        self.assertEqual(state["counter"], 0)
        self.assertTrue(changed)
        self.assertEqual(state["last_watch_alert"]["eth_usdt"], str(candidate()["trigger_time"]))
        self.assertEqual(state.get("pending_approvals"), {})

    def test_tp1_position_does_not_block_a_new_symbol_approval_request(self):
        positions = {"btc_usdt": self.position("TP1_HIT")}
        state = {
            "counter": 0,
            "cooldowns": {},
            "last_signal": {},
            "last_watch_alert": {},
            "pending_approvals": {},
            "telegram_updates_ready": True,
            "outbox": [],
        }
        old_token, old_channel = engine.BOT_TOKEN, engine.CHANNEL_ID
        engine.BOT_TOKEN, engine.CHANNEL_ID = "test-token", "-10012345"
        try:
            with (
                patch.object(engine, "now_ms", return_value=1_796_774_500_000),
                patch.object(engine, "get_liquid_symbols", return_value=["btc_usdt", "eth_usdt"]),
                patch.object(engine, "get_klines", side_effect=lambda sym, interval, limit: [
                    {"time": 1_796_774_500_000 - engine.INTERVAL_MS[interval] * (80 - i) - 1000,
                     "open": 99.0, "high": 101.0, "low": 98.0, "close": 100.0, "volume": 200.0}
                    for i in range(80)
                ]),
                patch.object(engine, "closed_only", side_effect=lambda rows, interval, now=None: rows),
            patch.object(engine, "trend_from_closed_1h", return_value="BULLISH"),
                patch.object(engine, "evaluate_setup", return_value=(candidate(), "ok")),
                patch.object(engine, "append_signal_archive"),
                patch.object(engine, "tg_send", return_value=True) as send,
                patch.object(engine, "format_approval_request", return_value="approval request") as approval_text,
            ):
                changed = engine.scan_for_entries(positions, state, "BULLISH", True, {})
        finally:
            engine.BOT_TOKEN, engine.CHANNEL_ID = old_token, old_channel

        self.assertTrue(changed)
        self.assertIn("btc_usdt", positions)
        self.assertNotIn("eth_usdt", positions)
        self.assertEqual(len(state["pending_approvals"]), 1)
        pending = next(iter(state["pending_approvals"].values()))
        self.assertEqual(pending["symbol"], "eth_usdt")
        self.assertEqual(pending["status"], "pending")
        approval_text.assert_called_once()
        self.assertEqual(send.call_count, 1)  # approval card is sent immediately; no delayed second message
        self.assertEqual(send.call_args.args[0], "approval request")
        self.assertEqual(
            send.call_args.kwargs["reply_markup"]["inline_keyboard"][0][0]["callback_data"].split(":")[0],
            "approve",
        )


    def test_approval_card_is_sent_before_a_slow_symbol_finishes(self):
        import threading
        import time

        slow_done = threading.Event()
        sent_before_slow_done = []
        state = {
            "counter": 0, "cooldowns": {}, "last_signal": {},
            "last_watch_alert": {}, "pending_approvals": {},
            "telegram_updates_ready": True, "outbox": [],
        }
        old_token, old_channel = engine.BOT_TOKEN, engine.CHANNEL_ID
        engine.BOT_TOKEN, engine.CHANNEL_ID = "test-token", "-10012345"

        def fake_klines(symbol, interval, limit):
            if symbol == "sol_usdt" and interval == "1h":
                time.sleep(0.5)
                slow_done.set()
            return [{"time": 1, "open": 99, "high": 101, "low": 98, "close": 100, "volume": 200}] * 80

        def fake_setup(symbol, *args, **kwargs):
            return (candidate(symbol=symbol), "ok") if symbol == "eth_usdt" else (None, "no_pattern")

        try:
            with (
                patch.object(engine, "now_ms", return_value=1_796_774_500_000),
                patch.object(engine, "get_liquid_symbols", return_value=["eth_usdt", "sol_usdt"]),
                patch.object(engine, "get_klines", side_effect=fake_klines),
                patch.object(engine, "closed_only", side_effect=lambda rows, interval, now=None: rows),
                patch.object(engine, "validate_closed_candles", return_value=(True, "ok")),
                patch.object(engine, "trend_from_closed_1h", return_value="BULLISH"),
                patch.object(engine, "evaluate_setup", side_effect=fake_setup),
                patch.object(engine, "is_high_quality_signal", return_value=True),
                patch.object(engine, "correlated_with_open_positions", return_value=(False, None)),
                patch.object(engine, "append_signal_archive"),
                patch.object(engine, "format_approval_request", return_value="approval"),
                patch.object(engine, "get_approval_keyboard", return_value={}),
                patch.object(engine, "tg_send", side_effect=lambda *args, **kwargs: sent_before_slow_done.append(not slow_done.is_set()) or True),
            ):
                changed = engine.scan_for_entries({}, state, "BULLISH", True, {})
        finally:
            engine.BOT_TOKEN, engine.CHANNEL_ID = old_token, old_channel

        self.assertTrue(changed)
        self.assertEqual(sent_before_slow_done, [True])
        self.assertEqual(len(state["pending_approvals"]), 1)
        self.assertIn("eth_usdt", state["last_signal"])

    def position(self, stage="OPEN"):
        return {"stage": stage, "closed": False}




class ManualApprovalReservationTests(unittest.TestCase):
    def test_approved_manual_intent_reserves_both_position_and_full_risk_capacity(self):
        positions = {"btc_usdt": {"stage": "OPEN", "closed": False}}
        pending = {
            "signal-2": {
                "symbol": "eth_usdt",
                "status": "approved",
                "expires_at_ms": 20_000,
            }
        }
        with patch.object(engine, "now_ms", return_value=10_000):
            capacity = engine.entry_capacity(positions, pending)
        self.assertEqual(capacity["total_open"], 2)
        self.assertEqual(capacity["full_risk"], 2)
        self.assertEqual(capacity["pending_reservations"], 1)
        self.assertEqual(capacity["entry_slots"], 0)

    def test_expired_or_unapproved_intents_do_not_reserve_capacity(self):
        positions = {}
        pending = {
            "pending": {"symbol": "eth_usdt", "status": "pending", "expires_at_ms": 20_000},
            "expired": {"symbol": "sol_usdt", "status": "approved", "expires_at_ms": 9_999},
        }
        with patch.object(engine, "now_ms", return_value=10_000):
            capacity = engine.entry_capacity(positions, pending)
        self.assertEqual(capacity["pending_reservations"], 0)
        self.assertEqual(capacity["entry_slots"], engine.MAX_NEW_PER_RUN)


if __name__ == "__main__":
    unittest.main()
