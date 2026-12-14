import unittest
from boswaves_historical_net_pnl_backtest import evaluate_trade, ALLOCATIONS

class NetPnlScenarioTests(unittest.TestCase):
    def event(self):
        return {"symbol":"abc_usdt","direction":"LONG","candle_open_ms":100,
                "signal_price":100.0,"stop":90.0,"trade_id":"abc:100",
                "targets":[{"index":1,"price":110.0},{"index":2,"price":120.0},
                           {"index":3,"price":130.0},{"index":4,"price":140.0}]}

    def test_tp1_then_breakeven_stop_has_partial_realized_gain(self):
        candles=[{"timestamp_ms":100,"open":100,"high":101,"low":99,"close":100},
                 {"timestamp_ms":101,"open":100,"high":111,"low":99,"close":108},
                 {"timestamp_ms":102,"open":108,"high":109,"low":99,"close":100}]
        row=evaluate_trade(self.event(),candles,{},ALLOCATIONS["equal_25_each"],0,0)
        self.assertEqual(row["outcome"],"SL_after_TP")
        self.assertAlmostEqual(row["gross_r"],0.25)

    def test_stop_precedes_target_on_ambiguous_candle(self):
        candles=[{"timestamp_ms":100,"open":100,"high":101,"low":99,"close":100},
                 {"timestamp_ms":101,"open":100,"high":111,"low":89,"close":105}]
        row=evaluate_trade(self.event(),candles,{},ALLOCATIONS["equal_25_each"],0,0)
        self.assertEqual(row["outcome"],"SL_before_TP")
        self.assertAlmostEqual(row["gross_r"],-1.0)

if __name__=="__main__":
    unittest.main()
