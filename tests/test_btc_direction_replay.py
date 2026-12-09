import unittest

from btc_direction_replay import _score_rows, classify_forward_return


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

    def test_invalid_forward_return_inputs_are_rejected(self):
        for args in ((0, 100, 1, 1), (100, 101, 1, 0), (100, 101, 1, 1, -0.2)):
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    classify_forward_return(*args)


if __name__ == "__main__":
    unittest.main()
