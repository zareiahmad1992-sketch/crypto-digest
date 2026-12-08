import csv
import tempfile
import unittest
from pathlib import Path

from verify_archive_pre_2026_02_20 import (
    DEFAULT_CUTOFF,
    DEFAULT_START,
    EXPECTED_SYMBOLS,
    validate_archive_csv,
)


class FundingArchiveValidatorTests(unittest.TestCase):
    def write_csv(self, rows, fieldnames=None):
        tmp = tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", suffix=".csv", delete=False
        )
        self.addCleanup(lambda: Path(tmp.name).unlink(missing_ok=True))
        fields = fieldnames or ["symbol", "timestamp", "fundingRate", "collectionInternal"]
        writer = csv.DictWriter(tmp, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
        tmp.close()
        return Path(tmp.name)

    def complete_rows(self):
        # Two records eight hours apart for each symbol, wholly before cutoff.
        return [
            {
                "symbol": symbol + "_USDT",
                "timestamp": ts,
                "fundingRate": "0.0001",
                "collectionInternal": "28800",
            }
            for symbol in EXPECTED_SYMBOLS
            for ts in ("2025-12-13T00:00:00Z", "2025-12-13T08:00:00Z")
        ]

    def test_accepts_complete_clean_archive(self):
        path = self.write_csv(self.complete_rows())
        result = validate_archive_csv(path)
        self.assertTrue(result["passed"])
        self.assertEqual(result["symbols_present"], 15)
        self.assertEqual(result["valid_in_window_rows"], 30)
        self.assertEqual(result["duplicate_symbol_timestamps"], [])

    def test_rejects_duplicate_symbol_timestamp(self):
        rows = self.complete_rows()
        rows.append(dict(rows[0]))
        result = validate_archive_csv(self.write_csv(rows))
        self.assertFalse(result["passed"])
        self.assertEqual(len(result["duplicate_symbol_timestamps"]), 1)

    def test_rejects_missing_symbol_and_cutoff_overlap(self):
        rows = [r for r in self.complete_rows() if r["symbol"] != "XLM_USDT"]
        rows.append({
            "symbol": "BTC_USDT",
            "timestamp": DEFAULT_CUTOFF,
            "fundingRate": "0.0001",
            "collectionInternal": "28800",
        })
        result = validate_archive_csv(self.write_csv(rows))
        self.assertFalse(result["passed"])
        self.assertIn("XLM", result["missing_symbols"])
        self.assertEqual(len(result["overlap_at_or_after_run3_cutoff"]), 1)

    def test_detects_interval_aware_gap(self):
        rows = self.complete_rows()
        rows = [
            r for r in rows
            if not (r["symbol"] == "BTC_USDT" and r["timestamp"].startswith("2025-12-13T08:"))
        ]
        rows.append({
            "symbol": "BTC_USDT",
            "timestamp": "2025-12-13T16:00:00Z",
            "fundingRate": "0.0001",
            "collectionInternal": "28800",
        })
        result = validate_archive_csv(self.write_csv(rows))
        self.assertFalse(result["passed"])
        self.assertEqual(len(result["unexplained_interval_gaps"]), 1)
        self.assertEqual(result["unexplained_interval_gaps"][0]["symbol"], "BTC")

    def test_rejects_missing_required_column(self):
        path = self.write_csv([], fieldnames=["symbol", "timestamp", "fundingRate"])
        with self.assertRaises(ValueError):
            validate_archive_csv(path)


if __name__ == "__main__":
    unittest.main()
