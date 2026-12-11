import unittest

from futures_mtf_corrected_breakout_validation import _atr_series, _has_contiguous_15m, _is_confirmed_cross, _symmetric_outcome
import support_resistance_backtest as market_data


class CorrectedBreakoutOutcomeTests(unittest.TestCase):
    def test_precomputed_atr_matches_reference_at_each_index(self):
        rows = []
        for i in range(50):
            close = 100.0 + i * 0.2
            rows.append({"open": close, "high": close + 1.0 + (i % 3) * 0.1,
                         "low": close - 0.8, "close": close, "volume": 1.0})
        values = _atr_series(rows, 14)
        for i in range(14, len(rows)):
            self.assertAlmostEqual(values[i], market_data.atr(rows[:i + 1], 14), places=10)

    def test_missing_15m_candle_invalidates_window(self):
        rows = [{"time": 0}, {"time": 900_000}, {"time": 2_700_000}]
        self.assertTrue(_has_contiguous_15m(rows, 0, 2))
        self.assertFalse(_has_contiguous_15m(rows, 0, 3))

    def test_long_requires_fresh_cross_and_two_closes(self):
        self.assertTrue(_is_confirmed_cross("LONG", 99.0, 100.2, 100.3, 100.0))
        self.assertFalse(_is_confirmed_cross("LONG", 100.1, 100.2, 100.3, 100.0))
        self.assertFalse(_is_confirmed_cross("LONG", 99.0, 99.8, 100.3, 100.0))

    def test_short_requires_fresh_cross_and_two_closes(self):
        self.assertTrue(_is_confirmed_cross("SHORT", 101.0, 99.8, 99.7, 100.0))
        self.assertFalse(_is_confirmed_cross("SHORT", 99.9, 99.8, 99.7, 100.0))
        self.assertFalse(_is_confirmed_cross("SHORT", 101.0, 100.2, 99.7, 100.0))

    def test_long_target_and_stop_are_symmetric(self):
        entry, atr = 100.0, 2.0
        self.assertEqual(
            _symmetric_outcome("LONG", entry, atr, [{"high": 102.1, "low": 100.2}]),
            "TARGET",
        )
        self.assertEqual(
            _symmetric_outcome("LONG", entry, atr, [{"high": 100.8, "low": 97.9}]),
            "STOP",
        )

    def test_short_target_and_stop_are_symmetric(self):
        entry, atr = 100.0, 2.0
        self.assertEqual(
            _symmetric_outcome("SHORT", entry, atr, [{"high": 99.0, "low": 97.9}]),
            "TARGET",
        )
        self.assertEqual(
            _symmetric_outcome("SHORT", entry, atr, [{"high": 102.1, "low": 99.2}]),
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

    def test_directional_close_location_is_orientation_normalized(self):
        long_candle = {"open": 100.0, "high": 102.0, "low": 99.0, "close": 101.8}
        short_candle = {"open": 100.0, "high": 101.0, "low": 98.0, "close": 98.2}
        long_location = (long_candle["close"] - long_candle["low"]) / (long_candle["high"] - long_candle["low"])
        short_location = 1.0 - (short_candle["close"] - short_candle["low"]) / (short_candle["high"] - short_candle["low"])
        self.assertGreaterEqual(long_location, 0.75)
        self.assertGreaterEqual(short_location, 0.75)


if __name__ == "__main__":
    unittest.main()
