import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"research"))
from htma_5m_confirmation import build_features, feature_at_signal, passes, psar, rolling_mean_std
BASE=1700000000000; STEP=300000
def bar(i,c):
 return {"timestamp_ms":BASE+i*STEP,"open":c,"high":c+1,"low":c-1,"close":c,"volume":10}
class ConfirmationTests(unittest.TestCase):
 def test_feature_alignment_and_macd_on_rising_market(self):
  rows=[bar(i,100+i*.2) for i in range(80)]
  f=build_features(rows)[-1]
  self.assertTrue(f["ma_up"]);self.assertTrue(f["ema_up"]);self.assertTrue(f["macd_up"])
  self.assertTrue(passes(f,"LONG","trend"));self.assertTrue(passes(f,"LONG","macd"))
 def test_no_future_5m_candle_used(self):
  rows=[bar(i,100+i*.1) for i in range(50)]
  features=build_features(rows)
  # Signal candle opens at BASE; its 1h close is BASE+1h.
  f=feature_at_signal(rows,features,BASE+20*STEP)
  self.assertEqual(f["close"],rows[31]["close"])
 def test_latest_closed_candle_included_exactly(self):
  rows=[bar(i,100+i*.1) for i in range(100)]
  f=feature_at_signal(rows,build_features(rows),BASE+21*STEP)
  self.assertEqual(f["close"],rows[32]["close"])
 def test_overbought_long_rejected(self):
  rows=[bar(i,100+i*.2) for i in range(80)]
  f=build_features(rows)[-1].copy();f.update({"ma_up":True,"ema_up":True,"macd_up":True,"j":99,"bb_upper":f["close"]+1})
  self.assertFalse(passes(f,"LONG","no_extremes"))
 def test_oversold_short_rejected(self):
  rows=[bar(i,100-i*.2) for i in range(80)]
  f=build_features(rows)[-1].copy();f.update({"ma_down":True,"ema_down":True,"macd_down":True,"j":1,"bb_lower":f["close"]-1})
  self.assertFalse(passes(f,"SHORT","no_extremes"))
 def test_breakout_requires_close_beyond_prior_range(self):
  f={"ma_up":True,"ema_up":True,"macd_up":True,"sar_up":True,"j":50,"bb_upper":200,"bb_lower":1,"close":105,"resistance":104,"support":90}
  self.assertTrue(passes(f,"LONG","full"))
  f["close"]=103
  self.assertFalse(passes(f,"LONG","full"))
 def test_psar_has_no_missing_values_after_seed(self):
  rows=[bar(i,100+i) for i in range(20)]
  out=psar(rows)
  self.assertTrue(all(x is not None for x in out[1:]))
 def test_rolling_mean_std_seed(self):
  m,s=rolling_mean_std([1.,2.,3.,4.],3)
  self.assertIsNone(m[1]);self.assertEqual(m[2],2.);self.assertAlmostEqual(s[2],(2/3)**.5)
if __name__=="__main__":unittest.main()
