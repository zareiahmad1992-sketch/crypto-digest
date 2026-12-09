import unittest

from integrated_v5_fib_research import two_of_three_votes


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
