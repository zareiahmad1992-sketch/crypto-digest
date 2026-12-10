import unittest

from support_resistance_comparison import _outcome, summarize


class ComparisonTests(unittest.TestCase):
    def test_support_reaction_is_labeled_from_future_candles(self):
        level = {"role": "SUPPORT", "center": 100, "low": 99, "high": 101}
        future = [
            {"open": 100, "high": 101, "low": 99.5, "close": 100, "volume": 10},
            {"open": 101, "high": 102, "low": 100, "close": 101, "volume": 10},
            {"open": 102, "high": 103, "low": 101, "close": 102, "volume": 10},
        ]
        self.assertEqual(_outcome(level, future, 1), "REACTION")

    def test_support_break_requires_two_closes(self):
        level = {"role": "SUPPORT", "center": 100, "low": 99, "high": 101}
        future = [
            {"open": 98, "high": 100.5, "low": 97, "close": 98, "volume": 10},
            {"open": 98, "high": 98.5, "low": 97, "close": 98, "volume": 10},
        ]
        self.assertEqual(_outcome(level, future, 1), "BREAK")

    def test_summary_keeps_detectors_separate(self):
        rows = [
            {"timeframe": "30m", "detector": "legacy", "outcome": "REACTION"},
            {"timeframe": "30m", "detector": "adaptive", "outcome": "BREAK"},
        ]
        result = summarize(rows)
        self.assertEqual(result["30m"]["legacy"]["reactions"], 1)
        self.assertEqual(result["30m"]["adaptive"]["breaks"], 1)
        self.assertEqual(result["1h"]["legacy"]["observations"], 0)


if __name__ == "__main__":
    unittest.main()
