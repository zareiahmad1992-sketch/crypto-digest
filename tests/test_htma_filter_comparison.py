import unittest
from htma_filter_comparison import adx_wilder, htf_gate

class FilterResearchTests(unittest.TestCase):
    def test_adx_wilder_warmup(self):
        rows=[{"high":10+i,"low":8+i,"close":9+i} for i in range(40)]
        values=adx_wilder(rows,14)
        self.assertTrue(all(x is None for x in values[:27]))
        self.assertIsNotNone(values[27])
        self.assertGreaterEqual(values[27],0)
        self.assertLessEqual(values[27],100)

    def test_htf_no_unclosed_candle_leakage(self):
        ltf=[{"time":0},{"time":3600000},{"time":7200000},{"time":10800000}]
        htf=[{"time":0}]
        got=htf_gate(ltf,htf,[2.0],[1.0],3600000,14400000)
        self.assertEqual(got,[0,0,0,1])

    def test_htf_switches_only_after_new_4h_candle_closes(self):
        ltf=[{"time":10800000},{"time":14400000},{"time":25200000}]
        htf=[{"time":0},{"time":14400000}]
        got=htf_gate(ltf,htf,[2.0,1.0],[1.0,2.0],3600000,14400000)
        self.assertEqual(got,[1,1,-1])

if __name__=="__main__": unittest.main()
