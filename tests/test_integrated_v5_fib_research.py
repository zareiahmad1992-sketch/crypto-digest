import unittest

from integrated_v5_fib_research import (
    two_of_three_votes, entry_distance_metrics, train_entry_distance_summary,
    within_first_touch_confirmation_window, full_trade_horizon_within_cutoff,
    study_boundaries, FROZEN_FORWARD_START_MS,
)


class IntegratedFibResearchTests(unittest.TestCase):
    def test_two_of_three_confirmation_accepts_any_two_votes(self):
        self.assertTrue(two_of_three_votes({
            "PULLBACK_LONG": True,
            "BREAKOUT_LONG": True,
            "VOLUME_LONG": False,
        }, "LONG"))
        self.assertTrue(two_of_three_votes({
            "PULLBACK_SHORT": False,
            "BREAKOUT_SHORT": True,
            "VOLUME_SHORT": True,
        }, "SHORT"))
        self.assertTrue(two_of_three_votes({
            "PULLBACK_LONG": True,
            "BREAKOUT_LONG": True,
            "VOLUME_LONG": True,
        }, "LONG"))

    def test_forward_only_bounds_start_exactly_at_freeze_and_do_not_resplit(self):
        freeze = FROZEN_FORWARD_START_MS
        end = freeze + 9 * 86_400_000
        start, split = study_boundaries(292, end, forward_only=True)
        self.assertEqual(start, freeze)
        self.assertEqual(split, freeze)

    def test_historical_study_keeps_original_chronological_60_40_split(self):
        end = 1_796_774_400_000
        start, split = study_boundaries(292, end)
        self.assertEqual(start, end - 292 * 86_400_000)
        self.assertEqual(split, start + int((end - start) * 0.6))

    def test_forward_only_requires_explicit_start_and_valid_window(self):
        with self.assertRaises(ValueError):
            study_boundaries(292, FROZEN_FORWARD_START_MS, forward_only=True)
        with self.assertRaises(ValueError):
            study_boundaries(
                292, FROZEN_FORWARD_START_MS + 1_000,
                forward_start_ms=FROZEN_FORWARD_START_MS + 1, forward_only=True,
            )
        with self.assertRaises(ValueError):
            study_boundaries(
                292, 2_000_000, forward_start_ms=1_000, forward_only=False,
            )

    def test_trade_horizon_must_finish_before_split_boundary(self):
        entry = 1_000_000
        self.assertTrue(full_trade_horizon_within_cutoff(entry, entry + 48 * 3_600_000))
        self.assertFalse(full_trade_horizon_within_cutoff(entry, entry + 48 * 3_600_000 - 1))
        self.assertFalse(full_trade_horizon_within_cutoff(entry, entry - 1))

    def test_first_touch_confirmation_window_includes_touch_and_next_bar_only(self):
        self.assertTrue(within_first_touch_confirmation_window(900000, 900000))
        self.assertTrue(within_first_touch_confirmation_window(900000, 1800000))
        self.assertFalse(within_first_touch_confirmation_window(900000, 2700000))
        self.assertFalse(within_first_touch_confirmation_window(900000, 0))
        self.assertFalse(within_first_touch_confirmation_window(None, 900000))

    def test_entry_distance_metrics_are_directional_for_long_and_short(self):
        long_metrics = entry_distance_metrics(
            103.0, 101.0, {"low": 98.0, "high": 102.0}, "LONG", 2.0,
        )
        short_metrics = entry_distance_metrics(
            97.0, 99.0, {"low": 98.0, "high": 102.0}, "SHORT", 2.0,
        )
        self.assertAlmostEqual(long_metrics["entry_edge_distance_atr"], 0.5)
        self.assertAlmostEqual(long_metrics["entry_edge_signed_distance_atr"], 0.5)
        self.assertAlmostEqual(long_metrics["signal_close_edge_signed_distance_atr"], -0.5)
        self.assertAlmostEqual(short_metrics["entry_edge_distance_atr"], 0.5)
        self.assertAlmostEqual(short_metrics["entry_edge_signed_distance_atr"], 0.5)
        self.assertAlmostEqual(short_metrics["signal_close_edge_signed_distance_atr"], -0.5)

    def test_train_summary_buckets_only_supplied_train_rows(self):
        rows = [
            {"symbol": "btc_usdt", "side": "LONG", "entry_edge_distance_atr": 0.2,
             "entry_distance_pass": True, "prior_touch_to_signal_bars": 2.0,
             "ob_age_at_signal_bars": 5.0},
            {"symbol": "eth_usdt", "side": "SHORT", "entry_edge_distance_atr": 0.8,
             "entry_distance_pass": False, "prior_touch_to_signal_bars": 4.0,
             "ob_age_at_signal_bars": 9.0},
        ]
        summary = train_entry_distance_summary(rows)
        self.assertEqual(summary["sample_n"], 2)
        self.assertEqual(summary["current_0_5_atr_pass_n"], 1)
        self.assertEqual(summary["distance_buckets_atr"]["<=0.25"], 1)
        self.assertEqual(summary["distance_buckets_atr"]["0.50-1.00"], 1)

    def test_first_touch_on_signal_bar_summary_records_zero_lag(self):
        rows = [{
            "touch_context": "FIRST_TOUCH_ON_SIGNAL_BAR",
            "symbol": "btc_usdt", "side": "LONG",
            "entry_edge_distance_atr": 0.35, "entry_distance_pass": True,
            "prior_touch_to_signal_bars": 0.0, "ob_age_at_signal_bars": 4.0,
        }]
        summary = train_entry_distance_summary(rows)
        self.assertEqual(summary["sample_n"], 1)
        self.assertEqual(summary["current_0_5_atr_pass_n"], 1)
        self.assertEqual(summary["mean_prior_touch_to_signal_bars"], 0.0)

    def test_two_of_three_confirmation_rejects_only_one_or_wrong_side(self):
        self.assertFalse(two_of_three_votes({
            "PULLBACK_LONG": True,
            "BREAKOUT_LONG": False,
            "VOLUME_LONG": False,
        }, "LONG"))
        self.assertFalse(two_of_three_votes({
            "PULLBACK_LONG": True,
            "BREAKOUT_LONG": True,
            "VOLUME_LONG": False,
        }, "SHORT"))
        self.assertFalse(two_of_three_votes({}, "LONG"))


if __name__ == "__main__":
    unittest.main()
