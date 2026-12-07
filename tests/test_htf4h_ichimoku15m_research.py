import unittest
from htf4h_ichimoku15m_research import resample_4h, confirmation_15m

class MultiTimeframeStrategyTests(unittest.TestCase):
    def test_resample_4h_requires_all_sixteen_15m_bars(self):
        rows=[]
        for i in range(16):
            rows.append({"time":i*900000,"open":10+i,"high":12+i,"low":9+i,"close":11+i,"volume":2})
        self.assertEqual(len(resample_4h(rows)),1)
        self.assertEqual(resample_4h(rows)[0]["high"],27)
        self.assertEqual(resample_4h(rows[:-1]),[])

    def test_15m_ichimoku_confirmation_rejects_insufficient_history(self):
        rows=[{"time":i*900000,"open":1,"high":2,"low":0.5,"close":1.5,"volume":1} for i in range(30)]
        ok,ichi=confirmation_15m(rows,29,"LONG")
        self.assertFalse(ok)
        self.assertIsNone(ichi)

if __name__=="__main__":
    unittest.main()
