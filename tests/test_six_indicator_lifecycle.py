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
        with patch("mtf_six_indicator.candles", return_value=bars) as candles_call, patch("mtf_six_indicator.time.time", return_value=1000.0), patch("mtf_six_indicator.telegram_call", return_value={"message_id": 88}) as send:
            events, errors = monitor_positions(state, "token", "chat")
        self.assertEqual(errors, [])
        self.assertEqual(events[0]["event"], "SL")
        self.assertEqual(state["btc_usdt:LONG:1"]["outcome"], "SL")
        payload = send.call_args.args[2]
        self.assertEqual(payload["reply_parameters"]["message_id"], 77)
        self.assertEqual(candles_call.call_args.args[2], 1500)

    def test_monitor_gap_is_recovered_and_sl_is_processed_in_chronological_order(self):
        state = {
            "eth_usdt:LONG:1": {
                "symbol": "eth_usdt", "side": "LONG", "entry_reference": 100.0,
                "stop_loss": 95.0, "initial_stop_loss": 95.0, "tp1": 105.0,
                "tp2": 110.0, "message_id": 91, "closed_at_ms": 0,
                "last_checked_ms": 60_000, "status": "active", "tp1_hit": False,
            }
        }
        recent = [{"t": 180_000, "o": 100.0, "h": 101.0, "l": 99.0, "c": 100.0, "v": 1.0}]
        recovered = [{"t": 120_000, "o": 97.0, "h": 98.0, "l": 94.0, "c": 94.5, "v": 1.0}]
        with patch("mtf_six_indicator.candles", return_value=recent), patch(
            "mtf_six_indicator.candles_range", return_value=recovered
        ) as backfill, patch("mtf_six_indicator.time.time", return_value=1000.0), patch(
            "mtf_six_indicator.telegram_call", return_value={"message_id": 92}
        ) as send:
            events, errors = monitor_positions(state, "token", "chat")
        self.assertEqual(errors, [])
        self.assertEqual(events[0]["event"], "SL")
        self.assertEqual(state["eth_usdt:LONG:1"]["outcome"], "SL")
        self.assertEqual(state["eth_usdt:LONG:1"]["last_checked_ms"], 240_000)
        backfill.assert_called_once_with("eth_usdt", "1m", 120_000, 120_000, max_pages=32)
        self.assertEqual(send.call_args.args[2]["reply_parameters"]["message_id"], 91)

    def test_monitor_gap_remains_frozen_when_backfill_is_incomplete(self):
        state = {
            "eth_usdt:LONG:1": {
                "symbol": "eth_usdt", "side": "LONG", "entry_reference": 100.0,
                "stop_loss": 95.0, "initial_stop_loss": 95.0, "tp1": 105.0,
                "tp2": 110.0, "message_id": 91, "closed_at_ms": 0,
                "last_checked_ms": 60_000, "status": "active", "tp1_hit": False,
            }
        }
        recent = [{"t": 180_000, "o": 100.0, "h": 101.0, "l": 99.0, "c": 100.0, "v": 1.0}]
        incomplete = [{"t": 120_000, "o": 97.0, "h": 98.0, "l": 96.0, "c": 97.0, "v": 1.0}]
        with patch("mtf_six_indicator.candles", return_value=recent), patch(
            "mtf_six_indicator.candles_range", return_value=incomplete
        ), patch("mtf_six_indicator.time.time", return_value=1000.0), patch(
            "mtf_six_indicator.telegram_call", return_value={"message_id": 92}
        ) as send:
            events, errors = monitor_positions(state, "token", "chat")
        self.assertEqual(events, [])
        self.assertIn("continuity=failed", errors[0]["error"])
        self.assertEqual(state["eth_usdt:LONG:1"]["last_checked_ms"], 60_000)
        self.assertEqual(state["eth_usdt:LONG:1"]["status"], "active")
        self.assertTrue(state["eth_usdt:LONG:1"]["monitor_gap_alerted"])
        self.assertEqual(send.call_args.args[2]["reply_parameters"]["message_id"], 91)

    def test_candle_range_uses_bounded_non_overlapping_api_windows(self):
        with patch("mtf_six_indicator.get_json", side_effect=[[], []]) as get_json, patch(
            "mtf_six_indicator.time.time", return_value=100_000.0
        ):
            from mtf_six_indicator import candles_range
            result = candles_range("eth_usdt", "1m", 0, 90_000_000)
        self.assertEqual(result, [])
        self.assertEqual(get_json.call_count, 2)
        first = get_json.call_args_list[0].args[1]
        second = get_json.call_args_list[1].args[1]
        self.assertEqual(first["startTime"], 0)
        self.assertEqual(first["endTime"], 89_940_000)
        self.assertEqual(second["startTime"], 90_000_000)
        self.assertEqual(second["endTime"], 90_000_000)



if __name__ == "__main__":
    unittest.main()
