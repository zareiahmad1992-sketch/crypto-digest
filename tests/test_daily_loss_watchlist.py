import unittest
from unittest.mock import patch

import futures_alerts as engine

from test_entry_capacity import candidate


class ExceptionalWatchAlertTests(unittest.TestCase):
    def test_exceptional_threshold_requires_both_score_and_confirmation_minimums(self):
        self.assertTrue(engine.is_exceptional_candidate(candidate(score=80, confirmations=6)))
        self.assertFalse(engine.is_exceptional_candidate(candidate(score=79, confirmations=9)))
        self.assertFalse(engine.is_exceptional_candidate(candidate(score=95, confirmations=5)))
        self.assertFalse(engine.is_exceptional_candidate(candidate(score="invalid", confirmations=8)))

    def test_watch_message_is_explicitly_not_an_entry_or_order(self):
        message = engine.format_watch_candidate(candidate(), "daily loss limit (-3.1R)")
        self.assertIn("هشدار رصد", message)
        self.assertIn("هنوز هیچ ورودی انجام نشده است", message)
        self.assertIn("سفارش", message)
        self.assertIn("daily loss limit", message)
        self.assertIn("ETH/USDT", message)

    def _run_daily_lock(self, *, state=None, setup=None, can_persist=True, watch=True):
        positions = {}
        state = state or {"counter": 0, "cooldowns": {}, "last_signal": {}, "last_watch_alert": {}, "outbox": []}
        setup = setup or candidate()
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
            patch.object(engine, "format_entry_signal") as entry_format,
            patch.object(engine, "get_xt_trade_button") as button,
        ):
            changed = engine.scan_for_entries(
                positions, state, "BULLISH", can_persist, {},
                daily_locked=True,
                allow_entries=False,
                pause_reason="daily loss limit (-3.1R)",
                watch_alerts_enabled=watch,
            )
        return positions, state, changed, archive, send, entry_format, button

    def test_daily_lock_sends_one_watch_only_alert_without_opening_or_entry_button(self):
        positions, state, changed, archive, send, entry_format, button = self._run_daily_lock()
        archive.assert_called_once()
        send.assert_called_once()
        self.assertIn("هنوز هیچ ورودی انجام نشده است", send.call_args.args[0])
        self.assertEqual(len(send.call_args.args), 1)  # no inline entry button / reply markup
        entry_format.assert_not_called()
        button.assert_not_called()
        self.assertEqual(positions, {})
        self.assertEqual(state["counter"], 0)
        self.assertEqual(state["last_signal"], {})
        self.assertEqual(state["last_watch_alert"]["eth_usdt"], str(candidate()["trigger_time"]))
        self.assertTrue(changed)

    def test_same_trigger_is_not_alerted_twice(self):
        setup = candidate()
        state = {
            "counter": 0, "cooldowns": {}, "last_signal": {},
            "last_watch_alert": {"eth_usdt": str(setup["trigger_time"])}, "outbox": [],
        }
        positions, state, changed, archive, send, _, _ = self._run_daily_lock(state=state, setup=setup)
        archive.assert_called_once()
        send.assert_not_called()
        self.assertFalse(changed)

    def test_failed_telegram_delivery_is_not_marked_as_sent(self):
        positions = {}
        state = {"counter": 0, "cooldowns": {}, "last_signal": {}, "last_watch_alert": {}, "outbox": []}
        setup = candidate()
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
            patch.object(engine, "append_signal_archive"),
            patch.object(engine, "tg_send", return_value=False) as send,
        ):
            engine.scan_for_entries(
                positions, state, "BULLISH", True, {},
                daily_locked=True, allow_entries=False,
                pause_reason="daily lock", watch_alerts_enabled=True,
            )
        self.assertEqual(send.call_count, 2)  # immediate attempt + same-cycle retry
        self.assertEqual(state["last_watch_alert"], {})
        self.assertEqual(positions, {})

    def test_news_or_other_hard_pause_does_not_send_daily_lock_watch_alert(self):
        _, _, _, archive, send, entry_format, button = self._run_daily_lock(watch=False)
        archive.assert_called_once()
        send.assert_called_once()
        self.assertIn("هشدار رصد", send.call_args.args[0])
        entry_format.assert_not_called()
        button.assert_not_called()

    def test_unpersistable_state_suppresses_watch_alert_and_archive(self):
        _, state, changed, archive, send, _, _ = self._run_daily_lock(can_persist=False)
        archive.assert_not_called()
        send.assert_not_called()
        self.assertFalse(changed)
        self.assertEqual(state["last_watch_alert"], {})


if __name__ == "__main__":
    unittest.main()
