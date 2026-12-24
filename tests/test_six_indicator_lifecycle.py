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
        self.assertEqual(events[0]["event"], "SL")
        self.assertEqual(state["btc_usdt:LONG:1"]["outcome"], "SL")
        payload = send.call_args.args[2]
        self.assertEqual(payload["reply_parameters"]["message_id"], 77)


if __name__ == "__main__":
    unittest.main()
