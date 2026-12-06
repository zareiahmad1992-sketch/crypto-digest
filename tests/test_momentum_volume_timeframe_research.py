import unittest
from momentum_volume_timeframe_research import resample, ema, macd_hist, rsi_values, obv_values, vote_features

def rows(n=100):
    out=[]
    for i in range(n):
        c=100+i*0.2
        out.append({"time":i*900000,"open":c-0.1,"high":c+0.3,"low":c-0.3,
                    "close":c,"volume":100+i})
    return out

class MomentumVolumeResearchTests(unittest.TestCase):
    def test_30m_resample_requires_complete_15m_bars(self):
        source=rows(5)
        result=resample(source,30)
        self.assertEqual(len(result),2)
        self.assertEqual(result[0]["volume"],201)

    def test_ema_warmup(self):
        result=ema([float(x) for x in range(30)],20)
        self.assertIsNone(result[18])
        self.assertIsNotNone(result[19])

    def test_macd_rsi_obv_are_warmed_up(self):
        source=rows(100)
        self.assertIsNotNone(macd_hist(source)[-1])
        self.assertIsNotNone(rsi_values(source)[-1])
        self.assertGreater(obv_values(source)[-1],obv_values(source)[0])

    def test_votes_only_use_indicator_values(self):
        result=vote_features(rows(100))
        self.assertIsNone(result[10]["MACD"])
        self.assertIsNotNone(result[-1]["MACD"])
        self.assertIn(result[-1]["RSI"],(-1,0,1))

if __name__=="__main__": unittest.main()
