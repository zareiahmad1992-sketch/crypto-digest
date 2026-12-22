import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from supertrend_extensions import deliver_telegram


class BoswavesTelegramIsolationTests(unittest.TestCase):
    def sample_report(self):
        return {
            "results": [{
                "symbol": "abc_usdt",
                "timeframe": "15m",
                "trend": "bullish",
                "flips": [{
                    "timestamp_ms": 2000,
                    "direction": "bullish",
                    "flip_price": 10.0,
                    "stop_line": 9.5,
                    "targets": [{"index": 1, "price": 10.5}],
                }],
                "active_targets": [{
                    "index": 1, "price": 10.5, "crossed": True,
                    "crossed_at_ms": 3000, "crossing_volume": 100,
                }],
            }]
        }

    def test_signal_is_sent_once_with_stop_and_stable_trade_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.json"
            state_path.write_text(json.dumps({
                "abc_usdt": {"last_flip_ts": 1000, "notified_targets": []}
            }), encoding="utf-8")
            sent = []

            with patch("supertrend_extensions.time.time", return_value=902.0):
                result = deliver_telegram(
                    self.sample_report(), str(state_path), token="token", chat_id="channel",
                    send=lambda token, payload: sent.append(payload) or {"ok": True},
                )

            self.assertEqual(result["events"], 1)
            self.assertEqual(result["sent"], 1)
            self.assertEqual(len(sent), 1)
            self.assertIn("سیگنال جدید", sent[0]["text"])
            self.assertIn("حد ضرر", sent[0]["text"])
            self.assertIn("شناسه:", sent[0]["text"])
            self.assertNotIn("برخورد به TP1", sent[0]["text"])

    def test_first_run_seeds_watermark_without_replaying_old_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "missing-state.json"
            sent = []
            result = deliver_telegram(
                self.sample_report(), str(state_path), token="token", chat_id="channel",
                send=lambda token, payload: sent.append(payload) or {"ok": True},
            )
            self.assertEqual(result, {"sent": 0, "events": 0})
            self.assertEqual(sent, [])
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(state["abc_usdt"]["last_flip_ts"], 2000)
            self.assertEqual(len(state["abc_usdt"]["notified_targets"]), 1)


if __name__ == "__main__":
    unittest.main()
