import unittest

from iran_arbitrage_engine import _consensus, calc_bubble_pct


class IranArbitrageQualityTests(unittest.TestCase):
    def test_consensus_rejects_source_disagreement(self):
        price, quality = _consensus([100.0, 104.0], 1.5, 2)
        self.assertEqual(price, 0.0)
        self.assertEqual(quality["status"], "SOURCE_DISAGREEMENT")

    def test_consensus_requires_two_sources(self):
        price, quality = _consensus([100.0], 1.5, 2)
        self.assertEqual(price, 0.0)
        self.assertEqual(quality["status"], "INSUFFICIENT_SOURCES")

    def test_consensus_returns_median_when_sources_agree(self):
        price, quality = _consensus([100.0, 100.5, 100.2], 1.5, 2)
        self.assertAlmostEqual(price, 100.2)
        self.assertEqual(quality["status"], "CONSENSUS")

    def test_bubble_uses_intrinsic_value_as_denominator(self):
        self.assertAlmostEqual(calc_bubble_pct(110.0, 100.0), 10.0)


if __name__ == "__main__":
    unittest.main()
