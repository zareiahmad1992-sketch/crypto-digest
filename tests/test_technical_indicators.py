import unittest

from technical_indicators import (
    sma, ema, bollinger_bands, rsi, macd, ichimoku,
    fibonacci_levels, detect_order_blocks,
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

    def test_order_block_empty(self):
        self.assertEqual(detect_order_blocks([]), [])


if __name__ == "__main__":
    unittest.main()
