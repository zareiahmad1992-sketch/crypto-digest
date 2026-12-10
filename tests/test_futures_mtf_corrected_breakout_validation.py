import unittest

from futures_mtf_corrected_breakout_validation import _symmetric_outcome


class CorrectedBreakoutOutcomeTests(unittest.TestCase):
    def test_long_target_and_stop_are_symmetric(self):
        entry, atr = 100.0, 2.0
        self.assertEqual(
            _symmetric_outcome("LONG", entry, atr, [{"high": 102.1, "low": 100.2}]),
            "TARGET",
        )
        self.assertEqual(
            _symmetric_outcome("LONG", entry, atr, [{"high": 101.0, "low": 97.9}]),
            "STOP",
        )

    def test_short_target_and_stop_are_symmetric(self):
        entry, atr = 100.0, 2.0
        self.assertEqual(
            _symmetric_outcome("SHORT", entry, atr, [{"high": 99.0, "low": 97.9}]),
            "TARGET",
        )
        self.assertEqual(
            _symmetric_outcome("SHORT", entry, atr, [{"high": 102.1, "low": 99.0}]),
            "STOP",
        )

    def test_same_candle_touching_both_barriers_is_ambiguous(self):
        self.assertEqual(
            _symmetric_outcome("LONG", 100.0, 2.0, [{"high": 101.1, "low": 98.9}]),
            "AMBIGUOUS",
        )

    def test_outcome_begins_with_supplied_post_confirmation_candles(self):
        # The evaluator receives only candles after confirmation; a move on
        # the confirmation candle itself is therefore never counted.
        self.assertEqual(
            _symmetric_outcome("LONG", 100.0, 2.0, [{"high": 100.5, "low": 99.5}]),
            "UNRESOLVED",
        )


if __name__ == "__main__":
    unittest.main()
