import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import xt_funding_probe as probe


def row(record_id, timestamp, collection_internal=28800):
    return {
        "id": record_id,
        "createdTime": timestamp,
        "fundingRate": "0.0001",
        "symbol": "btc_usdt",
        "collectionInternal": collection_internal,
    }


def payload(items, has_prev=False, has_next=False, return_code=0):
    return {
        "returnCode": return_code,
        "result": {"items": items, "hasPrev": has_prev, "hasNext": has_next},
    }


class FundingProbeV14Tests(unittest.TestCase):
    def test_return_code_rejects_bool_but_accepts_only_documented_zero_forms(self):
        self.assertFalse(probe.is_success_return_code(False))
        self.assertFalse(probe.is_success_return_code(True))
        self.assertTrue(probe.is_success_return_code(None))
        self.assertTrue(probe.is_success_return_code(0))
        self.assertTrue(probe.is_success_return_code("0"))
        self.assertTrue(probe.is_success_return_code(" 0 "))
        self.assertFalse(probe.is_success_return_code(0.0))
        self.assertFalse(probe.is_success_return_code("200"))

    def test_parse_counts_raw_items_before_filtering(self):
        raw, dictionaries, *_ = probe.parse_xt_page(
            payload([row(1, 1760000000000), "not-a-record", {"id": 2}])
        )
        self.assertEqual(len(raw), 3)
        self.assertEqual(len(dictionaries), 2)

    def test_non_success_xt_code_still_preserves_raw_items_for_audit(self):
        raw, dictionaries, _, _, code, error = probe.parse_xt_page(
            payload([row(7, 1760000000000)], return_code=1001)
        )
        self.assertEqual(len(raw), 1)
        self.assertEqual(len(dictionaries), 1)
        self.assertEqual(code, 1001)
        self.assertIn("XTNonSuccessReturnCode", error)

    def test_collection_internal_28800_is_eight_hours_in_seconds(self):
        interval = probe.collection_interval_ms([row(1, 1760000000000, 28800)])
        self.assertEqual(interval, 28_800_000)

    def test_distinct_ids_with_same_timestamp_remain_distinct_records(self):
        start = probe.parse_utc_ms("2025-12-13T00:00:00Z")
        end = probe.parse_utc_ms("2026-12-08T08:00:00Z")
        same_time = start + 1000
        replies = [
            (200, {}, "{}", payload([row(10, same_time), row(11, same_time)], False, False), None),
        ]
        with tempfile.TemporaryDirectory() as directory, patch.object(
            probe, "http_get_raw", side_effect=replies
        ):
            result = probe.probe_symbol(
                "BTC/USDT", start, end, raw_dir=Path(directory), sleep_sec=0
            )
        self.assertEqual(result["primary_unique_record_count"], 2)
        self.assertEqual(result["primary_duplicate_record_count"], 0)

    def test_next_exploration_does_not_change_primary_coverage(self):
        start = probe.parse_utc_ms("2025-12-13T00:00:00Z")
        end = probe.parse_utc_ms("2026-12-08T08:00:00Z")
        t = start + 100 * 86_400_000
        replies = [
            (200, {}, "{}", payload([row(20, t), row(21, t + 28_800_000)], False, True), None),
            (200, {}, "{}", payload([row(22, t + 57_600_000)], False, False), None),
        ]
        with tempfile.TemporaryDirectory() as directory, patch.object(
            probe, "http_get_raw", side_effect=replies
        ) as mocked:
            result = probe.probe_symbol(
                "BTC/USDT", start, end, raw_dir=Path(directory), sleep_sec=0
            )
        self.assertEqual(mocked.call_count, 2)
        self.assertEqual(result["primary_unique_record_count"], 2)
        self.assertEqual(result["exploratory_next_unique_record_count"], 1)
        self.assertFalse(result["covers_requested_start"])
        self.assertEqual(result["next_stop_reason"], "has_next_false")

    def test_page_cap_is_applied_per_direction(self):
        start = probe.parse_utc_ms("2025-12-13T00:00:00Z")
        end = probe.parse_utc_ms("2026-12-08T08:00:00Z")
        t = start + 1000
        replies = [
            (200, {}, "{}", payload([row(30, t)], True, False), None),
            (200, {}, "{}", payload([row(29, t - 28_800_000)], True, False), None),
        ]
        with tempfile.TemporaryDirectory() as directory, patch.object(
            probe, "http_get_raw", side_effect=replies
        ):
            result = probe.probe_symbol(
                "BTC/USDT", start, end, max_pages=1,
                raw_dir=Path(directory), sleep_sec=0,
            )
        self.assertEqual(result["prev_pages"], 1)
        self.assertEqual(result["prev_stop_reason"], "max_pages_reached")
        self.assertEqual(result["pages_fetched"], 2)

    def test_16_hour_record_billing_cycle_is_not_a_missing_settlement(self):
        first = probe.parse_utc_ms("2026-07-19T16:00:00Z")
        second = probe.parse_utc_ms("2026-07-20T08:00:00Z")
        rows = [row(1, first, 28800), row(2, second, 57600)]
        gaps = probe.find_time_gaps([first, second], 8 * 60 * 60 * 1000, rows)
        self.assertEqual(gaps, [])

    def test_16_hour_spacing_is_flagged_when_record_cycle_is_still_eight_hours(self):
        first = probe.parse_utc_ms("2026-07-19T16:00:00Z")
        second = probe.parse_utc_ms("2026-07-20T08:00:00Z")
        rows = [row(1, first, 28800), row(2, second, 28800)]
        gaps = probe.find_time_gaps([first, second], 8 * 60 * 60 * 1000, rows)
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0]["expected_step_hours"], 8.0)
        self.assertEqual(gaps[0]["expected_interval_source"], "record_collectionInternal")

    def test_16_hour_gap_is_detected_with_15_minute_tolerance(self):
        base = probe.parse_utc_ms("2026-07-19T16:00:00Z")
        gaps = probe.find_time_gaps(
            [base, base + 16 * 60 * 60 * 1000],
            8 * 60 * 60 * 1000,
        )
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0]["from_utc"], "2026-07-19T16:00:00Z")
        self.assertEqual(gaps[0]["to_utc"], "2026-07-20T08:00:00Z")
        self.assertEqual(gaps[0]["gap_hours"], 16.0)

    def test_next_history_is_included_in_overall_coverage_and_gap_audit(self):
        start = probe.parse_utc_ms("2025-12-13T00:00:00Z")
        end = probe.parse_utc_ms("2026-12-08T08:00:00Z")
        t = probe.parse_utc_ms("2026-07-20T08:00:00Z")
        replies = [
            (200, {}, "{}", payload(
                [row(100, t + 8 * 60 * 60 * 1000), row(99, t)],
                False, True
            ), None),
            (200, {}, "{}", payload(
                [row(98, t - 16 * 60 * 60 * 1000)],
                True, False
            ), None),
        ]
        with tempfile.TemporaryDirectory() as directory, patch.object(
            probe, "http_get_raw", side_effect=replies
        ):
            result = probe.probe_symbol(
                "BTC/USDT", start, end, raw_dir=Path(directory), sleep_sec=0
            )
        self.assertEqual(result["primary_earliest_record_utc"], "2026-07-20T08:00:00Z")
        self.assertEqual(result["earliest_record_utc"], "2026-07-19T16:00:00Z")
        self.assertEqual(result["time_gap_count"], 1)
        self.assertEqual(
            result["time_gaps"][0]["to_utc"], "2026-07-20T08:00:00Z"
        )
        self.assertEqual(result["next_stop_reason"], "has_next_false")

    def test_raw_response_is_saved_verbatim(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = '{ "returnCode": 0 }\n'
            path = probe.write_raw(Path(directory), "BTC/USDT", 1, raw)
            self.assertEqual(Path(path).read_text(encoding="utf-8"), raw)


if __name__ == "__main__":
    unittest.main()
