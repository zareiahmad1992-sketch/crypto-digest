import unittest
from unittest.mock import Mock, patch

import futures_alerts as engine


def make_setup():
    return {
        "symbol": "eth_usdt",
        "side": "LONG",
        "entry": 100.0,
        "sl": 98.0,
        "tp1": 102.4,
        "tp2": 105.0,
        "tp3": 108.0,
        "trigger_time": 900,
        "trigger_age_min": 1.0,
        "sizing": {
            "risk_usd": 2.0,
            "required_margin": 10.0,
            "safe_leverage": 10,
            "notional": 100.0,
            "risk_pct_equity": 1.0,
            "stop_pct": 2.0,
        },
        "features": {
            "rsi": 60.0,
            "vol_ratio": 1.8,
            "ext_atr": 0.2,
            "atr_pct": 1.0,
            "stop_pct": 2.0,
            "close_loc": 0.8,
            "btc_trend": "BULLISH",
            "sym_trend": "BULLISH",
            "bb_upper": 105.0,
            "bb_middle": 100.0,
            "bb_lower": 95.0,
            "macd_histogram": 0.2,
            "ichimoku_cloud": "above",
            "fib_382": 98.0,
            "fib_618": 96.0,
            "order_blocks": [],
            "coinglass": {},
            "tabdeal": {},
            "confluence_score": 88,
            "confirmation_count": 8,
            "available_confirmation_count": 9,
            "required_confirmation_count": 7,
            "gate_reasons": [],
        },
    }

def make_closed_candles(now, interval):
    step = engine.INTERVAL_MS[interval]
    return [
        {"time": now - step * (80 - i) - 1000, "open": 99.0, "high": 101.0,
         "low": 98.0, "close": 100.0, "volume": 200.0}
        for i in range(80)
    ]



def make_pending(status="pending", expiry=1_000_000):
    setup = make_setup()
    return {
        "signal_id": "T1000-1-ETH",
        "symbol": "eth_usdt",
        "trigger_time": setup["trigger_time"],
        "created_at_ms": 800,
        "expires_at_ms": expiry,
        "status": status,
        "setup": setup,
        "approval_notice_sent": False,
    }


class ManualApprovalKeyboardTests(unittest.TestCase):
    def test_approval_keyboard_contains_admin_callbacks_not_trade_urls(self):
        keyboard = engine.get_approval_keyboard("T1000-1-ETH")
        buttons = keyboard["inline_keyboard"][0]
        self.assertEqual(buttons[0]["callback_data"], "approve:T1000-1-ETH")
        self.assertEqual(buttons[1]["callback_data"], "reject:T1000-1-ETH")
        self.assertNotIn("url", buttons[0])
        self.assertNotIn("url", buttons[1])
        self.assertLessEqual(max(len(x["callback_data"].encode("utf-8")) for x in buttons), 64)

    def test_approval_request_clearly_states_no_position_exists_until_manual_fill(self):
        message = engine.format_approval_request(make_setup(), "T1000-1-ETH")
        self.assertIn("در انتظار تأیید مالک", message)
        self.assertIn("هنوز پوزیشنی ثبت نشده است", message)
        self.assertIn("/filled eth_usdt AVERAGE_FILL_PRICE", message)
        self.assertIn("\n", message)
        self.assertNotIn("\\n", message)


class TelegramChannelAdminAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.token = engine.BOT_TOKEN
        self.channel = engine.CHANNEL_ID
        self.capital = engine.CAPITAL_USD
        engine.BOT_TOKEN = "test-token"
        engine.CAPITAL_USD = 200.0
        engine.CHANNEL_ID = "-10012345"

    def tearDown(self):
        engine.BOT_TOKEN = self.token
        engine.CHANNEL_ID = self.channel
        engine.CAPITAL_USD = self.capital

    def test_unauthorized_user_cannot_approve_or_revalidate(self):
        state = {"telegram_update_offset": 0, "pending_approvals": {"T1000-1-ETH": make_pending()}}
        positions = {}
        update = {
            "update_id": 7,
            "callback_query": {
                "id": "callback-1",
                "from": {"id": 99},
                "message": {"chat": {"id": -10012345}},
                "data": "approve:T1000-1-ETH",
            },
        }
        with patch.object(engine, "telegram_get_updates", return_value=[update]), \
             patch.object(engine, "telegram_answer_callback") as answer, \
             patch.object(engine, "_telegram_user_is_channel_admin", return_value=False), \
             patch.object(engine, "revalidate_pending_approval") as revalidate:
            changed = engine.process_telegram_updates(
                state, positions, True, True, "BULLISH", now=1_000
            )
        self.assertTrue(changed)
        self.assertEqual(state["pending_approvals"]["T1000-1-ETH"]["status"], "pending")
        self.assertEqual(positions, {})
        revalidate.assert_not_called()
        answer.assert_called_once()
        self.assertEqual(state["telegram_update_offset"], 8)

    def test_admin_cannot_approve_from_wrong_chat(self):
        state = {"pending_approvals": {"T1000-1-ETH": make_pending()}}
        update = {
            "update_id": 8,
            "callback_query": {
                "id": "callback-2",
                "from": {"id": 42},
                "message": {"chat": {"id": -999}},
                "data": "approve:T1000-1-ETH",
            },
        }
        with patch.object(engine, "telegram_get_updates", return_value=[update]), \
             patch.object(engine, "telegram_answer_callback") as answer, \
             patch.object(engine, "_telegram_user_is_channel_admin", return_value=False), \
             patch.object(engine, "revalidate_pending_approval") as revalidate:
            engine.process_telegram_updates(state, {}, True, True, "BULLISH", now=1_000)
        self.assertEqual(state["pending_approvals"]["T1000-1-ETH"]["status"], "pending")
        revalidate.assert_not_called()
        answer.assert_called_once()

    def test_channel_admin_approval_revalidates_candidate_and_does_not_create_position(self):
        pending = make_pending()
        state = {"telegram_update_offset": 0, "pending_approvals": {"T1000-1-ETH": pending}}
        positions = {}
        update = {
            "update_id": 10,
            "callback_query": {
                "id": "callback-3",
                "from": {"id": 42},
                "message": {"chat": {"id": -10012345}},
                "data": "approve:T1000-1-ETH",
            },
        }
        with patch.object(engine, "telegram_get_updates", return_value=[update]), \
             patch.object(engine, "telegram_answer_callback") as answer, \
             patch.object(engine, "_telegram_user_is_channel_admin", return_value=True), \
             patch.object(engine, "revalidate_pending_approval", return_value=(make_setup(), None)) as revalidate, \
             patch.object(engine, "tg_send", return_value=True) as send:
            changed = engine.process_telegram_updates(
                state, positions, True, True, "BULLISH", now=1_000
            )
        self.assertTrue(changed)
        self.assertEqual(pending["status"], "approved")
        self.assertEqual(pending["approved_at_ms"], 1_000)
        self.assertLessEqual(pending["expires_at_ms"], 301_000)
        self.assertTrue(pending["approval_notice_sent"])
        self.assertEqual(positions, {})
        revalidate.assert_called_once()
        answer.assert_called_once()
        send.assert_called_once()
        self.assertIn("ورود دستی", send.call_args.args[0])

    def test_approval_is_refused_while_entry_risk_gate_is_closed(self):
        pending = make_pending()
        state = {"pending_approvals": {"T1000-1-ETH": pending}}
        update = {
            "update_id": 11,
            "callback_query": {
                "id": "callback-4",
                "from": {"id": 42},
                "message": {"chat": {"id": -10012345}},
                "data": "approve:T1000-1-ETH",
            },
        }
        with patch.object(engine, "telegram_get_updates", return_value=[update]), \
             patch.object(engine, "telegram_answer_callback") as answer, \
             patch.object(engine, "_telegram_user_is_channel_admin", return_value=False), \
             patch.object(engine, "revalidate_pending_approval") as revalidate:
            engine.process_telegram_updates(state, {}, True, False, "BULLISH", now=1_000)
        self.assertEqual(pending["status"], "pending")
        revalidate.assert_not_called()
        answer.assert_called_once()

    def test_channel_admin_can_reject_pending_candidate_without_creating_position(self):
        pending = make_pending()
        state = {"pending_approvals": {"T1000-1-ETH": pending}}
        positions = {}
        update = {
            "update_id": 12,
            "callback_query": {
                "id": "callback-5",
                "from": {"id": 42},
                "message": {"chat": {"id": -10012345}},
                "data": "reject:T1000-1-ETH",
            },
        }
        with patch.object(engine, "telegram_get_updates", return_value=[update]), \
             patch.object(engine, "telegram_answer_callback"), \
             patch.object(engine, "_telegram_user_is_channel_admin", return_value=True), \
             patch.object(engine, "tg_send", return_value=True):
            engine.process_telegram_updates(state, positions, True, True, "BULLISH", now=1_000)
        self.assertEqual(pending["status"], "rejected")
        self.assertEqual(positions, {})

    def test_myid_is_not_an_authorization_or_setup_command(self):
        state = {"telegram_update_offset": 0}
        update = {
            "update_id": 14,
            "message": {
                "chat": {"id": 42},
                "from": {"id": 42},
                "text": "/myid",
            },
        }
        with patch.object(engine, "telegram_get_updates", return_value=[update]), \
             patch.object(engine, "tg_send") as send, \
             patch.object(engine, "_telegram_user_is_channel_admin") as auth:
            engine.process_telegram_updates(state, {}, True, False, "NEUTRAL", now=1_000)
        send.assert_not_called()
        auth.assert_not_called()


