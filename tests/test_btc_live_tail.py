import unittest
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import requests

from collect_btc_live_tail import _merge_tail, collect_live_tail
from research.btc_lab.binance_mark_data import fetch_mark_price_rest_history, save_mark_price_csv
from btc_binance_data import save_candles_csv


def candle(ts, source="binance_usdm"):
    return {
        "symbol": "BTCUSDT", "source": source, "interval": "15m",
        "open_time_ms": ts, "close_time_ms": ts + 899_999,
        "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5,
        "volume": 10.0,
    }


def validator(rows, interval):
    if any(b["open_time_ms"] - a["open_time_ms"] != 900_000 for a, b in zip(rows, rows[1:])):
        raise ValueError("gap")


class LiveTailTests(unittest.TestCase):

    def test_http_451_is_recorded_without_partial_archive_mutation(self):
        interval_ms = {"15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}
        with tempfile.TemporaryDirectory() as tmp:
            last_root = Path(tmp) / "last"
            mark_root = Path(tmp) / "mark"
            for interval, width in interval_ms.items():
                last_row = {
                    "symbol": "BTCUSDT", "source": "binance_usdm",
                    "interval": interval, "open_time_ms": 0,
                    "close_time_ms": width - 1, "open": 100.0,
                    "high": 101.0, "low": 99.0, "close": 100.5, "volume": 1.0,
                }
                mark_row = {
                    "symbol": "BTCUSDT", "source": "binance_usdm_mark_price",
                    "interval": interval, "open_time_ms": 0,
                    "close_time_ms": width - 1, "open": 100.0,
                    "high": 101.0, "low": 99.0, "close": 100.5,
                }
                save_candles_csv(last_root / f"binance_btcusdt_{interval}.csv", [last_row], interval)
                save_mark_price_csv(
                    mark_root / f"binance_btcusdt_mark_{interval}.csv",
                    [mark_row], interval, allow_gaps=True,
                )
            original = (last_root / "binance_btcusdt_15m.csv").read_bytes()
            error = requests.HTTPError("451 restricted")
            error.response = SimpleNamespace(status_code=451)
            with patch("collect_btc_live_tail.fetch_binance_history", side_effect=error), \
                 patch("collect_btc_live_tail.fetch_mark_price_rest_history") as mark_fetch:
                result = collect_live_tail(
                    last_root, mark_root, now_ms=20_000_000,
                    require_after_ms=10_000_000,
                )
            self.assertEqual(result["status"], "BLOCKED_HTTP_451")
            self.assertFalse(result["required_after_boundary_met"])
            self.assertFalse(result["rest_restriction"]["bypass_attempted"])
            self.assertEqual((last_root / "binance_btcusdt_15m.csv").read_bytes(), original)
            self.assertFalse(mark_fetch.called)
            saved = json.loads((mark_root / "forward_live_tail_status.json").read_text())
            self.assertEqual(saved["status"], "BLOCKED_HTTP_451")


    def test_connection_reset_is_recorded_without_bypassing_source(self):
        interval_ms = {"15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}
        with tempfile.TemporaryDirectory() as tmp:
            last_root = Path(tmp) / "last"
            mark_root = Path(tmp) / "mark"
            for interval, width in interval_ms.items():
                last_row = {
                    "symbol": "BTCUSDT", "source": "binance_usdm",
                    "interval": interval, "open_time_ms": 0,
                    "close_time_ms": width - 1, "open": 100.0,
                    "high": 101.0, "low": 99.0, "close": 100.5, "volume": 1.0,
                }
                mark_row = {
                    "symbol": "BTCUSDT", "source": "binance_usdm_mark_price",
                    "interval": interval, "open_time_ms": 0,
                    "close_time_ms": width - 1, "open": 100.0,
                    "high": 101.0, "low": 99.0, "close": 100.5,
                }
                save_candles_csv(last_root / f"binance_btcusdt_{interval}.csv", [last_row], interval)
                save_mark_price_csv(mark_root / f"binance_btcusdt_mark_{interval}.csv",
                                    [mark_row], interval, allow_gaps=True)
            with patch("collect_btc_live_tail.fetch_binance_history",
                       side_effect=requests.ConnectionError("connection reset")):
                result = collect_live_tail(last_root, mark_root, now_ms=20_000_000)
            self.assertEqual(result["status"], "REST_UNAVAILABLE_NETWORK")
            self.assertEqual(result["rest_restriction"]["error_type"], "ConnectionError")
            self.assertFalse(result["rest_restriction"]["bypass_attempted"])

    def test_mark_price_rest_parser_keeps_only_closed_valid_rows(self):
        class Response:
            def raise_for_status(self):
                return None
            def json(self):
                return [[0, "100", "101", "99", "100.5", "0", 899_999,
                         "0", 1, "0", "0", "0"]]

        calls = []
        def fake_get(url, params, timeout):
            calls.append((url, params, timeout))
            return Response()

        rows = fetch_mark_price_rest_history(
            "15m", start_time_ms=0, end_time_ms=899_999,
            now_ms=2_000_000, request_get=fake_get,
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["source"], "binance_usdm_mark_price")
        self.assertEqual(calls[0][0], "https://fapi.binance.com/fapi/v1/markPriceKlines")
        self.assertEqual(calls[0][1]["symbol"], "BTCUSDT")


    def test_empty_tail_preserves_archive(self):
        original = [candle(0)]
        self.assertEqual(_merge_tail(original, [], "15m", 900_000, validator), original)

    def test_contiguous_tail_appends(self):
        result = _merge_tail([candle(0)], [candle(900_000)], "15m", 900_000, validator)
        self.assertEqual([x["open_time_ms"] for x in result], [0, 900_000])

    def test_gap_at_archive_boundary_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "does not continue archive"):
            _merge_tail([candle(0)], [candle(1_800_000)], "15m", 900_000, validator)

    def test_internal_gap_is_rejected_by_validator(self):
        with self.assertRaisesRegex(ValueError, "gap"):
            _merge_tail([candle(0)], [candle(900_000), candle(2_700_000)], "15m", 900_000, validator)


if __name__ == "__main__":
    unittest.main()
