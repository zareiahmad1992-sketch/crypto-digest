import csv
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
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
        start = datetime.fromisoformat(DEFAULT_START.replace("Z", "+00:00"))
        cutoff = datetime.fromisoformat(DEFAULT_CUTOFF.replace("Z", "+00:00"))
        rows = []
        for symbol in EXPECTED_SYMBOLS:
            stamp = start
            while stamp < cutoff:
                rows.append({
                    "symbol": symbol + "_USDT",
                    "timestamp": stamp.isoformat().replace("+00:00", "Z"),
                    "fundingRate": "0.0001",
                    "collectionInternal": "28800",
                })
                stamp += timedelta(hours=8)
        return rows

    def test_accepts_complete_clean_archive(self):
        result = validate_archive_csv(self.write_csv(self.complete_rows()))
        self.assertTrue(result["passed"])
        self.assertEqual(result["symbols_present"], 15)
        self.assertEqual(result["valid_in_window_rows"], 15 * 207)
        self.assertEqual(result["duplicate_symbol_timestamps"], [])
        self.assertEqual(result["missing_prefix_coverage"], [])
        self.assertEqual(result["missing_suffix_coverage"], [])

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
            if not (
                r["symbol"] == "BTC_USDT"
                and r["timestamp"] == DEFAULT_START
                    .replace("T00:00:00", "T08:00:00")
            )
        ]
        result = validate_archive_csv(self.write_csv(rows))
        self.assertFalse(result["passed"])
        self.assertEqual(len(result["unexplained_interval_gaps"]), 1)
        self.assertEqual(result["unexplained_interval_gaps"][0]["symbol"], "BTC")

    def test_rejects_missing_prefix_and_suffix_coverage(self):
        rows = self.complete_rows()
        btc_first = next(r for r in rows if r["symbol"] == "BTC_USDT")
        eth_rows = [r for r in rows if r["symbol"] == "ETH_USDT"]
        eth_last = eth_rows[-1]
        rows.remove(btc_first)
        rows.remove(eth_last)
        result = validate_archive_csv(self.write_csv(rows))
        self.assertFalse(result["passed"])
        self.assertEqual([x["symbol"] for x in result["missing_prefix_coverage"]], ["BTC"])
        self.assertEqual([x["symbol"] for x in result["missing_suffix_coverage"]], ["ETH"])

    def test_rejects_missing_required_column(self):
        path = self.write_csv([], fieldnames=["symbol", "timestamp", "fundingRate"])
        with self.assertRaises(ValueError):
            validate_archive_csv(path)


if __name__ == "__main__":
    unittest.main()
