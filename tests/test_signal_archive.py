import json
import os
import tempfile
import unittest

import futures_alerts


class SignalArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_data_dir = futures_alerts.DATA_DIR
        self.old_archive_file = futures_alerts.SIGNAL_ARCHIVE_FILE
        futures_alerts.DATA_DIR = self.tmp.name
        futures_alerts.SIGNAL_ARCHIVE_FILE = os.path.join(self.tmp.name, "signal_archive.jsonl")

    def tearDown(self):
        futures_alerts.DATA_DIR = self.old_data_dir
        futures_alerts.SIGNAL_ARCHIVE_FILE = self.old_archive_file
        self.tmp.cleanup()

    def test_candidate_is_written_once_as_jsonl(self):
        setup = {
            "symbol": "btc_usdt",
            "trigger_time": 1700000000000,
            "side": "LONG",
            "entry": 100.0,
            "sl": 98.0,
            "tp1": 102.4,
            "tp2": 105.0,
            "tp3": 108.0,
            "features": {"confluence_score": 7},
            "sizing": {"risk_usd": 2.0},
            "display_eligible": True,
            "daily_limit_breached": True,
            "display_confirmation_threshold": 7,
        }
        futures_alerts.append_signal_archive(setup)
        futures_alerts.append_signal_archive(setup)

        with open(futures_alerts.SIGNAL_ARCHIVE_FILE, "r", encoding="utf-8") as handle:
            rows = [json.loads(line) for line in handle if line.strip()]

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["archive_key"], "btc_usdt:1700000000000")
        self.assertEqual(rows[0]["status"], "research_candidate_not_execution")
        self.assertEqual(rows[0]["sizing"]["risk_usd"], 2.0)
        self.assertTrue(rows[0]["display_eligible"])
        self.assertTrue(rows[0]["daily_limit_breached"])
        self.assertEqual(rows[0]["display_confirmation_threshold"], 7)


if __name__ == "__main__":
    unittest.main()
