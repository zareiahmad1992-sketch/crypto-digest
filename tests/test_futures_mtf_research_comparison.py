import unittest

from futures_mtf_research_comparison import summarize


class FuturesMtfResearchMetricsTests(unittest.TestCase):
    def test_breakout_and_flag_rates_exclude_ambiguous_and_unresolved(self):
        events = [
            {"group": "breakout_confirmed_retested", "outcome": "FOLLOW_THROUGH"},
            {"group": "breakout_confirmed_retested", "outcome": "FAILED"},
            {"group": "breakout_confirmed_retested", "outcome": "AMBIGUOUS"},
            {"group": "breakout_confirmed_retested", "outcome": "UNRESOLVED"},
            {"group": "flag_breakout_confirmed", "outcome": "TARGET_REACHED"},
            {"group": "flag_breakout_confirmed", "outcome": "INVALIDATED"},
            {"group": "flag_breakout_confirmed", "outcome": "UNRESOLVED"},
        ]
        metrics = summarize(events)
        self.assertEqual(metrics["breakout_confirmed_retested"]["resolved"], 2)
        self.assertEqual(
            metrics["breakout_confirmed_retested"]["success_rate_of_resolved_pct"], 50.0
        )
        self.assertEqual(metrics["flag_breakout_confirmed"]["resolved"], 2)
        self.assertEqual(metrics["flag_breakout_confirmed"]["success_rate_of_resolved_pct"], 50.0)

    def test_empty_resolved_group_has_no_percentage(self):
        metrics = summarize([
            {"group": "flag_breakout_confirmed", "outcome": "UNRESOLVED"}
        ])
        self.assertIsNone(metrics["flag_breakout_confirmed"]["success_rate_of_resolved_pct"])


if __name__ == "__main__":
    unittest.main()
