import unittest
from xt_funding_chart_probe import compare_overlap, detect_gaps, extract_rows, normalize_row, utc_ms


class FundingChartProbeTests(unittest.TestCase):
    def test_extract_list_result(self):
        self.assertEqual(extract_rows({"returnCode": 0, "result": [{"id": 1}]}), [{"id": 1}])

    def test_extract_items_result(self):
        self.assertEqual(extract_rows({"returnCode": "0", "result": {"items": [{"id": 1}]}}), [{"id": 1}])

    def test_reject_nonzero_code(self):
        with self.assertRaises(ValueError):
            extract_rows({"returnCode": 1001, "result": []})

    def test_normalize_epoch_ms_and_bounds(self):
        row = normalize_row({
            "symbol": "btc_usdt", "createdTime": 1760000000000,
            "fundingRate": "0.0001", "collectionInternal": 28800, "id": "x",
        }, "btc_usdt", 1759999999999, 1760000000001)
        self.assertEqual(row["timestamp_ms"], 1760000000000)
        self.assertTrue(row["in_requested_window"])

    def test_reject_symbol_mismatch(self):
        with self.assertRaises(ValueError):
            normalize_row({"symbol": "eth_usdt", "createdTime": 1760000000000,
                           "fundingRate": "0.0001"}, "btc_usdt", 1, 2)

    def test_compare_overlap_exact(self):
        ts = utc_ms("2026-02-20T00:00:00Z")
        chart = [{"timestamp_ms": ts, "funding_rate": 0.0001}]
        canonical = {("btc_usdt", ts): {"fundingRate": "0.0001"}}
        result = compare_overlap(chart, canonical, "btc_usdt", ts, ts + 86400000)
        self.assertTrue(result["verified"])

    def test_compare_overlap_rejects_missing_or_rate_mismatch(self):
        ts = utc_ms("2026-02-20T00:00:00Z")
        chart = [{"timestamp_ms": ts, "funding_rate": 0.0002}]
        canonical = {
            ("btc_usdt", ts): {"fundingRate": "0.0001"},
            ("btc_usdt", ts + 28800000): {"fundingRate": "0.0001"},
        }
        result = compare_overlap(chart, canonical, "btc_usdt", ts, ts + 86400000)
        self.assertFalse(result["verified"])
        self.assertEqual(result["rate_mismatch_count"], 1)
        self.assertEqual(result["missing_from_chart_count"], 1)

    def test_detect_gaps_uses_declared_interval(self):
        start = utc_ms("2026-02-20T00:00:00Z")
        rows = [
            {"timestamp_ms": start, "timestamp_utc": "a", "collection_internal_seconds": 28800},
            {"timestamp_ms": start + 57600000, "timestamp_utc": "b", "collection_internal_seconds": 28800},
        ]
        self.assertEqual(len(detect_gaps(rows)), 1)


if __name__ == "__main__":
    unittest.main()
