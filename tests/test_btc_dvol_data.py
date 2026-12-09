import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from btc_dvol_data import (
    DERIBIT_DVOL_URL,
    fetch_deribit_dvol_history,
    load_dvol_csv,
    parse_deribit_dvol_response,
    save_dvol_csv,
    validate_dvol_sequence,
)

HOUR = 60 * 60 * 1000
START = 1_700_000_000_000
NOW = START + 10 * HOUR


def payload(rows, continuation=None):
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"data": rows, "continuation": continuation},
    }


def dvol_row(open_time, value=0.55):
    return [open_time, value, value + 0.01, value - 0.01, value]


def response(data):
    result = Mock()
    result.json.return_value = data
    result.raise_for_status.return_value = None
    return result


class DeribitDVOLTests(unittest.TestCase):
    def test_api_fraction_is_normalized_to_annualized_percent(self):
        rows = parse_deribit_dvol_response(
            payload([dvol_row(START)]), "3600", now_ms=NOW
        )
        self.assertAlmostEqual(rows[0]["close_iv_pct"], 55.0)
        self.assertEqual(rows[0]["source"], "deribit_dvol")
        self.assertEqual(rows[0]["currency"], "BTC")
        self.assertEqual(rows[0]["input_scale"], "fraction")

    def test_production_percent_scale_is_preserved(self):
        rows = parse_deribit_dvol_response(
            payload([[START, 37.63, 37.63, 37.34, 37.34]]),
            "3600", now_ms=NOW,
        )
        self.assertAlmostEqual(rows[0]["close_iv_pct"], 37.34)
        self.assertEqual(rows[0]["input_scale"], "percent")

    def test_open_dvol_candle_is_excluded(self):
        rows = parse_deribit_dvol_response(
            payload([dvol_row(START), dvol_row(START + HOUR)]),
            "3600", now_ms=START + HOUR + HOUR // 2,
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["open_time_ms"], START)

    def test_parser_rejects_invalid_ohlc_and_fraction(self):
        with self.assertRaises(ValueError):
            parse_deribit_dvol_response(
                payload([[START, 0.5, 0.4, 0.3, 0.5]]), "3600", now_ms=NOW
            )
        with self.assertRaises(ValueError):
            parse_deribit_dvol_response(
                payload([[START, 0.5, 500.0, 0.3, 0.5]]), "3600", now_ms=NOW
            )
        with self.assertRaises(ValueError):
            parse_deribit_dvol_response(
                payload([[START, float("nan"), 0.6, 0.4, 0.5]]),
                "3600", now_ms=NOW,
            )

    def test_pagination_follows_continuation_and_sorts(self):
        first = response(payload(
            [dvol_row(START + 2 * HOUR), dvol_row(START + 3 * HOUR)],
            continuation=START + HOUR,
        ))
        second = response(payload(
            [dvol_row(START), dvol_row(START + HOUR)],
            continuation=None,
        ))
        post = Mock(side_effect=[first, second])
        rows = fetch_deribit_dvol_history(
            start_time_ms=START,
            end_time_ms=START + 4 * HOUR,
            now_ms=NOW,
            request_post=post,
        )
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0]["open_time_ms"], START)
        self.assertEqual(post.call_count, 2)
        self.assertEqual(post.call_args_list[0].args[0], DERIBIT_DVOL_URL)
        self.assertEqual(
            post.call_args_list[1].kwargs["json"]["params"]["end_timestamp"],
            START + HOUR,
        )

    def test_pagination_that_does_not_move_is_rejected(self):
        post = Mock(return_value=response(payload(
            [dvol_row(START)], continuation=START + 2 * HOUR
        )))
        with self.assertRaises(ValueError):
            fetch_deribit_dvol_history(
                start_time_ms=START, end_time_ms=START + 3 * HOUR,
                now_ms=NOW, request_post=post,
            )

    def test_empty_or_invalid_response_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_deribit_dvol_response({"result": {}}, "3600", now_ms=NOW)
        self.assertEqual(
            parse_deribit_dvol_response(payload([]), "3600", now_ms=NOW), []
        )
        with self.assertRaises(ValueError):
            parse_deribit_dvol_response(payload([]), "15m", now_ms=NOW)

    def test_validator_rejects_corrupt_percent_values_and_close_time(self):
        candles = parse_deribit_dvol_response(
            payload([dvol_row(START)]), "3600", now_ms=NOW
        )
        corrupt = [dict(candles[0])]
        corrupt[0]["close_iv_pct"] = float("nan")
        with self.assertRaises(ValueError):
            validate_dvol_sequence(corrupt, "3600")
        corrupt = [dict(candles[0])]
        corrupt[0]["close_time_ms"] += 1
        with self.assertRaises(ValueError):
            validate_dvol_sequence(corrupt, "3600")
        corrupt = [dict(candles[0])]
        corrupt[0]["high_iv_pct"] = 501.0
        with self.assertRaises(ValueError):
            validate_dvol_sequence(corrupt, "3600")
        corrupt = [dict(candles[0])]
        corrupt[0]["input_scale"] = "unknown"
        with self.assertRaises(ValueError):
            validate_dvol_sequence(corrupt, "3600")

    def test_archive_round_trip(self):
        candles = parse_deribit_dvol_response(
            payload([dvol_row(START), dvol_row(START + HOUR)]),
            "3600", now_ms=NOW,
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "deribit" / "btc_dvol_1h.csv"
            save_dvol_csv(path, candles, "3600")
            restored = load_dvol_csv(path, "3600")
        self.assertEqual(candles, restored)
        self.assertTrue(validate_dvol_sequence(restored, "3600"))


if __name__ == "__main__":
    unittest.main()
