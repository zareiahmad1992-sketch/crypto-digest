import unittest
from unittest.mock import patch

import futures_alerts as engine


def candidate(score=84, confirmations=7, trigger=123456789):
    return {
        "symbol": "eth_usdt",
        "side": "SHORT",
        "entry": 100.0,
        "sl": 102.0,
        "tp1": 97.6,
        "tp2": 95.0,
        "tp3": 92.0,
        "trigger_time": trigger,
        "trigger_age_min": 1.0,
        "features": {
            "confluence_score": score,
            "confirmation_count": confirmations,
            "vol_ratio": 1.8,
            "rsi": 42.0,
            "stop_pct": 2.0,
        },
        "sizing": {"risk_usd": 2.0, "required_margin": 10, "safe_leverage": 10,
                   "notional": 100, "stop_pct": 2.0, "risk_pct_equity": 1.0},
    }


class ExceptionalCandidateTests(unittest.TestCase):
    def test_exceptional_threshold_requires_both_score_and_confirmations(self):
        self.assertTrue(engine.is_exceptional_candidate(candidate(80, 6)))
        self.assertFalse(engine.is_exceptional_candidate(candidate(79, 9)))
        self.assertFalse(engine.is_exceptional_candidate(candidate(95, 5)))

    def test_watch_message_is_explicitly_not_an_entry(self):
        message = engine.format_watch_candidate(candidate(), "daily loss limit (-3.1R)")
        self.assertIn("فقط هشدار", message)
        self.assertIn("ورود جدید متوقف است", message)
        self.assertIn("daily loss limit", message)
        self.assertIn("ETH/USDT", message)

    @patch.object(engine, "append_signal_archive")
    @patch.object(engine, "tg_send", return_value=True)
    @patch.object(engine, "evaluate_setup")
    @patch.object(engine, "closed_only", return_value=[])
    @patch.object(engine, "get_klines", return_value=[])
    def test_daily_pause_scans_archives_and_alerts_without_opening_position(
        self, _klines, _closed, evaluate, send, archive
    ):
        evaluate.return_value = (candidate(), "ok")
        positions = {}
        state = {"cooldowns": {}, "last_signal": {}, "last_watch_alert": {}, "counter": 0}
        with patch.object(engine, "SYMBOLS", ["eth_usdt"]), \
             patch.object(engine, "now_ms", return_value=999999999):
            engine.scan_for_entries(
                positions, state, "BEARISH", True, {},
                entry_pause="daily loss limit (-3.1R)"
            )
        archive.assert_called_once()
        send.assert_called_once()
        self.assertEqual(positions, {})
        self.assertEqual(state["counter"], 0)
        self.assertEqual(state["last_watch_alert"]["eth_usdt"], str(candidate()["trigger_time"]))

    @patch.object(engine, "append_signal_archive")
    @patch.object(engine, "tg_send", return_value=True)
    @patch.object(engine, "evaluate_setup")
    @patch.object(engine, "closed_only", return_value=[])
    @patch.object(engine, "get_klines", return_value=[])
    def test_same_trigger_watch_alert_is_not_resent_on_next_scan(
        self, _klines, _closed, evaluate, send, archive
    ):
        setup = candidate()
        evaluate.return_value = (setup, "ok")
        state = {"cooldowns": {}, "last_signal": {},
                 "last_watch_alert": {"eth_usdt": str(setup["trigger_time"])}, "counter": 0}
        with patch.object(engine, "SYMBOLS", ["eth_usdt"]), \
             patch.object(engine, "now_ms", return_value=999999999):
            engine.scan_for_entries({}, state, "BEARISH", True, {},
                                    entry_pause="daily loss limit (-3.1R)")
        archive.assert_called_once()
        send.assert_not_called()

    @patch.object(engine, "append_signal_archive")
    @patch.object(engine, "tg_send", return_value=True)
    @patch.object(engine, "evaluate_setup")
    @patch.object(engine, "closed_only", return_value=[])
    @patch.object(engine, "get_klines", return_value=[])
    def test_non_exceptional_candidate_is_archived_but_not_alerted_during_pause(
        self, _klines, _closed, evaluate, send, archive
    ):
        evaluate.return_value = (candidate(79, 9), "ok")
        with patch.object(engine, "SYMBOLS", ["eth_usdt"]), \
             patch.object(engine, "now_ms", return_value=999999999):
            engine.scan_for_entries({}, {"cooldowns": {}, "last_signal": {}},
                                    "BEARISH", True, {},
                                    entry_pause="daily loss limit (-3.1R)")
        archive.assert_called_once()
        send.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
