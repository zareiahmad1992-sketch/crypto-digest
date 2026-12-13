import unittest
from unittest.mock import patch

from support_resistance_walk_forward import _label, walk_forward_evaluate


def candle(price=100):
    return {"open": price, "high": price + 1, "low": price - 1,
            "close": price, "volume": 100}


class WalkForwardTests(unittest.TestCase):
    def test_support_reaction_is_labeled_from_future_touch(self):
        level = {"role": "SUPPORT", "center": 100, "low": 99,
                 "high": 101}
        future = [candle(100), candle(101), candle(102)]
        result = _label(level, future, 3, 1, 0.5, 0.2, 2)
        self.assertEqual(result["outcome"], "REACTION")
        self.assertEqual(result["first_touch"], 1)

    def test_support_break_requires_consecutive_closes(self):
        level = {"role": "SUPPORT", "center": 100, "low": 99,
                 "high": 101}
        future = [
            {"open": 98, "high": 98.5, "low": 97, "close": 98, "volume": 100},
            {"open": 98, "high": 98.5, "low": 97, "close": 98, "volume": 100},
        ]
        result = _label(level, future, 2, 1, 0.5, 0.2, 2)
        self.assertEqual(result["outcome"], "BREAK")

    def test_detector_receives_only_prefix_and_unfinished_horizon_is_excluded(self):
        rows = [candle() for _ in range(20)]
        seen_lengths = []

        def fake_detector(prefix, **kwargs):
            seen_lengths.append(len(prefix))
            return {
                "atr": 1,
                "levels": [{
                    "role": "SUPPORT", "status": "ACTIVE", "center": 100,
                    "low": 99, "high": 101, "distance_atr": 0.1,
                }],
            }

        with patch("support_resistance_walk_forward.detect_support_resistance",
                   side_effect=fake_detector):
            result = walk_forward_evaluate(
                rows, start_index=5, horizon=2, detector_kwargs={}
            )

        self.assertEqual(seen_lengths, list(range(6, 19)))
        self.assertEqual(result["snapshots"], 13)
        self.assertTrue(all(x["snapshot_index"] + 2 < len(rows)
                            for x in result["observations"]))


if __name__ == "__main__":
    unittest.main()
