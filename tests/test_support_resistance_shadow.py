import unittest

from support_resistance_shadow import _finalize_summary, _record_label


class ShadowMetricsTests(unittest.TestCase):
    def test_summary_uses_touch_denominator(self):
        summary = {}
        item = {"detector": "adaptive", "timeframe": "30m", "role": "SUPPORT"}
        _record_label(summary, item, {
            "touched": True, "outcome": "REACTION"
        })
        _record_label(summary, item, {
            "touched": True, "outcome": "BREAK"
        })
        _record_label(summary, item, {
            "touched": False, "outcome": "NO_TOUCH"
        })
        result = _finalize_summary(summary)["adaptive|30m|SUPPORT"]
        self.assertEqual(result["observations"], 3)
        self.assertEqual(result["touched_observations"], 2)
        self.assertEqual(result["reactions"], 1)
        self.assertEqual(result["breaks"], 1)
        self.assertEqual(result["no_touch"], 1)
        self.assertEqual(result["reaction_rate_on_touches"], 0.5)

    def test_nearest_levels_exclude_crossed_support_and_resistance(self):
        from support_resistance_shadow import _nearest_by_role

        levels = [
            {"role": "SUPPORT", "status": "ACTIVE", "center": 101,
             "low": 100, "high": 102, "distance_atr": 0.1},
            {"role": "SUPPORT", "status": "ACTIVE", "center": 99,
             "low": 98, "high": 100, "distance_atr": 0.2},
            {"role": "RESISTANCE", "status": "ACTIVE", "center": 99,
             "low": 98, "high": 100, "distance_atr": 0.1},
            {"role": "RESISTANCE", "status": "ACTIVE", "center": 103,
             "low": 102, "high": 104, "distance_atr": 0.3},
        ]
        selected = _nearest_by_role(levels, 100)
        self.assertEqual(selected["SUPPORT"]["center"], 99)
        self.assertEqual(selected["RESISTANCE"]["center"], 103)

    def test_empty_summary_has_no_division_errors(self):
        self.assertEqual(_finalize_summary({}), {})


if __name__ == "__main__":
    unittest.main()
