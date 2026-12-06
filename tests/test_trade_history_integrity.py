import json
import os
import tempfile
import unittest
from unittest.mock import patch

import futures_alerts as fa


class TradeHistoryIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.history_path = os.path.join(self.tmp.name, "trade_history.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_duplicate_and_missing_ids_are_migrated_deterministically(self):
        rows = [
            {"id": "T1", "symbol": "btc_usdt", "open_ms": 100},
            {"id": "T1", "symbol": "eth_usdt", "open_ms": 200},
            {"symbol": "sol_usdt", "open_ms": 300},
        ]
        with open(self.history_path, "w", encoding="utf-8") as handle:
            json.dump(rows, handle)
        with patch.object(fa, "HISTORY_FILE", self.history_path):
            first = fa.load_history()
            second = fa.load_history()
        ids = [row["id"] for row in first]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(ids, [row["id"] for row in second])
        self.assertTrue(ids[2].startswith("LEGACY-SOL_USDT-"))

    def test_append_history_does_not_duplicate_same_trade_id(self):
        with patch.object(fa, "HISTORY_FILE", self.history_path):
            fa.append_history({"id": "trade-unique", "r_net": 0.5})
            fa.append_history({"id": "trade-unique", "r_net": 0.7})
            rows = fa.load_history()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["r_net"], 0.7)


if __name__ == "__main__":
    unittest.main()
