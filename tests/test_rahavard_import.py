import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from rahavard_import import load_rahavard_export


class RahavardImportTests(unittest.TestCase):
    def test_missing_export_is_not_available(self):
        result = load_rahavard_export("/tmp/nonexistent-rahavard-export.csv")
        self.assertFalse(result["available"])

    def test_valid_iso_export_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "rahavard.csv")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("symbol,date,open,high,low,close,volume\n")
                handle.write("FOLD," + (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat() + ",100,110,95,105,1000\\n")
            result = load_rahavard_export(path)
            self.assertEqual(result["usable_rows"], 1)
            self.assertEqual(result["rows"][0]["symbol"], "FOLD")

    def test_invalid_ohlc_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "rahavard.csv")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("symbol,date,open,high,low,close\n")
                handle.write("TEST,2026-12-05T00:00:00+00:00,100,90,95,105\n")
            result = load_rahavard_export(path)
            self.assertFalse(result["available"])
            self.assertFalse(result["rows"][0]["valid"])


if __name__ == "__main__":
    unittest.main()