class ManualFillTrackingTests(unittest.TestCase):
    def setUp(self):
        self.capital = engine.CAPITAL_USD
        self.token = engine.BOT_TOKEN
        self.channel = engine.CHANNEL_ID
        engine.CAPITAL_USD = 200.0
        engine.BOT_TOKEN = "test-token"
        engine.CHANNEL_ID = "-10012345"

    def tearDown(self):
        engine.CAPITAL_USD = self.capital
        engine.BOT_TOKEN = self.token
        engine.CHANNEL_ID = self.channel

    def test_valid_admin_reported_fill_creates_monitored_but_unverified_position(self):
        pending = make_pending(status="approved", expiry=10_000)
        state = {
            "pending_approvals": {"T1000-1-ETH": pending},
            "telegram_update_offset": 0,
        }
        positions = {}
        update = {
            "update_id": 20,
            "message": {
                "chat": {"id": 42},
                "from": {"id": 42},
                "text": "/filled ETH/USDT 100.10",
            },
        }
        sizing = {
            "risk_usd": 1.0,
            "required_margin": 10.0,
            "safe_leverage": 5,
            "notional": 50.0,
        }
        with patch.object(engine, "telegram_get_updates", return_value=[update]), \
             patch.object(engine, "telegram_answer_callback"), \
             patch.object(engine, "_telegram_user_is_channel_admin", return_value=True), \
             patch.object(engine, "tg_send", return_value=True) as send, \
             patch.object(engine, "entry_capacity", return_value={"entry_slots": 1}), \
             patch.object(engine, "compute_position_size", return_value=sizing), \
             patch.object(engine, "normalize_position", side_effect=lambda _symbol, record: dict(record)):
            changed = engine.process_telegram_updates(
                state, positions, True, True, "BULLISH", now=1_000
            )
        self.assertTrue(changed)
        self.assertIn("eth_usdt", positions)
        self.assertEqual(positions["eth_usdt"]["entry"], 100.10)
        self.assertEqual(positions["eth_usdt"]["entry_source"], "manual_user_reported")
        self.assertFalse(positions["eth_usdt"]["exchange_fill_verified"])
        self.assertEqual(positions["eth_usdt"]["approval_signal_id"], "T1000-1-ETH")
        self.assertEqual(pending["status"], "entered")
        self.assertEqual(pending["reported_fill_price"], 100.10)
        send.assert_called_once()
        self.assertEqual(send.call_args.kwargs["chat_id"], 42)

    def test_fill_report_is_rejected_when_entry_gate_is_paused(self):
        pending = make_pending(status="approved", expiry=10_000)
        state = {"pending_approvals": {"T1000-1-ETH": pending}}
        positions = {}
        update = {
            "update_id": 21,
            "message": {
                "chat": {"id": 42},
                "from": {"id": 42},
                "text": "/filled ETH/USDT 100.10",
            },
        }
        with patch.object(engine, "telegram_get_updates", return_value=[update]), \
             patch.object(engine, "_telegram_user_is_channel_admin", return_value=True), \
             patch.object(engine, "tg_send", return_value=True) as send, \
             patch.object(engine, "entry_capacity") as capacity:
            engine.process_telegram_updates(state, positions, True, False, "BULLISH", now=1_000)
        self.assertEqual(positions, {})
        self.assertEqual(pending["status"], "approved")
        capacity.assert_not_called()
        self.assertTrue(any("قفل ریسک جدید" in call.args[0] for call in send.call_args_list))

    def test_fill_farther_than_0_25r_from_reference_is_rejected(self):
        pending = make_pending(status="approved", expiry=10_000)
        positions = {}
        state = {"pending_approvals": {"T1000-1-ETH": pending}}
        with patch.object(engine, "entry_capacity", return_value={"entry_slots": 1}), \
             patch.object(engine, "compute_position_size") as sizing, \
             patch.object(engine, "normalize_position") as normalize:
            ok, reason = engine._approved_fill_position(
                "T1000-1-ETH", pending, positions, state, 100.60, 1_000
            )
        self.assertFalse(ok)
        self.assertEqual(reason, "fill_deviation_exceeds_0_25R")
        self.assertEqual(positions, {})
        sizing.assert_not_called()
        normalize.assert_not_called()

    def test_fill_report_with_expired_approval_is_rejected(self):
        pending = make_pending(status="approved", expiry=999)
        positions = {}
        state = {"pending_approvals": {"T1000-1-ETH": pending}}
        ok, reason = engine._approved_fill_position(
            "T1000-1-ETH", pending, positions, state, 100.10, 1_000
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "approval_expired")
        self.assertEqual(pending["status"], "expired")
        self.assertEqual(positions, {})


