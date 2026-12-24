import unittest
from unittest.mock import patch

from mtf_six_indicator import monitor_positions


class SixIndicatorLifecycleTests(unittest.TestCase):
    def test_stop_loss_is_detected_on_closed_one_minute_bar_and_replied_to_entry(self):
        state = {
            "btc_usdt:LONG:1": {
                "symbol": "btc_usdt",
                "side": "LONG",
                "entry_reference": 100.0,
                "stop_loss": 95.0,
                "initial_stop_loss": 95.0,
                "tp1": 105.0,
                "tp2": 110.0,
                "message_id": 77,
                "closed_at_ms": 0,
                "last_checked_ms": 0,
                "status": "active",
                "tp1_hit": False,
            }
        }
        bars = [{"t": 60_000, "o": 97.0, "h": 98.0, "l": 94.0, "c": 94.5, "v": 10.0}]
        with patch("mtf_six_indicator.candles", return_value=bars), \
             patch("mtf_six_indicator.time.time", return_value=1000.0), \
             patch("mtf_six_indicator.telegram_call", return_value={"message_id": 88}) as send:
            events, errors = monitor_positions(state, "token", "chat")
        self.assertEqual(errors, [])
        self.assertEqual(send.call_args.args[1], "sendMessage")
        self.assertEqual(send.call_args.args[2]["reply_parameters"]["message_id"], 77)
        self.assertEqual(events[0]["event"], "SL")
        self.assertEqual(state["btc_usdt:LONG:1"]["outcome"], "SL")
        payload = send.call_args.args[2]
        self.assertEqual(payload["reply_parameters"]["message_id"], 77)
        self.assertEqual(candles_call.call_args.args[2], 1500)

    def test_monitor_gap_is_reported_and_position_is_not_advanced(self):
        state = {
            "eth_usdt:LONG:1": {
                "symbol": "eth_usdt", "side": "LONG", "entry_reference": 100.0,
                "stop_loss": 95.0, "initial_stop_loss": 95.0, "tp1": 105.0,
                "tp2": 110.0, "message_id": 91, "closed_at_ms": 0,
                "last_checked_ms": 60_000, "status": "active", "tp1_hit": False,
            }
        }
        # Oldest available bar is later than the next expected bar: the API window
        # has lost history that may contain an SL/TP touch.
        bars = [{"t": 180_000, "o": 100.0, "h": 101.0, "l": 99.0, "c": 100.0, "v": 1.0}]
        with patch("mtf_six_indicator.candles", return_value=bars) as candles_call, \\
             patch("mtf_six_indicator.time.time", return_value=1000.0), \\
             patch("mtf_six_indicator.telegram_call", return_value={"message_id": 92}) as send:
            events, errors = monitor_positions(state, "token", "chat")
        self.assertEqual(events, [])
        self.assertIn("monitor_history_gap", errors[0]["error"])
        self.assertEqual(state["eth_usdt:LONG:1"]["last_checked_ms"], 60_000)
        self.assertTrue(state["eth_usdt:LONG:1"]["monitor_gap_alerted"])
        self.assertEqual(candles_call.call_args.args[2], 1500)
        self.assertEqual(send.call_args.args[2]["reply_parameters"]["message_id"], 91)


if __name__ == "__main__":
    unittest.main()
