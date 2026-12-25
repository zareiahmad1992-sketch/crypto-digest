import unittest

from futures_mtf_reversal_research import (
    _alignment, _atr_series, _confirms_rejection, _contiguous,
    _is_zone_rejection, _nearest_active_zone, _rejection_sides,
    _zone_quality_band, _touch_quality_band, _distance_quality_band,
    _market_regime, _volatility_bucket, _quantile, _adx_atr_pct_series,
    _candle_shape, _feature_band, _diagnostic_summary,
    _paired_timing_event_sets,
)


class ReversalResearchTests(unittest.TestCase):
    def setUp(self):
        self.zone = {"low": 99.0, "high": 101.0}
        self.long_rejection = {
            "open": 100.0, "high": 102.0, "low": 98.5,
            "close": 101.5, "volume": 10,
        }
        self.short_rejection = {
            "open": 100.0, "high": 101.5, "low": 98.0,
            "close": 98.5, "volume": 10,
        }

    def test_long_rejection_requires_wick_into_zone_and_close_above(self):
        self.assertTrue(_is_zone_rejection(self.long_rejection, self.zone, "LONG"))
        candle = dict(self.long_rejection, close=100.5)
        self.assertFalse(_is_zone_rejection(candle, self.zone, "LONG"))

    def test_short_rejection_requires_wick_into_zone_and_close_below(self):
        self.assertTrue(_is_zone_rejection(self.short_rejection, self.zone, "SHORT"))
        candle = dict(self.short_rejection, close=99.5)
        self.assertFalse(_is_zone_rejection(candle, self.zone, "SHORT"))

    def test_simultaneous_long_and_short_rejections_are_ambiguous(self):
        zones = {
            "LONG": {"low": 99.0, "high": 100.0},
            "SHORT": {"low": 102.0, "high": 103.0},
        }
        wide_candle = {"open": 101.0, "high": 104.0, "low": 98.0,
                       "close": 101.0, "volume": 10}
        self.assertEqual(_rejection_sides(wide_candle, zones), ["LONG", "SHORT"])

    def test_long_confirmation_breaks_rejection_high_plus_buffer(self):
        confirmation = {"close": 102.03, "high": 102.2, "low": 101.0}
        self.assertTrue(_confirms_rejection(
            self.long_rejection, confirmation, "LONG", 1.0, 0.02
        ))
        confirmation["close"] = 102.02
        self.assertFalse(_confirms_rejection(
            self.long_rejection, confirmation, "LONG", 1.0, 0.02
        ))

    def test_short_confirmation_breaks_rejection_low_minus_buffer(self):
        confirmation = {"close": 97.97, "high": 99.0, "low": 97.8}
        self.assertTrue(_confirms_rejection(
            self.short_rejection, confirmation, "SHORT", 1.0, 0.02
        ))
        confirmation["close"] = 97.98
        self.assertFalse(_confirms_rejection(
            self.short_rejection, confirmation, "SHORT", 1.0, 0.02
        ))

    def test_zone_selection_excludes_broken_and_far_zones(self):
        levels = [
            {"role": "SUPPORT", "status": "BROKEN", "low": 99.0, "high": 100.0},
            {"role": "SUPPORT", "status": "ACTIVE", "low": 90.0, "high": 91.0},
            {"role": "SUPPORT", "status": "ACTIVE", "low": 98.0, "high": 99.0},
        ]
        selected = _nearest_active_zone(levels, "SUPPORT", 100.0, 2.0, 1.0)
        self.assertEqual(selected["low"], 98.0)

    def test_alignment_is_context_not_veto(self):
        self.assertEqual(_alignment("BULLISH", "LONG"), "ALIGNED")
        self.assertEqual(_alignment("BULLISH", "SHORT"), "COUNTERTREND")
        self.assertEqual(_alignment("NEUTRAL", "LONG"), "NEUTRAL")
        self.assertEqual(_alignment("UNKNOWN", "SHORT"), "NEUTRAL")

    def test_contiguous_window_rejects_missing_candle(self):
        rows = [{"time": i * 900_000} for i in range(5)]
        self.assertTrue(_contiguous(rows, 1, 3))
        rows[2]["time"] += 60_000
        self.assertFalse(_contiguous(rows, 1, 3))

    def test_atr_warmup_resets_after_missing_15m_bar(self):
        rows = []
        for i in range(15):
            rows.append({"time": i * 900_000, "open": 100, "high": 102,
                         "low": 99, "close": 101, "volume": 1})
        for i in range(15, 29):
            rows.append({"time": (i + 1) * 900_000, "open": 100, "high": 102,
                         "low": 99, "close": 101, "volume": 1})
        values = _atr_series(rows, 14)
        self.assertGreater(values[14], 0)
        self.assertEqual(values[27], 0)
        self.assertGreater(values[28], 0)

    def test_zone_quality_bands_have_fixed_boundaries(self):
        self.assertEqual(_zone_quality_band(39.99), "WEAK_LT_40")
        self.assertEqual(_zone_quality_band(40), "MID_40_60")
        self.assertEqual(_zone_quality_band(59.99), "MID_40_60")
        self.assertEqual(_zone_quality_band(60), "STRONG_GE_60")

    def test_touch_quality_bands(self):
        self.assertEqual(_touch_quality_band(1), "ONE")
        self.assertEqual(_touch_quality_band(2), "TWO")
        self.assertEqual(_touch_quality_band(3), "THREE_PLUS")

    def test_distance_quality_bands(self):
        self.assertEqual(_distance_quality_band(0.25), "NEAR_LE_025_ATR")
        self.assertEqual(_distance_quality_band(0.5), "MID_025_050_ATR")
        self.assertEqual(_distance_quality_band(0.75), "FAR_050_100_ATR")

    def test_market_regime_uses_fixed_adx_and_directional_structure(self):
        self.assertEqual(_market_regime("BULLISH", 26), "TRENDING_BULLISH")
        self.assertEqual(_market_regime("BEARISH", 25), "TRENDING_BEARISH")
        self.assertEqual(_market_regime("BULLISH", 19.9), "RANGING")
        self.assertEqual(_market_regime("NEUTRAL", 30), "TRANSITION")
        self.assertEqual(_market_regime("BULLISH", None), "UNKNOWN")

    def test_volatility_bucket_applies_frozen_cutoffs(self):
        self.assertEqual(_volatility_bucket(1.0, 1.0, 2.0), "LOW")
        self.assertEqual(_volatility_bucket(1.5, 1.0, 2.0), "MEDIUM")
        self.assertEqual(_volatility_bucket(2.1, 1.0, 2.0), "HIGH")

    def test_quantile_interpolates_without_using_future_data(self):
        self.assertEqual(_quantile([1, 2, 3, 4], 0.5), 2.5)
        self.assertIsNone(_quantile([], 0.5))

    def test_adx_and_atr_percent_require_completed_history(self):
        candles = []
        for i in range(40):
            close = 100 + i * 0.5
            candles.append({
                "time": i * 14_400_000, "open": close - 0.2,
                "high": close + 1, "low": close - 1, "close": close,
                "volume": 100,
            })
        atr_pct, adx = _adx_atr_pct_series(candles, 14)
        self.assertIsNone(adx[26])
        self.assertIsNotNone(adx[27])
        self.assertGreater(atr_pct[27], 0)
        self.assertGreater(adx[27], 25)

    def test_candle_shape_is_directionally_symmetric(self):
        candle = {"open": 10, "high": 12, "low": 8, "close": 11, "volume": 1}
        long = _candle_shape(candle, "LONG", 2, "x")
        short = _candle_shape(candle, "SHORT", 2, "x")
        self.assertEqual(long["x_range_atr"], short["x_range_atr"])
        self.assertEqual(long["x_body_ratio"], short["x_body_ratio"])
        self.assertAlmostEqual(long["x_directional_close"], 1 - short["x_directional_close"])
        self.assertAlmostEqual(long["x_directional_wick_ratio"], 0.50)
        self.assertAlmostEqual(short["x_directional_wick_ratio"], 0.25)

    def test_feature_band_boundaries_are_fixed(self):
        self.assertEqual(_feature_band(0.69, [0.7, 0.9], ["WEAK", "MID", "STRONG"]), "WEAK")
        self.assertEqual(_feature_band(0.7, [0.7, 0.9], ["WEAK", "MID", "STRONG"]), "MID")
        self.assertEqual(_feature_band(0.9, [0.7, 0.9], ["WEAK", "MID", "STRONG"]), "STRONG")
        self.assertEqual(_feature_band(None, [0.7, 0.9], ["WEAK", "MID", "STRONG"]), "UNKNOWN")


    def test_excursion_excludes_exit_and_post_exit_candles(self):
        from futures_mtf_reversal_research import _pre_exit_excursion
        rows = [
            {"high": 100, "low": 100},
            {"high": 101, "low": 99},
            {"high": 103, "low": 98},
            {"high": 110, "low": 90},
            {"high": 200, "low": 1},
        ]
        long = _pre_exit_excursion(rows, 1, 3, "LONG", 100, 1)
        short = _pre_exit_excursion(rows, 1, 3, "SHORT", 100, 1)
        self.assertEqual(long, {"mfe_r": 3.0, "mae_r": 2.0, "excursion_bars": 2})
        self.assertEqual(short, {"mfe_r": 2.0, "mae_r": 3.0, "excursion_bars": 2})

    def test_immediate_exit_has_no_completed_pre_exit_excursion_bars(self):
        from futures_mtf_reversal_research import _pre_exit_excursion
        rows = [{"high": 105, "low": 95}]
        self.assertEqual(
            _pre_exit_excursion(rows, 0, 0, "LONG", 100, 1),
            {"mfe_r": 0.0, "mae_r": 0.0, "excursion_bars": 0},
        )

    def test_diagnostic_summary_reports_excursions_without_changing_pnl(self):
        trade = {
            "net_r": -0.2, "gross_r": -0.05, "risk_per_unit": 1,
            "fees_per_unit": 0.1, "funding_cost_per_unit": 0,
            "funding_complete": True, "funding_events": 0, "outcome": "STOP",
            "mfe_r": 0.6, "mae_r": 0.7,
        }
        result = _diagnostic_summary([trade])
        self.assertEqual(result["gross_r_avg"], -0.05)
        self.assertEqual(result["net_r_avg"], -0.2)
        self.assertEqual(result["avg_mfe_r"], 0.6)
        self.assertEqual(result["avg_mae_r"], 0.7)
        self.assertEqual(result["mfe_at_least_0_5r_pct"], 100.0)


    def test_paired_timing_cohort_purges_split_crossers_and_marks_same_events(self):
        events = [
            {"symbol": "A", "rejection_time": 900, "confirmation_time": 915,
             "atr_at_rejection": 2.0, "atr_at_confirmation": 3.0, "period": "development_60d"},
            {"symbol": "B", "rejection_time": 990, "confirmation_time": 1005,
             "atr_at_rejection": 2.0, "atr_at_confirmation": 3.0, "period": "out_of_sample_30d"},
            {"symbol": "C", "rejection_time": 1000, "confirmation_time": 1015,
             "atr_at_rejection": 4.0, "atr_at_confirmation": 5.0, "period": "out_of_sample_30d"},
        ]
        immediate, confirmed, purged = _paired_timing_event_sets(events, split_ms=1000)
        self.assertEqual(purged, 1)
        self.assertEqual(len(immediate), 2)
        self.assertEqual(len(confirmed), 2)
        self.assertEqual(immediate[0]["confirmation_time"], 900)
        self.assertEqual(immediate[0]["atr_at_confirmation"], 2.0)
        self.assertEqual(confirmed[0]["confirmation_time"], 915)
        self.assertEqual(confirmed[0]["atr_at_confirmation"], 2.0)
        self.assertEqual(immediate[1]["confirmation_time"], 1000)
        self.assertEqual(immediate[1]["entry_method"], "paired_immediate_after_rejection")
        self.assertEqual(confirmed[1]["entry_method"], "paired_confirmed_next_open")

    def test_invalid_side_raises(self):
        with self.assertRaises(ValueError):
            _is_zone_rejection(self.long_rejection, self.zone, "BUY")
        with self.assertRaises(ValueError):
            _confirms_rejection(self.long_rejection, {"close": 103}, "BUY", 1.0)


if __name__ == "__main__":
    unittest.main()