class PrivateTelegramReplyTests(unittest.TestCase):
    def test_tg_send_supports_private_destination_chat(self):
        token, channel = engine.BOT_TOKEN, engine.CHANNEL_ID
        engine.BOT_TOKEN = "test-token"
        engine.CHANNEL_ID = "-10012345"
        response = Mock(status_code=200)
        response.json.return_value = {"ok": True, "result": {"message_id": 77}}
        try:
            with patch.dict("os.environ", {"TELEGRAM_SEND_ENABLED": "1"}), \
                 patch.object(engine.SESSION, "post", return_value=response) as post, \
                 patch.object(engine.time, "sleep"):
                self.assertTrue(engine.tg_send("private response", chat_id=42))
            payload = post.call_args.kwargs["json"]
            self.assertEqual(payload["chat_id"], "42")
        finally:
            engine.BOT_TOKEN, engine.CHANNEL_ID = token, channel




class TelegramPollingReadinessTests(unittest.TestCase):
    def setUp(self):
        self.token = engine.BOT_TOKEN
        self.channel = engine.CHANNEL_ID
        self.capital = engine.CAPITAL_USD
        engine.BOT_TOKEN = "test-token"
        engine.CHANNEL_ID = "-10012345"
        engine.CAPITAL_USD = 200.0

    def tearDown(self):
        engine.BOT_TOKEN = self.token
        engine.CHANNEL_ID = self.channel
        engine.CAPITAL_USD = self.capital

    def test_failed_update_poll_marks_approval_worker_unready(self):
        state = {"telegram_update_offset": 0, "telegram_updates_ready": True}
        with patch.object(engine, "telegram_get_updates", return_value=None):
            changed = engine.process_telegram_updates(
                state, {}, True, False, "BULLISH", now=1_000
            )
        self.assertTrue(changed)
        self.assertFalse(state["telegram_updates_ready"])

    def test_successful_empty_poll_marks_approval_worker_ready(self):
        state = {"telegram_update_offset": 0, "telegram_updates_ready": False}
        with patch.object(engine, "telegram_get_updates", return_value=[]):
            changed = engine.process_telegram_updates(
                state, {}, True, False, "BULLISH", now=1_000
            )
        self.assertTrue(changed)
        self.assertTrue(state["telegram_updates_ready"])

    def test_scanner_creates_manual_approval_card_without_extra_secret(self):
        state = {
            "counter": 0, "cooldowns": {}, "last_signal": {},
            "last_watch_alert": {}, "pending_approvals": {},
            "telegram_updates_ready": True, "outbox": [],
        }
        now = 1_796_774_500_000
        setup = make_setup()
        setup["trigger_time"] = now - 100_000
        with (
            patch.object(engine, "now_ms", return_value=now),
            patch.object(engine, "get_liquid_symbols", return_value=["eth_usdt"]),
            patch.object(engine, "get_klines", side_effect=lambda sym, interval, limit: make_closed_candles(now, interval)),
            patch.object(engine, "closed_only", side_effect=lambda rows, interval, now=None: rows),
            patch.object(engine, "trend_from_closed_1h", return_value="BULLISH"),
            patch.object(engine, "evaluate_setup", return_value=(setup, "ok")),
            patch.object(engine, "append_signal_archive"),
            patch.object(engine, "tg_send", return_value=True) as send,
        ):
            changed = engine.scan_for_entries({}, state, "BULLISH", True, {})
        self.assertTrue(changed)
        self.assertIn(f"T{now}-1-ETH", state["pending_approvals"])
        self.assertEqual(state["pending_approvals"][f"T{now}-1-ETH"]["status"], "pending")
        self.assertTrue(send.called)
        self.assertIn("در انتظار تأیید مالک", send.call_args.args[0])


    def test_scanner_suppresses_approval_card_until_polling_is_healthy(self):
        state = {
            "counter": 0,
            "cooldowns": {},
            "last_signal": {},
            "last_watch_alert": {},
            "pending_approvals": {},
            "telegram_updates_ready": False,
            "outbox": [],
        }
        now = 1_796_774_500_000
        setup = make_setup()
        setup["trigger_time"] = now - 100_000
        with (
            patch.object(engine, "now_ms", return_value=now),
            patch.object(engine, "get_liquid_symbols", return_value=["eth_usdt"]),
            patch.object(engine, "get_klines", side_effect=lambda sym, interval, limit: make_closed_candles(now, interval)),
            patch.object(engine, "closed_only", side_effect=lambda rows, interval, now=None: rows),
            patch.object(engine, "trend_from_closed_1h", return_value="BULLISH"),
            patch.object(engine, "evaluate_setup", return_value=(setup, "ok")),
            patch.object(engine, "append_signal_archive"),
            patch.object(engine, "tg_send", return_value=True) as send,
        ):
            changed = engine.scan_for_entries({}, state, "BULLISH", True, {})
        self.assertTrue(changed)  # Watch is independent of approval polling readiness.
        self.assertEqual(state["pending_approvals"], {})
        send.assert_called_once()
        self.assertIn("هشدار رصد", send.call_args.args[0])


