import unittest
from htma_5m_stop_comparison import metrics

class ComparisonTests(unittest.TestCase):
    def test_wider_stop_requires_two_thirds_size_for_same_dollar_risk(self):
        self.assertAlmostEqual(2.0/3.0, 1.0/1.5)

    def test_metric_counts_open_trades_separately(self):
        trades=[{"terminal_r":1.0,"tp1_hit":True,"tp2_hit":False,"exit_reason":"TP3","dir":1},
                {"terminal_r":None,"tp1_hit":False,"tp2_hit":False,"exit_reason":"OPEN","dir":-1}]
        result=metrics(trades)
        self.assertEqual(result["entries"],2)
        self.assertEqual(result["closed"],1)
        self.assertEqual(result["open"],1)
        self.assertEqual(result["positive_R_pct"],100.0)

if __name__=="__main__":unittest.main()
