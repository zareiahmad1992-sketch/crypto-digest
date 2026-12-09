import unittest

from simple_mtf_strategy import aligned_direction, order_block_target


class SimpleMultiTimeframeTests(unittest.TestCase):
    def test_long_requires_all_four_trend_checks_bullish(self):
        self.assertEqual(aligned_direction("BULLISH", "BULLISH", "BULLISH", "BULLISH"), "BULLISH")

    def test_short_requires_all_four_trend_checks_bearish(self):
        self.assertEqual(aligned_direction("BEARISH", "BEARISH", "BEARISH", "BEARISH"), "BEARISH")

    def test_mixed_or_unknown_trend_blocks_entry(self):
        self.assertIsNone(aligned_direction("BULLISH", "BULLISH", "BEARISH", "BULLISH"))
        self.assertIsNone(aligned_direction("BULLISH", "UNKNOWN", "BULLISH", "BULLISH"))

    def test_long_target_is_near_edge_of_bearish_order_block(self):
        self.assertEqual(order_block_target({"low": 105, "high": 108}, "LONG"), 105.0)

    def test_short_target_is_near_edge_of_bullish_order_block(self):
        self.assertEqual(order_block_target({"low": 92, "high": 95}, "SHORT"), 95.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
