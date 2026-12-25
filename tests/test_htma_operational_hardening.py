import math
import unittest

from htma_lifecycle import (
    refresh_performance_highlights,
    is_backtest_highlight,
    direction_performance_label,
)
from htma_markittick import INTERVAL_MS, validate_candles, parse_candles


class HTMAOperationalHardeningTests(unittest.TestCase):
    def _candles(self):
        step = INTERVAL_MS["1h"]
        base = 1_800_000_000_000
        return [
            {
                "timestamp_ms": base + i * step,
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100.0,
                "volume": 10.0,
            }
            for i in range(102)
        ]

    def test_performance_highlights_do_not_cross_strategy_boundaries(self):
        state = {
            "symbols": {
                "eth_usdt": {
                    "history": [
                        *[
                            {"closed": True, "direction": "SHORT",
                             "strategy": "TREND_MACD", "realized_r": r}
                            for r in (1.0, 1.0, 0.8)
                        ],
                        *[
                            {"closed": True, "direction": "SHORT",
                             "strategy": "HTMA_MARKITTICK", "realized_r": r}
                            for r in (-0.5, -0.6, -0.7)
                        ],
                    ]
                }
            }
        }
        refresh_performance_highlights(state)
        self.assertTrue(is_backtest_highlight("eth_usdt", "SHORT", "TREND_MACD"))
        self.assertFalse(is_backtest_highlight("eth_usdt", "SHORT"))
        self.assertIn("سابقه کافی", direction_performance_label("eth_usdt", "SHORT"))

    def test_performance_highlights_do_not_cross_directions(self):
        state = {
            "symbols": {
                "aave_usdt": {
                    "history": [
                        {"closed": True, "direction": "LONG", "realized_r": r}
                        for r in (1.0, 1.0, 0.8)
                    ] + [
                        {"closed": True, "direction": "SHORT", "realized_r": -0.5}
                    ]
                }
            }
        }
        refresh_performance_highlights(state)
        self.assertTrue(is_backtest_highlight("aave_usdt", "LONG"))
        self.assertFalse(is_backtest_highlight("aave_usdt", "SHORT"))

    def test_validate_candles_rejects_non_finite_ohlcv(self):
        candles = self._candles()
        candles[50]["close"] = math.nan
        now_ms = candles[-1]["timestamp_ms"] + INTERVAL_MS["1h"]
        ok, reason = validate_candles(candles, "1h", now_ms)
        self.assertFalse(ok)
        self.assertEqual(reason, "non_finite_ohlcv_at_50")

    def test_validate_candles_rejects_internal_gap_not_only_latest_gap(self):
        candles = self._candles()
        for candle in candles[51:]:\n            candle["timestamp_ms"] += INTERVAL_MS["1h"]
        now_ms = candles[-1]["timestamp_ms"] + INTERVAL_MS["1h"]
        ok, reason = validate_candles(candles, "1h", now_ms)
        self.assertFalse(ok)
        self.assertEqual(reason, "candle_gap")

    def test_parse_candles_rejects_nan_values_from_exchange_payload(self):
        payload = {
            "result": [{
                "s": "eth_usdt", "t": 1_800_000_000_000,
                "o": "100", "h": "101", "l": "99", "c": "nan", "a": "1"
            }]
        }
        with self.assertRaisesRegex(ValueError, "Non-finite OHLCV"):
            parse_candles(payload, "eth_usdt")


if __name__ == "__main__":
    unittest.main()
