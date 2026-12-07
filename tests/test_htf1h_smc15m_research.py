import unittest
from htf1h_smc15m_research import resample_1h, zone_touched
from strategy_experiments import simulate_custom

class Htf1hSmcTests(unittest.TestCase):
    def test_resample_only_complete_four_15m_bars(self):
        rows=[]
        for i in range(4):
            rows.append({"time":i*900000,"open":10+i,"high":12+i,"low":9+i,"close":11+i,"volume":2})
        self.assertEqual(len(resample_1h(rows)),1)
        self.assertEqual(resample_1h(rows)[0]["high"],15)
        self.assertEqual(resample_1h(rows[:-1]),[])

    def test_zone_touch_checks_recent_closed_candles(self):
        rows=[
          {"time":0,"open":100,"high":101,"low":99,"close":100,"volume":1},
          {"time":900000,"open":100,"high":101,"low":99.5,"close":100,"volume":1},
          {"time":1800000,"open":100,"high":101,"low":99.5,"close":100,"volume":1},
          {"time":2700000,"open":100,"high":101,"low":98.8,"close":100,"volume":1}]
        st={"side":"LONG","zone_ob":(98.5,99.2),"zone_sr":(95,96)}
        touched,name,idx=zone_touched(rows,3,st,2,valid_from_ms=1800000)
        self.assertTrue(touched)
        self.assertEqual(name,"OB")
        self.assertEqual(idx,3)
        touched2,_,_=zone_touched(rows,2,st,2,valid_from_ms=2700000)
        self.assertFalse(touched2)

    def test_custom_backtest_honors_structural_stop_and_fib_prices(self):
        rows=[{"time":i*900000,"open":100.0,"high":101.0,"low":99.0,"close":100.0,"volume":1.0}
              for i in range(193)]
        c={"symbol":"btc_usdt","side":"LONG","entry":100.0,"entry_ms":0,"trigger_ms":0,"atr_15m":1.0}
        t=simulate_custom(c,rows,0.0004,stop_atr_mult=1.5,tp1_r=1,tp2_r=2,tp3_r=3,
          tp_count=3,exit_policy="be_after_tp1",max_hold_hours=48,
          funding_records=[],funding_coverage_complete=False,
          structural_stop_price=98.0,target_prices=[103.0,105.0,108.0])
        self.assertIsNotNone(t)
        self.assertAlmostEqual(t["stop_pct"],0.02,places=6)
        self.assertAlmostEqual(t["tp1_r"],1.5,places=6)
        self.assertAlmostEqual(t["tp2_r"],2.5,places=6)
        self.assertAlmostEqual(t["tp3_r"],4.0,places=6)

if __name__=="__main__":unittest.main()
