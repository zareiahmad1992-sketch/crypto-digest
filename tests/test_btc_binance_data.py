import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from btc_binance_data import (
    BINANCE_USDM_KLINES_URL,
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


def response(rows):
    mocked = Mock()
    mocked.json.return_value = rows
    mocked.raise_for_status.return_value = None
    return mocked


class BinanceBTCDataTests(unittest.TestCase):
    def test_parser_keeps_closed_candles_only(self):
        rows = [
            raw_row(START),
            raw_row(START + INTERVAL_MS),
            raw_row(START + 2 * INTERVAL_MS),
        ]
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
            parse_binance_kline_rows(
                [raw_row(START), raw_row(START)], "15m", now_ms=NOW
            )

    def test_pagination_advances_and_requests_only_public_klines(self):
        first = response([raw_row(START), raw_row(START + INTERVAL_MS)])
        second = response([raw_row(START + 2 * INTERVAL_MS)])
        get = Mock(side_effect=[first, second])
        candles = fetch_binance_history(
            "15m",
            start_time_ms=START,
            end_time_ms=START + 3 * INTERVAL_MS,
            limit=2,
            now_ms=NOW,
            request_get=get,
        )
        self.assertEqual(len(candles), 3)
        self.assertEqual(candles[-1]["open_time_ms"], START + 2 * INTERVAL_MS)
        self.assertEqual(get.call_count, 2)
        self.assertEqual(get.call_args_list[0].args[0], BINANCE_USDM_KLINES_URL)
        self.assertEqual(get.call_args_list[1].kwargs["params"]["startTime"],
                         START + 2 * INTERVAL_MS)

    def test_sequence_gaps_are_not_silently_accepted(self):
        candles = parse_binance_kline_rows(
            [raw_row(START), raw_row(START + 2 * INTERVAL_MS)],
            "15m", now_ms=NOW,
        )
        with self.assertRaises(ValueError):
            validate_candle_sequence(candles, "15m")

    def test_csv_archive_round_trip_preserves_source(self):
        candles = parse_binance_kline_rows(
            [raw_row(START), raw_row(START + INTERVAL_MS)],
            "15m", now_ms=NOW,
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "binance" / "btc_15m.csv"
            save_candles_csv(path, candles, "15m")
            restored = load_candles_csv(path, "15m")
        self.assertEqual(restored, candles)
        self.assertEqual(restored[0]["source"], "binance_usdm")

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
