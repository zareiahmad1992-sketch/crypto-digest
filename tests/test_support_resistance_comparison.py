import unittest
from unittest.mock import patch

from support_resistance_comparison import _adaptive_levels, _outcome, summarize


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

    def test_adaptive_comparison_uses_nearest_support_and_resistance_only(self):
        history = [{"open": 100, "high": 101, "low": 99,
                    "close": 100, "volume": 10}]
        levels = [
            {"role": "SUPPORT", "status": "ACTIVE", "center": 98,
             "low": 97.8, "high": 98.2},
            {"role": "SUPPORT", "status": "ACTIVE", "center": 90,
             "low": 89.8, "high": 90.2},
            {"role": "SUPPORT", "status": "ACTIVE", "center": 101,
             "low": 100.8, "high": 101.2},
            {"role": "RESISTANCE", "status": "ACTIVE", "center": 102,
             "low": 101.8, "high": 102.2},
            {"role": "RESISTANCE", "status": "ACTIVE", "center": 110,
             "low": 109.8, "high": 110.2},
        ]
        with patch("support_resistance_comparison.detect_support_resistance",
                   return_value={"atr": 1, "levels": levels}):
            atr, selected = _adaptive_levels(history, "30m")
        self.assertEqual(atr, 1)
        self.assertEqual([x["center"] for x in selected], [98, 102])

    def test_summary_keeps_detectors_separate(self):
        rows = [
            {"symbol": "btc_usdt", "timeframe": "30m", "detector": "legacy",
             "role": "SUPPORT", "snapshot_index": 100, "outcome": "REACTION"},
            {"symbol": "btc_usdt", "timeframe": "30m", "detector": "adaptive",
             "role": "SUPPORT", "snapshot_index": 100, "outcome": "BREAK"},
        ]
        result = summarize(rows)
        self.assertEqual(result["all_observations"]["30m"]["legacy"]["reactions"], 1)
        self.assertEqual(result["all_observations"]["30m"]["adaptive"]["breaks"], 1)
        self.assertEqual(result["all_observations"]["1h"]["legacy"]["observations"], 0)
        self.assertEqual(
            result["paired_same_snapshot_role"]["30m"]["legacy"]["matched_snapshots"], 1
        )
        self.assertEqual(
            result["paired_same_snapshot_role"]["30m"]["legacy"]["reaction_rate_on_matched_touches_pct"], 100.0
        )
        self.assertEqual(
            result["paired_same_snapshot_role"]["30m"]["adaptive"]["reaction_rate_on_matched_touches_pct"], 0.0
        )


if __name__ == "__main__":
    unittest.main()
