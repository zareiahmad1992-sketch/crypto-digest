import csv
import hashlib
import io
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest.mock import Mock

import requests

from btc_binance_data import (
    BINANCE_USDM_KLINES_URL,
    _archive_url,
    _csv_rows_from_zip,
    _download_verified_zip,
    fetch_binance_archive_history,
    fetch_binance_history,
    load_candles_csv,
    parse_binance_kline_rows,
    save_candles_csv,
    validate_candle_sequence,
)

INTERVAL_MS = 15 * 60_000
START = 1_700_000_000_000
NOW = 2_000_000_000_000


def raw_row(open_time, close=100.0):
    return [
        open_time, str(close), str(close + 2), str(close - 2),
        str(close + 1), "12.5", open_time + INTERVAL_MS - 1,
        "1250", 20, "6", "600", "0",
    ]


def zip_response(rows):
    csv_stream = io.StringIO()
    writer = csv.writer(csv_stream)
    writer.writerows(rows)
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("BTCUSDT-15m.csv", csv_stream.getvalue())
    payload = payload.getvalue()
    archive_response = Mock()
    archive_response.content = payload
    archive_response.raise_for_status.return_value = None
    checksum_response = Mock()
    checksum_response.text = hashlib.sha256(payload).hexdigest() + " BTCUSDT-15m.zip"
    checksum_response.raise_for_status.return_value = None
    return archive_response, checksum_response


def api_response(rows):
    result = Mock()
    result.json.return_value = rows
    result.raise_for_status.return_value = None
    return result


class BinanceBTCDataTests(unittest.TestCase):
    def test_parser_keeps_closed_candles_only(self):
        rows = [raw_row(START), raw_row(START + INTERVAL_MS),
                raw_row(START + 2 * INTERVAL_MS)]
        result = parse_binance_kline_rows(
            rows, "15m", now_ms=START + 2 * INTERVAL_MS + 100
        )
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["source"], "binance_usdm")
        self.assertEqual(result[0]["symbol"], "BTCUSDT")
        self.assertEqual(result[0]["close"], 101.0)

    def test_parser_rejects_bad_ohlc_and_duplicate_times(self):
        bad = raw_row(START)
        bad[2] = "90"
        with self.assertRaises(ValueError):
            parse_binance_kline_rows([bad], "15m", now_ms=NOW)
        with self.assertRaises(ValueError):
            parse_binance_kline_rows([raw_row(START), raw_row(START)], "15m", now_ms=NOW)

    def test_rest_pagination_advances(self):
        first = api_response([raw_row(START), raw_row(START + INTERVAL_MS)])
        second = api_response([raw_row(START + 2 * INTERVAL_MS)])
        get = Mock(side_effect=[first, second])
        candles = fetch_binance_history(
            "15m", start_time_ms=START, end_time_ms=START + 3 * INTERVAL_MS,
            limit=2, now_ms=NOW, request_get=get,
        )
        self.assertEqual(len(candles), 3)
        self.assertEqual(get.call_count, 2)
        self.assertEqual(get.call_args_list[0].args[0], BINANCE_USDM_KLINES_URL)

    def test_sequence_gaps_are_not_silently_accepted(self):
        candles = parse_binance_kline_rows(
            [raw_row(START), raw_row(START + 2 * INTERVAL_MS)], "15m", now_ms=NOW
        )
        with self.assertRaises(ValueError):
            validate_candle_sequence(candles, "15m")

    def test_csv_archive_round_trip_preserves_source(self):
        candles = parse_binance_kline_rows(
            [raw_row(START), raw_row(START + INTERVAL_MS)], "15m", now_ms=NOW
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "binance" / "btc_15m.csv"
            save_candles_csv(path, candles, "15m")
            restored = load_candles_csv(path, "15m")
        self.assertEqual(restored, candles)

    def test_official_archive_path_and_zip_parser(self):
        package_day = date(2026, 11, 1)
        url = _archive_url("monthly", "15m", package_day)
        self.assertIn("/data/futures/um/monthly/klines/BTCUSDT/15m/", url)
        archive, _ = zip_response([raw_row(START)])
        self.assertEqual(_csv_rows_from_zip(archive.content)[0][0], str(START))

    def test_official_archive_uses_and_checks_sha256_sidecar(self):
        archive, checksum = zip_response([raw_row(START)])
        get = Mock(side_effect=[archive, checksum])
        data = _download_verified_zip(
            "https://data.binance.vision/test.zip", get
        )
        self.assertTrue(data.startswith(b"PK"))

    def test_official_archive_rejects_checksum_mismatch(self):
        archive, checksum = zip_response([raw_row(START)])
        checksum.text = "0" * 64
        with self.assertRaises(ValueError):
            _download_verified_zip(
                "https://data.binance.vision/test.zip",
                Mock(side_effect=[archive, checksum]),
            )

    def test_monthly_archive_loader_filters_requested_range(self):
        # 2026-11-01 00:00 UTC, aligned to the 15m interval.
        first_open = 1_793_ಾಗ000_000_000
        rows = [raw_row(first_open), raw_row(first_open + INTERVAL_MS)]
        archive, checksum = zip_response(rows)
        start_ms = first_open
        end_ms = first_open + 2 * INTERVAL_MS
        now_ms = 1_800_000_000_000
        result = fetch_binance_archive_history(
            "15m", start_time_ms=start_ms, end_time_ms=end_ms,
            now_ms=now_ms, request_get=Mock(side_effect=[archive, checksum]),
        )
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["source"], "binance_usdm")

    def test_interval_and_limit_are_restricted(self):
        with self.assertRaises(ValueError):
            parse_binance_kline_rows([], "5m", now_ms=NOW)
        with self.assertRaises(ValueError):
            fetch_binance_history(
                "15m", start_time_ms=START, limit=1501,
                now_ms=NOW, request_get=Mock(),
            )


if __name__ == "__main__":
    unittest.main()
