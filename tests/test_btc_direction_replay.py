import unittest
from unittest.mock import patch

from btc_direction_replay import (
    _chronological_diagnostic_slices,
    _dvol_range_metrics,
    _score_rows,
    classify_forward_return,
    replay_direction,
)


INTERVALS = {"15m": 15 * 60_000, "1h": 60 * 60_000, "4h": 4 * 60 * 60_000}


def make_candles(interval, count, start=1_700_000_000_000):
    step = INTERVALS[interval]
    result = []
    for index in range(count):
        price = 50_000 + index * 0.5
        open_time = start + index * step
        result.append({
            "symbol": "BTCUSDT",
            "source": "binance_usdm",
            "interval": interval,
            "open_time_ms": open_time,
            "close_time_ms": open_time + step - 1,
            "open": price - 1,
            "high": price + 2,
            "low": price - 2,
            "close": price,
            "volume": 1.0,
        })
    return result


class BTCDirectionReplayTests(unittest.TestCase):
    def test_neutral_band_classifies_both_directions_and_neutral(self):
        self.assertEqual(classify_forward_return(100, 102, 1, 1, 0.5)["label"], "BULLISH")
        self.assertEqual(classify_forward_return(100, 98, 1, 1, 0.5)["label"], "BEARISH")
        self.assertEqual(classify_forward_return(100, 100.2, 1, 1, 0.5)["label"], "NEUTRAL")

    def test_neutral_band_scales_with_square_root_of_horizon(self):
        one_hour = classify_forward_return(100, 101, 1, 1, 0.75)
        four_hour = classify_forward_return(100, 101, 1, 4, 0.75)
        self.assertEqual(one_hour["label"], "BULLISH")
        self.assertEqual(four_hour["label"], "NEUTRAL")

    def test_score_rows_counts_directional_precision_and_recall(self):
        rows = [
            {"prediction": "BULLISH", "actual": "BULLISH"},
            {"prediction": "BULLISH", "actual": "NEUTRAL"},
            {"prediction": "BEARISH", "actual": "BEARISH"},
            {"prediction": "NEUTRAL", "actual": "BULLISH"},
        ]
        score = _score_rows(rows)
        self.assertEqual(score["samples"], 4)
        self.assertAlmostEqual(score["exact_three_class_accuracy"], 0.5)
        self.assertAlmostEqual(score["directional_precision"], 2 / 3)
        self.assertAlmostEqual(score["directional_recall"], 2 / 3)
        self.assertEqual(score["confusion_matrix"]["BULLISH"]["NEUTRAL"], 1)

    def test_score_with_no_directional_predictions_is_explicit(self):
        score = _score_rows([
            {"prediction": "NEUTRAL", "actual": "NEUTRAL"},
            {"prediction": "NEUTRAL", "actual": "BEARISH"},
        ])
        self.assertIsNone(score["directional_precision"])
        self.assertEqual(score["directional_recall"], 0.0)

    def test_chronological_slices_are_ordered_and_last_20pct_is_untouched_segment(self):
        rows = []
        for index in range(10):
            rows.append({
                "origin_close_time_ms": 1000 + index,
                "prediction": "BULLISH" if index % 2 == 0 else "NEUTRAL",
                "actual": "BULLISH" if index % 2 == 0 else "NEUTRAL",
            })
        result = _chronological_diagnostic_slices(rows)
        self.assertEqual(result["split_definition"],
                         "chronological 60% / 20% / latest 20%; fixed model, no tuning")
        slices = result["slices"]
        self.assertEqual(slices["earlier_60pct"]["samples"], 6)
        self.assertEqual(slices["middle_20pct"]["samples"], 2)
        self.assertEqual(slices["latest_20pct_holdout"]["samples"], 2)
        self.assertEqual(slices["latest_20pct_holdout"]["start_time_ms"], 1008)
        self.assertEqual(slices["latest_20pct_holdout"]["end_time_ms"], 1009)
        self.assertAlmostEqual(slices["latest_20pct_holdout"]["accuracy_delta_vs_always_neutral"], 0.5)

    def test_dvol_expected_to_realized_ratio_uses_ratio_of_means(self):
        rows = [
            {
                "dvol_expected_move_abs": 1.0,
                "dvol_expected_move_pct": 1.0,
                "absolute_forward_move": 0.1,
                "forward_return_pct": 0.1,
            },
            {
                "dvol_expected_move_abs": 2.0,
                "dvol_expected_move_pct": 2.0,
                "absolute_forward_move": 2.0,
                "forward_return_pct": 2.0,
            },
        ]
        metrics = _dvol_range_metrics(rows)
        self.assertAlmostEqual(metrics["mean_expected_to_realized_ratio"], 1.5 / 1.05)
        self.assertEqual(
            metrics["ratio_definition"],
            "mean expected move percent / mean absolute realized move percent",
        )

    def test_replay_passes_only_closed_higher_timeframe_candles(self):
        candles4 = make_candles("4h", 64)
        candles1 = make_candles("1h", 64 * 4)
        candles15 = make_candles("15m", 64 * 16)
        start = candles15[0]["open_time_ms"]
        dvol_candles = [{
            "source": "deribit_dvol",
            "currency": "BTC",
            "resolution": "3600",
            "open_time_ms": start + i * INTERVALS["1h"],
            "close_time_ms": start + (i + 1) * INTERVALS["1h"] - 1,
            "open_iv_pct": 55.0,
            "high_iv_pct": 56.0,
            "low_iv_pct": 54.0,
            "close_iv_pct": 55.0,
            "input_scale": "percent",
        } for i in range(64 * 4)]
        observed = []

        def fake_analyzer(history4, history1, history15, dvol=None):
            origin_time = history15[-1]["close_time_ms"]
            observed.append((
                history4[-1]["close_time_ms"], history1[-1]["close_time_ms"],
                origin_time, dvol,
            ))
            return {
                "trend": "BULLISH", "trend_4h": "BULLISH", "trend_1h": "NEUTRAL",
                "structure_4h": "BULLISH", "structure_1h": "BEARISH",
                "ema20_4h": 12.0, "ema50_4h": 10.0,
                "ema20_1h": 10.0, "ema50_1h": 11.0,
                "dmi_4h": {"plus_di": 30.0, "minus_di": 10.0},
                "dmi_1h": {"plus_di": 8.0, "minus_di": 15.0},
                "movement": {"atr_1h": 10.0},
            }

        with patch("btc_direction_replay.analyze_btc", side_effect=fake_analyzer):
            result = replay_direction(
                candles4, candles1, candles15, horizons=(1,), rolling_bars=60,
                dvol_candles=dvol_candles,
            )

        metrics = result["results"]["1h"]
        self.assertTrue(metrics["samples"] > 0)
        self.assertIn("always_neutral_baseline_accuracy", metrics)
        self.assertIn("4h_structure_only", metrics["variant_scores"])
        self.assertIn("past_horizon_momentum", metrics["variant_scores"])
        self.assertIn("trend_4h", metrics["stage_diagnostics"])
        self.assertEqual(metrics["dvol_range_calibration"]["available_samples"], metrics["samples"])
        self.assertIsNotNone(metrics["dvol_range_calibration"]["one_sigma_close_coverage"])
        self.assertGreater(metrics["stage_diagnostics"]["trend_4h"]["BULLISH"], 0)
        self.assertTrue(observed)
        for close4, close1, origin, dvol in observed:
            self.assertLessEqual(close4, origin)
            self.assertLessEqual(close1, origin)
            self.assertEqual(dvol, 55.0)
        for row in metrics["rows"]:
            self.assertLessEqual(row["dvol_timestamp_ms"], row["origin_close_time_ms"])
            self.assertGreater(row["dvol_expected_move_abs"], 0)

    def test_invalid_forward_return_inputs_are_rejected(self):
        for args in ((0, 100, 1, 1), (100, 101, 1, 0), (100, 101, 1, 1, -0.2)):
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    classify_forward_return(*args)


if __name__ == "__main__":
    unittest.main()
