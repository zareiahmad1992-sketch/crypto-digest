import unittest
from unittest.mock import patch

from futures_alerts import fetch_position_candles


class PositionCandleCursorTests(unittest.TestCase):
    @patch("futures_alerts.get_klines")
    def test_candle_gap_stops_processing_at_first_missing_interval(self, mocked_klines):
        mocked_klines.return_value = [
            {"time": 120000, "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1},
            {"time": 240000, "open": 10, "high": 12, "low": 9, "close": 11, "volume": 1},
        ]
        pos = {"symbol": "BTC_USDT", "open_ms": 60000, "last_check_ms": 60000}
        candles = fetch_position_candles(pos, now=300000)
        self.assertEqual([c["time"] for c in candles], [120000])
        self.assertEqual(candles[0]["_interval_ms"], 60000)

    @patch("futures_alerts.get_klines")
    def test_only_closed_candles_are_returned(self, mocked_klines):
        mocked_klines.return_value = [
            {"time": 120000, "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1},
            {"time": 180000, "open": 10, "high": 12, "low": 9, "close": 11, "volume": 1},
        ]
        pos = {"symbol": "BTC_USDT", "open_ms": 60000, "last_check_ms": 60000}
        candles = fetch_position_candles(pos, now=200000)
        self.assertEqual([c["time"] for c in candles], [120000])


if __name__ == "__main__":
    unittest.main()
