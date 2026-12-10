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

    def test_empty_summary_has_no_division_errors(self):
        self.assertEqual(_finalize_summary({}), {})


if __name__ == "__main__":
    unittest.main()
