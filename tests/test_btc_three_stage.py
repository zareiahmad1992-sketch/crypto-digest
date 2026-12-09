import math
import unittest

from btc_three_stage import analyze_btc, _atr, _dmi_adx, _ema, _swings


def bars(direction=1, n=100, start=30000, step=25):
    out = []
    for i in range(n):
        close = start + direction * step * i
        out.append({
            "time": i,
            "open": close - step / 2,
            "high": close + step / 2 + 5,
            "low": close - step / 2 - 5,
            "close": close,
            "volume": 100 + i,
        })
    return out


class BTCEngineTests(unittest.TestCase):
    def test_ema_and_wilder_atr(self):
        candles = bars()
        self.assertGreater(_ema([x["close"] for x in candles], 20), 0)
        self.assertAlmostEqual(_atr(candles), 42.5, places=8)

    def test_atr_uses_wilder_smoothing_not_last_window_sma(self):
        candles = bars(n=20)
        candles[-1]["high"] += 100
        atr = _atr(candles, period=14)
        self.assertIsNotNone(atr)
        # The final true-range shock is weighted by 1/14 after Wilder seeding.
        self.assertAlmostEqual(atr, 42.5 + 100.0 / 14.0, places=8)

    def test_dmi_is_computed_and_directional(self):
        rising = _dmi_adx(bars(direction=1))
        falling = _dmi_adx(bars(direction=-1))
        self.assertIsNotNone(rising)
        self.assertGreater(rising["plus_di"], rising["minus_di"])
        self.assertGreater(falling["minus_di"], falling["plus_di"])
        self.assertGreaterEqual(rising["adx"], 0.0)
        self.assertLessEqual(rising["adx"], 100.0)

    def test_confirmed_swing_requires_right_side_bars(self):
        sample = [
            {"high": h, "low": h - 2, "close": h - 1}
            for h in (8, 9, 12, 10)
        ]
        self.assertEqual(_swings(sample, left=2, right=2)[0], [])
        sample.append({"high": 9, "low": 7, "close": 8})
        self.assertEqual(_swings(sample, left=2, right=2)[0], [(2, 12.0)])

    def test_insufficient_history_is_rejected(self):
        with self.assertRaises(ValueError):
            analyze_btc(bars(n=30), bars(), bars())

    def test_result_is_btc_only_and_missing_dvol_is_explicit(self):
        result = analyze_btc(bars(), bars(), bars(), entry=32475, side="LONG")
        self.assertEqual(result["symbol"], "BTCUSDT")
        self.assertIn(result["trend"], ("BULLISH", "BEARISH", "NEUTRAL"))
        self.assertTrue(result["movement"]["dvol_source_required"])

    def test_dvol_expected_move_is_positive(self):
        result = analyze_btc(bars(), bars(), bars(), dvol=55)
        self.assertGreater(result["movement"]["dvol_4h_expected_move"], 0)

    def test_invalid_dvol_values_are_rejected(self):
        for value in (0, -1, 500, float("nan"), float("inf")):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    analyze_btc(bars(), bars(), bars(), dvol=value)

    def test_non_finite_or_inconsistent_ohlc_is_rejected(self):
        bad = bars()
        bad[10]["close"] = math.nan
        with self.assertRaises(ValueError):
            analyze_btc(bad, bars(), bars())
        bad = bars()
        bad[10]["close"] = bad[10]["high"] + 1
        with self.assertRaises(ValueError):
            analyze_btc(bad, bars(), bars())

    def test_negative_atr_buffer_is_rejected(self):
        with self.assertRaises(ValueError):
            analyze_btc(bars(), bars(), bars(), entry=32475, side="LONG", atr_buffer=-0.1)

    def test_invalid_side_is_rejected(self):
        with self.assertRaises(ValueError):
            analyze_btc(bars(), bars(), bars(), entry=32475, side="BUY")


if __name__ == "__main__":
    unittest.main()
