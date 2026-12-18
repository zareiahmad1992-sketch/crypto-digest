import unittest
from tradingview_indicator_timeframe_backtest import (
    resample, ema_series, squeeze_signals, supertrend_signals, macd_signals
)

class TradingViewIndicatorBacktestTests(unittest.TestCase):
    def test_resample_requires_complete_five_minute_bars(self):
        rows=[{"time":i*300000,"open":1,"high":2,"low":0.5,"close":1.5,"volume":1} for i in range(3)]
        self.assertEqual(len(resample(rows,15)),1)
        self.assertEqual(len(resample(rows[:2],15)),0)

    def test_ema_warmup_and_last_value(self):
        values=ema_series([1,2,3,4,5],3)
        self.assertIsNone(values[1])
        self.assertEqual(values[2],2)
        self.assertGreater(values[4],values[2])

    def test_indicators_emit_only_closed_bar_indices(self):
        rows=[]
        price=100.0
        for i in range(500):
            drift=0.12 if (i//40)%2==0 else -0.10
            op=price
            close=price+drift
            rows.append({"time":i*300000,"open":op,"high":max(op,close)+0.08,
                         "low":min(op,close)-0.08,"close":close,"volume":100+i%13})
            price=close
        for fn in (squeeze_signals,supertrend_signals,macd_signals):
            signals=fn(rows)
            self.assertTrue(all(0 <= i < len(rows)-1 for i in signals))
            self.assertTrue(all(side in ("LONG","SHORT") for side in signals.values()))

if __name__=="__main__":
    unittest.main()
