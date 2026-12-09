import unittest
from unittest.mock import Mock, patch

import futures_alerts


class TelegramDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.token = futures_alerts.BOT_TOKEN
        self.chat = futures_alerts.CHANNEL_ID
        futures_alerts.BOT_TOKEN = "test-token"
        futures_alerts.CHANNEL_ID = "test-chat"

    def tearDown(self):
        futures_alerts.BOT_TOKEN = self.token
        futures_alerts.CHANNEL_ID = self.chat

    @patch.object(futures_alerts.time, "sleep")
    def test_http_200_requires_telegram_ok_true_and_logs_success(self, _sleep):
        response = Mock(status_code=200)
        response.json.return_value = {"ok": True, "result": {"message_id": 42}}
        with patch.dict("os.environ", {"TELEGRAM_SEND_ENABLED": "1"}), \
             patch.object(futures_alerts.SESSION, "post", return_value=response), \
             patch("builtins.print") as output:
            self.assertTrue(futures_alerts.tg_send("test"))
        self.assertTrue(any("[TG-SUCCESS] HTTP=200 message_id=42" in str(c) for c in output.call_args_list))

    def test_default_mode_is_display_only_and_does_not_call_telegram(self):
        with patch.dict("os.environ", {"TELEGRAM_SEND_ENABLED": "0"}), \
             patch.object(futures_alerts.SESSION, "post") as post, \
             patch("builtins.print") as output:
            self.assertFalse(futures_alerts.tg_send("preview only"))
        post.assert_not_called()
        self.assertTrue(any("[TG-SUPPRESSED]" in str(c) for c in output.call_args_list))

    def test_status_report_is_displayed_but_not_sent_in_display_only_mode(self):
        with patch.dict("os.environ", {"TELEGRAM_SEND_ENABLED": "0"}), \
             patch.object(futures_alerts.SESSION, "post") as post, \
             patch("builtins.print") as output:
            self.assertTrue(futures_alerts.display_status_report("📡 open positions"))
        post.assert_not_called()
        self.assertTrue(any("[TG-STATUS-DISPLAY-ONLY] 📡 open positions" in str(c) for c in output.call_args_list))

    def test_status_report_uses_telegram_only_when_explicitly_enabled(self):
        with patch.dict("os.environ", {"TELEGRAM_SEND_ENABLED": "1"}), \
             patch.object(futures_alerts, "tg_send", return_value=True) as send:
            self.assertTrue(futures_alerts.display_status_report("report"))
        send.assert_called_once_with("report")

    def test_legacy_notifications_are_hidden_and_not_queued_in_display_only_mode(self):
        state = {"outbox": ["stale notification"]}
        with patch.dict("os.environ", {"TELEGRAM_SEND_ENABLED": "0"}), \
             patch.object(futures_alerts, "tg_send") as send, \
             patch("builtins.print") as output:
            futures_alerts.notify("legacy TP message", state)
        send.assert_not_called()
        self.assertEqual(state["outbox"], ["stale notification"])
        self.assertTrue(any("[TG-SUPPRESSED]" in str(c) for c in output.call_args_list))

    def test_display_only_mode_discards_stale_outbox(self):
        state = {"outbox": ["old entry", "old exit"]}
        with patch.dict("os.environ", {"TELEGRAM_SEND_ENABLED": "0"}), \
             patch.object(futures_alerts, "tg_send") as send:
            futures_alerts.flush_outbox(state)
        send.assert_not_called()
        self.assertEqual(state["outbox"], [])

    def test_callback_answer_is_blocked_in_display_only_mode(self):
        with patch.dict("os.environ", {"TELEGRAM_SEND_ENABLED": "0"}), \
             patch.object(futures_alerts.SESSION, "post") as post:
            self.assertFalse(futures_alerts.telegram_answer_callback("callback", "ack"))
        post.assert_not_called()

    @patch.object(futures_alerts.time, "sleep")
    def test_http_200_with_ok_false_is_not_reported_as_delivered(self, _sleep):
        response = Mock(status_code=200)
        response.json.return_value = {"ok": False, "description": "rejected"}
        with patch.object(futures_alerts.SESSION, "post", return_value=response), \
             patch("builtins.print"):
            self.assertFalse(futures_alerts.tg_send("test", retries=1))

    @patch.object(futures_alerts.time, "sleep")
    def test_exception_log_does_not_expose_exception_text(self, _sleep):
        with patch.dict("os.environ", {"TELEGRAM_SEND_ENABLED": "1"}), \
             patch.object(futures_alerts.SESSION, "post", side_effect=RuntimeError("secret-bearing URL")), \
             patch("builtins.print") as output:
            self.assertFalse(futures_alerts.tg_send("test", retries=1))
        rendered = " ".join(str(c) for c in output.call_args_list)
        self.assertNotIn("secret-bearing URL", rendered)
        self.assertIn("RuntimeError", rendered)


if __name__ == "__main__":
    unittest.main()
