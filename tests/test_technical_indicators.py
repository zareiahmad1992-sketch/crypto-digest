import unittest

from technical_indicators import (
    sma, ema, bollinger_bands, rsi, macd, ichimoku,
    fibonacci_levels, detect_order_blocks, stochastic_oscillator,
)


class TechnicalIndicatorTests(unittest.TestCase):
    def test_sma_and_ema(self):
        self.assertEqual(sma([1, 2, 3, 4], 3), 3.0)
        self.assertIsNone(sma([1], 3))
        self.assertIsNotNone(ema(list(range(1, 40)), 10))

    def test_bollinger_and_rsi(self):
        bands = bollinger_bands([100.0] * 25)
        self.assertEqual(bands["upper"], 100.0)
        self.assertEqual(rsi([float(x) for x in range(20)], 14), 100.0)

    def test_macd_requires_warmup(self):
        self.assertIsNone(macd(list(range(30))))
        self.assertIsNotNone(macd([100 + i * 0.5 for i in range(60)]))

    def test_ichimoku_and_fibonacci(self):
        highs = [float(x + 2) for x in range(60)]
        lows = [float(x) for x in range(60)]
        closes = [float(x + 1) for x in range(60)]
        self.assertEqual(ichimoku(highs, lows, closes)["close_vs_cloud"], "above")
        levels = fibonacci_levels(100, 200)
        self.assertAlmostEqual(levels["0.5"], 150)


    def test_stochastic_detects_closed_bar_exit_from_oversold(self):
        closes = [10.0] * 18 + [50.0] * 4
        highs = [100.0] * len(closes)
        lows = [0.0] * len(closes)
        result = stochastic_oscillator(highs, lows, closes)
        self.assertIsNotNone(result)
        self.assertTrue(result["exiting_oversold"])
        self.assertTrue(result["bullish_cross"])
        self.assertGreater(result["k"], result["d"])
        self.assertGreater(result["k"], 20.0)

    def test_stochastic_requires_warmup_and_equal_lengths(self):
        self.assertIsNone(stochastic_oscillator([2.0] * 18, [0.0] * 18, [1.0] * 18))
        with self.assertRaises(ValueError):
            stochastic_oscillator([2.0] * 20, [0.0] * 19, [1.0] * 20)

    def test_stochastic_flat_range_is_neutral(self):
        result = stochastic_oscillator([10.0] * 22, [10.0] * 22, [10.0] * 22)
        self.assertEqual(result["k"], 50.0)
        self.assertFalse(result["oversold"])
        self.assertFalse(result["overbought"])

    def test_order_block_empty(self):
        self.assertEqual(detect_order_blocks([]), [])


if __name__ == "__main__":
    unittest.main()
