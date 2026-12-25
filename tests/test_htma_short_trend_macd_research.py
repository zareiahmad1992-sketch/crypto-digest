import unittest
from htma_short_trend_macd_research import ema, indicators, simulate, summarize, fetch_historical_candles

class ShortResearchTests(unittest.TestCase):
    def candles(self, closes):
        return [{"timestamp_ms":i*3600000,"open":p,"high":p+0.4,"low":p-0.4,
                 "close":p,"volume":1} for i,p in enumerate(closes)]

    def test_historical_fetch_paginates_without_overlap(self):
        step=3600000
        base=1700000000000-(1700000000000%step)
        rows=[{"s":"btc_usdt","t":base+i*step,"o":"100","h":"101","l":"99","c":"100","a":"1"}
              for i in range(24)]
        calls=[]
        def fake_fetch(url, params):
            calls.append(dict(params))
            start=params["startTime"]
            selected=[r for r in rows if start <= r["t"] <= params["endTime"]]
            return {"returnCode":0,"result":selected[:params["limit"]]}
        result=fetch_historical_candles("btc_usdt","1h",1,3,fake_fetch,now_ms=base+24*step)
        self.assertEqual(len(result),24)
        self.assertEqual(len(calls),8)
        self.assertEqual([x["startTime"] for x in calls],[base+i*3*step for i in range(8)])
        self.assertEqual(len({x["timestamp_ms"] for x in result}),24)

    def test_ema_has_stable_seed_and_length(self):
        out=ema([1,2,3,4],2)
        self.assertEqual(len(out),4)
        self.assertEqual(out[0],1)
        self.assertGreater(out[-1],out[-2])

    def test_indicator_arrays_match_candle_count(self):
        rows=self.candles([200-i*0.2 for i in range(250)])
        result=indicators(rows)
        self.assertEqual(len(result["trend_bear"]),len(rows))
        self.assertEqual(len(result["macd_bear"]),len(rows))

    def test_summary_handles_empty_and_losses(self):
        self.assertEqual(summarize([])["trades"],0)
        s=summarize([{"net_r":1.0},{"net_r":-0.5}])
        self.assertEqual(s["trades"],2)
        self.assertAlmostEqual(s["net_r"],0.5)

    def test_simulator_does_not_enter_without_signal(self):
        rows=self.candles([100,99,98,97,96])
        self.assertEqual(simulate(rows,[None]*len(rows)),[])

if __name__=="__main__":
    unittest.main()
