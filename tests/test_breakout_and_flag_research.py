import unittest

from breakout_confirmation import classify_level_breakout
from flag_pattern_research import evaluate_flag_pattern, scan_flag_candidates


def candle(close, high=None, low=None):
    return {"open": close, "high": close if high is None else high,
            "low": close if low is None else low, "close": close, "volume": 100}


class BreakoutConfirmationTests(unittest.TestCase):
    def test_requires_consecutive_closes_beyond_atr_buffer(self):
        rows = [candle(10.6), candle(10.2), candle(10.7)]
        result = classify_level_breakout(rows, {"low": 10.0, "high": 10.4}, 1.0)
        self.assertEqual(result["status"], "WAIT")

    def test_marks_confirmed_breakout_and_retest(self):
        rows = [candle(10.0), candle(10.6), candle(10.7),
                candle(10.55, high=10.8, low=10.35)]
        result = classify_level_breakout(rows, {"low": 10.0, "high": 10.4}, 1.0)
        self.assertEqual(result["status"], "CONFIRMED_RETESTED")
        self.assertEqual(result["retest_index"], 3)
        self.assertAlmostEqual(result["atr"], 1.0)

    def test_downside_break_uses_support_lower_edge(self):
        rows = [candle(9.4), candle(9.3)]
        result = classify_level_breakout(
            rows, {"low": 9.8, "high": 10.0}, 1.0, direction="DOWN"
        )
        self.assertEqual(result["status"], "CONFIRMED_UNRETESTED")

    def test_invalid_zone_rejected(self):
        with self.assertRaises(ValueError):
            classify_level_breakout([], {"low": 11, "high": 10}, 1)


class FlagPatternResearchTests(unittest.TestCase):
    def test_bull_flag_measured_move_after_closed_breakout(self):
        rows = [candle(100), candle(105), candle(110), candle(115)]
        rows += [
            candle(114, high=116, low=112),
            candle(113, high=115, low=111),
            candle(112, high=114, low=110),
            candle(111, high=113, low=109),
            candle(110, high=112, low=108),
            candle(117, high=118, low=110),
        ]
        result = evaluate_flag_pattern(rows, 0, 3, 4, atr=1.0)
        self.assertEqual(result["status"], "BREAKOUT_CONFIRMED")
        self.assertAlmostEqual(result["pole_height"], 15.0)
        self.assertAlmostEqual(result["measured_move_target"], 132.0)

    def test_bounded_scanner_finds_confirmed_4h_flag(self):
        rows = [candle(100), candle(105), candle(110), candle(115)]
        rows += [
            candle(114, high=116, low=112),
            candle(113, high=115, low=111),
            candle(112, high=114, low=110),
            candle(111, high=113, low=109),
            candle(110, high=112, low=108),
            candle(117, high=118, low=110),
        ]
        results = scan_flag_candidates(rows, direction="BULLISH", atr=1.0)
        self.assertTrue(results)
        self.assertEqual(results[0]["status"], "BREAKOUT_CONFIRMED")
        self.assertGreaterEqual(results[0]["pole_bars"], 2)
        self.assertGreaterEqual(results[0]["flag_start_index"], 4)

    def test_wrong_direction_pole_rejected(self):
        rows = [candle(110), candle(105), candle(100)] + [candle(99)] * 5
        result = evaluate_flag_pattern(rows, 0, 2, 3, direction="BULLISH")
        self.assertEqual(result["status"], "REJECTED")

    def test_requires_sufficient_flag_bars(self):
        rows = [candle(100), candle(110), candle(111), candle(110)]
        result = evaluate_flag_pattern(rows, 0, 1, 2)
        self.assertEqual(result["status"], "INSUFFICIENT_FLAG_BARS")


if __name__ == "__main__":
    unittest.main()
