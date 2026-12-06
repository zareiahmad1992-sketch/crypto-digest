import unittest

from futures_alerts import rank_setup_candidates


class CandidateRankingTests(unittest.TestCase):
    def candidate(self, symbol, score, confirmations, volume, age=1, stop=1.0):
        return {
            "symbol": symbol,
            "side": "LONG",
            "trigger_age_min": age,
            "features": {
                "confluence_score": score,
                "confirmation_count": confirmations,
                "vol_ratio": volume,
                "stop_pct": stop,
            },
        }

    def test_best_confluence_wins_and_plan_b_is_attached(self):
        weaker = self.candidate("eth_usdt", 76, 8, 2.0)
        stronger = self.candidate("btc_usdt", 82, 6, 1.6)
        ranked = rank_setup_candidates([weaker, stronger])

        self.assertEqual(ranked[0]["symbol"], "btc_usdt")
        self.assertEqual(ranked[0]["selection_rank"], 1)
        self.assertEqual(ranked[0]["selection_total"], 2)
        self.assertEqual(ranked[0]["plan_b"]["symbol"], "eth_usdt")
        self.assertEqual(ranked[1]["selection_rank"], 2)

    def test_confirmations_break_equal_score_tie(self):
        fewer = self.candidate("sol_usdt", 80, 5, 2.5)
        more = self.candidate("ada_usdt", 80, 7, 1.3)
        ranked = rank_setup_candidates([fewer, more])

        self.assertEqual(ranked[0]["symbol"], "ada_usdt")

    def test_rejected_candidate_never_becomes_plan_b_or_displaces_eligible_rank(self):
        weak = self.candidate("eth_usdt", 99, 9, 3.0)
        weak["display_eligible"] = False
        strong = self.candidate("btc_usdt", 80, 4, 1.5)
        strong["display_eligible"] = True
        ranked = rank_setup_candidates([weak, strong])
        eligible = [row for row in ranked if row["display_eligible"]]
        self.assertEqual(eligible[0]["symbol"], "btc_usdt")
        self.assertEqual(eligible[0]["selection_rank"], 1)
        self.assertEqual(eligible[0]["selection_total"], 1)
        self.assertIsNone(eligible[0]["plan_b"])
        self.assertIsNone(weak["selection_rank"])

    def test_single_candidate_has_no_plan_b(self):
        ranked = rank_setup_candidates([self.candidate("btc_usdt", 80, 7, 1.5)])
        self.assertIsNone(ranked[0]["plan_b"])
        self.assertEqual(ranked[0]["selection_total"], 1)


if __name__ == "__main__":
    unittest.main()
