import csv
import hashlib
import io
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest.mock import Mock

from research.btc_lab.binance_mark_data import (
    SOURCE, archive_url, parse_mark_price_rows, save_mark_price_csv,
    load_mark_price_csv, validate_mark_price_sequence,
)

INTERVAL = 15 * 60_000
START = 1_700_000_000_000
NOW = START + 100 * INTERVAL


def row(open_time, price=100.0):
    return [
        open_time, str(price), str(price + 2), str(price - 2), str(price + 1),
        "0", open_time + INTERVAL - 1, "0", "0", "0", "0", "0",
    ]


def zip_response(rows):
    stream = io.StringIO()
    csv.writer(stream).writerows(rows)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("BTCUSDT-15m.csv", stream.getvalue())
    payload = buffer.getvalue()
    archive_response = Mock()
    archive_response.content = payload
    archive_response.raise_for_status.return_value = None
    checksum_response = Mock()
    checksum_response.text = hashlib.sha256(payload).hexdigest() + " BTCUSDT-15m.zip"
    checksum_response.raise_for_status.return_value = None
    return archive_response, checksum_response


class BinanceMarkPriceDataTests(unittest.TestCase):
    def test_parser_preserves_mark_source_and_closed_bars(self):
        parsed = parse_mark_price_rows(
            [row(START), row(START + INTERVAL), row(START + 2 * INTERVAL)],
            "15m", now_ms=START + 2 * INTERVAL + 100,
        )
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]["source"], SOURCE)
        self.assertEqual(parsed[0]["close"], 101.0)

    def test_parser_rejects_bad_ohlc_duplicate_times_and_wrong_tuple_width(self):
        invalid = row(START)
        invalid[2] = "90"
        with self.assertRaises(ValueError):
            parse_mark_price_rows([invalid], "15m", now_ms=NOW)
        with self.assertRaises(ValueError):
            parse_mark_price_rows([row(START), row(START)], "15m", now_ms=NOW)
        with self.assertRaises(ValueError):
            parse_mark_price_rows([row(START)[:-1]], "15m", now_ms=NOW)

    def test_validator_rejects_gaps_and_mixed_source(self):
        parsed = parse_mark_price_rows(
            [row(START), row(START + 2 * INTERVAL)], "15m", now_ms=NOW,
        )
        with self.assertRaises(ValueError):
            validate_mark_price_sequence(parsed, "15m")
        self.assertTrue(validate_mark_price_sequence(parsed, "15m", allow_gaps=True))
        from research.btc_lab.binance_mark_data import describe_mark_price_gaps
        gaps = describe_mark_price_gaps(parsed, "15m")
        self.assertEqual(gaps[0]["missing_candles"], 1)
        parsed[0]["source"] = "binance_usdm"
        with self.assertRaises(ValueError):
            validate_mark_price_sequence(parsed, "15m")

    def test_archive_path_uses_mark_price_not_last_trade_klines(self):
        url = archive_url("monthly", "15m", date(2026, 11, 1))
        self.assertIn("/monthly/markPriceKlines/BTCUSDT/15m/", url)
        self.assertNotIn("/monthly/klines/", url)

    def test_checksum_zip_parse_and_round_trip(self):
        from research.btc_lab.binance_mark_data import _download_verified_zip, _rows_from_zip
        archive_response, checksum_response = zip_response([row(START), row(START + INTERVAL)])
        payload = _download_verified_zip(
            "https://data.binance.vision/example.zip",
            Mock(side_effect=[archive_response, checksum_response]),
        )
        rows = _rows_from_zip(payload)
        parsed = parse_mark_price_rows(rows, "15m", now_ms=NOW)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "mark" / "btc_mark_15m.csv"
            save_mark_price_csv(path, parsed, "15m")
            restored = load_mark_price_csv(path, "15m")
        self.assertEqual(parsed, restored)

    def test_checksum_mismatch_is_rejected(self):
        from research.btc_lab.binance_mark_data import _download_verified_zip
        archive_response, checksum_response = zip_response([row(START)])
        checksum_response.text = "0" * 64
        with self.assertRaises(ValueError):
            _download_verified_zip(
                "https://data.binance.vision/example.zip",
                Mock(side_effect=[archive_response, checksum_response]),
            )

    def test_interval_is_restricted(self):
        with self.assertRaises(ValueError):
            parse_mark_price_rows([], "5m", now_ms=NOW)


if __name__ == "__main__":
    unittest.main()