class PrivateFillCommandSecurityTests(unittest.TestCase):
    def setUp(self):
        self.token = engine.BOT_TOKEN
        self.channel = engine.CHANNEL_ID
        engine.BOT_TOKEN = "test-token"
        engine.CHANNEL_ID = "-10012345"

    def tearDown(self):
        engine.BOT_TOKEN = self.token
        engine.CHANNEL_ID = self.channel

    def test_admin_fill_report_in_signal_channel_is_ignored(self):
        pending = make_pending(status="approved", expiry=10_000)
        pending["approval_notice_sent"] = True  # isolate /filled handling from the earlier approval notice
        state = {
            "pending_approvals": {"T1000-1-ETH": pending},
            "telegram_update_offset": 0,
        }
        positions = {}
        update = {
            "update_id": 31,
            "message": {
                "chat": {"id": -10012345},
                "from": {"id": 42},
                "text": "/filled ETH/USDT 100.10",
            },
        }
        with (
            patch.object(engine, "telegram_get_updates", return_value=[update]),
            patch.object(engine, "_approved_fill_position") as create_position,
            patch.object(engine, "tg_send", return_value=True) as send,
        ):
            changed = engine.process_telegram_updates(
                state, positions, True, True, "BULLISH", now=1_000
            )
        self.assertTrue(changed)  # update offset and polling readiness are persisted
        self.assertEqual(positions, {})
        self.assertEqual(pending["status"], "approved")
        create_position.assert_not_called()
        send.assert_called_once()
        self.assertIn("گفت\u200cوگوی خصوصی", send.call_args.args[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
