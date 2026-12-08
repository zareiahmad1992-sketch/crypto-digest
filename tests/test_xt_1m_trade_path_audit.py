import unittest
from xt_1m_trade_path_audit import replay_1m, aggregate_15m, MINUTE_MS

class XT1mTradePathAuditTests(unittest.TestCase):
    def trade(self, reason="SL", close=900000):
        return {"setup_id":"btc_usdt:0","side":"LONG","entry_ms":0,"close_ms":close,
            "entry":"100","initial_stop_price":"90","fib_tp1":"110","fib_tp2":"115",
            "fib_tp3":"120","tp1_fraction":"0.5","fee_cost_r":"0.02",
            "slippage_cost_r":"0.01","r_gross":"-1.0","exit_reason":reason}

    def test_stop_is_replayed_from_one_minute_low(self):
        bars=[{"time":i*MINUTE_MS,"open":100.0,"high":101.0,"low":99.0 if i==0 else 89.0,
               "close":99.0} for i in range(15)]
        result=replay_1m(self.trade(),bars)
        self.assertTrue(result["passed"])
        self.assertEqual(result["replay_gross_r"],-1.0)
        self.assertFalse(result["same_minute_stop_target_conflicts"])

    def test_partial_targets_and_be_stop(self):
        trade=self.trade("BE_STOP",900000)
        trade.update({"r_gross":"0.5075"})
        bars=[{"time":i*MINUTE_MS,"open":101.0 if i==2 else 100.0,"high":111.0 if i==1 else 101.0,
               "low":101.0 if i==1 else 100.0 if i==2 else 99.0,"close":100.0}
              for i in range(15)]
        # TP1 closes half at +1R; the remaining half exits at fee-adjusted BE
        # on the following minute, so the event ordering is not ambiguous.
        result=replay_1m(trade,bars)
        self.assertAlmostEqual(result["replay_gross_r"],0.5075)
        self.assertTrue(result["passed"])


    def test_tp1_and_new_break_even_stop_same_minute_is_ambiguous(self):
        trade=self.trade("BE_STOP",900000)
        trade.update({"r_gross":"0.5075"})
        bars=[{"time":i*MINUTE_MS,"open":100.0,
               "high":111.0 if i==1 else 101.0,
               "low":100.1 if i==1 else 100.2,"close":100.5}
              for i in range(15)]
        result=replay_1m(trade,bars)
        self.assertFalse(result["passed"])
        self.assertEqual(result["same_minute_stop_target_conflicts"][0]["event"],
            "target_and_post_TP1_break_even_stop_same_minute")

    def test_same_minute_stop_target_is_flagged(self):
        trade=self.trade()
        bars=[{"time":i*MINUTE_MS,"open":100.0,"high":111.0,"low":89.0,"close":100.0}
              for i in range(15)]
        result=replay_1m(trade,bars)
        self.assertFalse(result["passed"])
        self.assertEqual(len(result["same_minute_stop_target_conflicts"]),1)

    def test_15m_aggregation_requires_all_fifteen_minutes(self):
        bars=[{"time":i*MINUTE_MS,"open":100+i,"high":102+i,"low":99+i,"close":101+i}
              for i in range(15)]
        result=aggregate_15m(bars)
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]["open"],100)
        self.assertEqual(result[0]["close"],115)
        self.assertEqual(aggregate_15m(bars[:-1]),{})

if __name__=="__main__": unittest.main()
