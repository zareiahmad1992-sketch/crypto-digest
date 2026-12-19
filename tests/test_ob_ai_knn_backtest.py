import unittest
from ob_ai_knn_backtest import sma, wma, rma, confirmed_pivots, order_block_signals, indicator_series

def rows(vals):
    return [{"time":i*900000,"open":v,"high":v+1,"low":v-1,"close":v+0.2,"volume":100} for i,v in enumerate(vals)]

class IndicatorPortTests(unittest.TestCase):
    def test_sma(self):
        self.assertEqual(sma([1,2,3,4],3),[None,None,2,3])
    def test_wma(self):
        self.assertAlmostEqual(wma([1,2,3],3)[2],14/6)
    def test_rma(self):
        out=rma([1,2,3,4],3)
        self.assertEqual(out[:2],[None,None])
        self.assertAlmostEqual(out[2],2)
        self.assertAlmostEqual(out[3],8/3)
    def test_rma_skips_leading_missing_values(self):
        out=rma([None,None,1,2,3,4],3)
        self.assertEqual(out[:4],[None,None,None,None])
        self.assertAlmostEqual(out[4],2)
        self.assertAlmostEqual(out[5],8/3)
    def test_confirmed_pivot_available_after_right_bars(self):
        x=rows([5,6,10,7,6])
        hi,_=confirmed_pivots(x,2,2)
        self.assertNotIn(2,hi)
        self.assertEqual(hi[4][0],2)
    def test_ob_no_signal_before_pivot_confirmation(self):
        x=rows([5,6,10,7,6,8,11,12,13,14])
        sig=order_block_signals(x)
        self.assertTrue(all(i>=4 for i,_,_ in sig))
    def test_indicator_series_shape(self):
        x=rows([100+i*0.2 for i in range(100)])
        line,avg,pred,atr=indicator_series(x)
        self.assertEqual(len(line),len(x))
        self.assertEqual(len(avg),len(x))
        self.assertEqual(len(pred),len(x))
        self.assertEqual(len(atr),len(x))

if __name__=="__main__":unittest.main()
