import unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'research'))
from htma_oos_replay import aligned,advance,new_position,metrics,simulate,STRATEGIES,fetch_range,validate_history,grouped,priority_key,portfolio_simulate
BASE=1700000000000;STEP=3600000
def bar(i,o=100,h=101,l=99,c=100):return {"timestamp_ms":BASE+i*STEP,"open":o,"high":h,"low":l,"close":c,"volume":10}
class ReplayTests(unittest.TestCase):
 def test_alignment_only_uses_prior_bars(self):
  rows=[bar(i,c=100+i) for i in range(25)]
  self.assertTrue(aligned(rows,20,"LONG",6));self.assertFalse(aligned(rows,20,"SHORT",6))
  self.assertFalse(aligned(rows,5,"LONG",6));self.assertTrue(aligned(rows,20,"LONG",None))
 def test_stop_precedes_target_same_candle(self):
  p=new_position("btc_usdt",{"direction":"LONG","timestamp_ms":BASE,"entry":100,"risk_distance":2,"sl":98},0)
  done,t=advance(p,bar(1,h=103,l=97),.0008)
  self.assertTrue(done);self.assertEqual(t["exit_reason"],"SL");self.assertEqual(t["milestones"],[])
 def test_tp1_moves_stop_and_be_is_effective_next_bar(self):
  p=new_position("btc_usdt",{"direction":"LONG","timestamp_ms":BASE,"entry":100,"risk_distance":2,"sl":98},0)
  done,_=advance(p,bar(1,h=103,l=99),.0008);self.assertFalse(done);self.assertEqual(p["stage"],"BE")
  done,t=advance(p,bar(2,o=100,h=101,l=100),.0008);self.assertTrue(done);self.assertEqual(t["stop_stage"],"BE")
  self.assertAlmostEqual(t["realized_r"],1/3-((100+102)/2*.0008)/3-((100+100)/2*.0008)*(2/3))
 def test_tp3_closes_three_tranches(self):
  p=new_position("btc_usdt",{"direction":"SHORT","timestamp_ms":BASE,"entry":100,"risk_distance":2,"sl":102},0)
  done,t=advance(p,bar(1,h=99,l=93,c=94),.0008);self.assertTrue(done)
  self.assertEqual(t["milestones"],["TP1","TP2","TP3"])
  self.assertAlmostEqual(t["realized_r"],2-(((100+98)*.0008/2+(100+96)*.0008/2+(100+94)*.0008/2)/3))
 def test_one_open_position_per_symbol(self):
  rows=[bar(i) for i in range(110)]
  signals=[{"direction":"LONG","timestamp_ms":rows[101]["timestamp_ms"],"entry":100,"risk_distance":2,"sl":98},
    {"direction":"SHORT","timestamp_ms":rows[102]["timestamp_ms"],"entry":100,"risk_distance":2,"sl":102}]
  result=simulate(rows,signals,101,106,"btc_usdt",STRATEGIES["no_trend_filter"],.0008)
  self.assertEqual(result["open"],1);self.assertEqual(len(result["trades"]),0)
 def test_xt_end_time_is_exclusive_and_last_candle_is_requested(self):
  calls=[]
  def fake(url,params):
   calls.append(params)
   rows=[{"t":BASE+i*STEP,"o":"100","h":"101","l":"99","c":"100","s":"btc_usdt","a":"10"} for i in range(3)]
   return {"returnCode":0,"result":rows}
  rows=fetch_range("btc_usdt",BASE,BASE+2*STEP,fetch_json=fake)
  self.assertEqual(len(rows),3)
  self.assertEqual(calls[0]["endTime"],BASE+3*STEP)
  self.assertTrue(validate_history("btc_usdt",rows,BASE,BASE+2*STEP)["valid"])
 def test_stop_loss_diagnostics_capture_range_volume_and_trend_by_direction(self):
  p=new_position("btc_usdt",{"direction":"LONG","timestamp_ms":BASE,"entry":100,"risk_distance":2,"sl":98},0)
  prior=[bar(i,o=100-i,h=100.5-i,l=99.5-i,c=100-i) for i in range(20)]
  c=bar(21,o=97,h=110,l=90,c=100);c["volume"]=100
  done,trade=advance(p,c,.0008,prior)
  self.assertTrue(done);self.assertEqual(trade["exit_reason"],"SL")
  self.assertIn("کندل خروج با دامنه غیرعادی",trade["stop_diagnostic"]["tags"])
  self.assertIn("جهش حجم معاملات",trade["stop_diagnostic"]["tags"])
  summary=grouped([trade])["stop_loss_diagnostics_by_direction"]
  self.assertEqual(summary["LONG"]["stop_events"],1)
  self.assertEqual(summary["SHORT"]["stop_events"],0)
  self.assertEqual(summary["LONG"]["same_candle_stop_target_events"],1)
 def test_strong_coin_label_requires_average_r_at_least_point_two(self):
  trades=[]
  for i in range(4):
   trades.append({"symbol":"near_usdt","direction":"LONG","exit_ts":i+1,"realized_r":.5})
  trades.append({"symbol":"near_usdt","direction":"LONG","exit_ts":5,"realized_r":-1.05})
  for i in range(4):
   trades.append({"symbol":"aave_usdt","direction":"LONG","exit_ts":i+10,"realized_r":.5})
  trades.append({"symbol":"aave_usdt","direction":"LONG","exit_ts":15,"realized_r":-1.0})
  rows=grouped(trades)["by_coin_and_direction"]
  labels={x["symbol"]:x["label"] for x in rows}
  self.assertEqual(labels["near_usdt"],"INSUFFICIENT_OR_MIXED_SAMPLE")
  self.assertEqual(labels["aave_usdt"],"STRONG_CANDIDATE")
 def test_pf_null_when_no_losses(self):
  self.assertIsNone(metrics([{"realized_r":1,"exit_ts":1,"symbol":"x"}])["profit_factor"])

 def test_plan_b_prefers_proven_training_direction(self):
  profiles={("a_usdt","LONG"):{"trades":8,"expectancy_r":.3,"profit_factor":1.8,"win_rate":.65},
            ("b_usdt","LONG"):{"trades":8,"expectancy_r":-.1,"profit_factor":.8,"win_rate":.4}}
  self.assertGreater(priority_key("a_usdt","LONG",profiles),priority_key("b_usdt","LONG",profiles))
 def test_portfolio_cap_never_exceeds_eight(self):
  rows_by_symbol={}
  for n in range(10):
   rows_by_symbol[f"coin{n}_usdt"]=[bar(i) for i in range(110)]
  import htma_oos_replay as replay_module
  original=replay_module.calculate
  signal={"direction":"LONG","timestamp_ms":rows_by_symbol["coin0_usdt"][101]["timestamp_ms"],
          "entry":100,"risk_distance":2,"sl":98}
  replay_module.calculate=lambda rows:{"signals":[signal]}
  try:
   stamp=signal["timestamp_ms"]
   result=portfolio_simulate(rows_by_symbol,stamp,stamp+STEP,STRATEGIES["no_trend_filter"],.0008,{},8,True)
  finally:
   replay_module.calculate=original
  self.assertEqual(result["opened_positions"],8)
  self.assertEqual(result["max_concurrent_positions"],8)
  self.assertEqual(result["capacity_skips_by_direction"]["LONG"],2)


 def test_plan_b_shrinkage_penalizes_small_samples(self):
  profiles={("small_usdt","LONG"):{"trades":5,"expectancy_r":.8,"profit_factor":2.0,"win_rate":.8},
            ("large_usdt","LONG"):{"trades":20,"expectancy_r":.3,"profit_factor":1.5,"win_rate":.6}}
  self.assertGreater(priority_key("large_usdt","LONG",profiles,"shrunk"),
                     priority_key("small_usdt","LONG",profiles,"shrunk"))
 def test_plan_b_min10_does_not_mark_five_trade_profile_proven(self):
  profiles={("small_usdt","LONG"):{"trades":5,"expectancy_r":.8,"profit_factor":2.0,"win_rate":.8}}
  self.assertEqual(priority_key("small_usdt","LONG",profiles,"min10")[0],0)
 def test_unranked_desc_mode_is_supported(self):
  rows_by_symbol={f"coin{n}_usdt":[bar(i) for i in range(110)] for n in range(10)}
  import htma_oos_replay as replay_module
  original=replay_module.calculate
  signal={"direction":"LONG","timestamp_ms":rows_by_symbol["coin0_usdt"][101]["timestamp_ms"],
          "entry":100,"risk_distance":2,"sl":98}
  replay_module.calculate=lambda rows:{"signals":[signal]}
  try:
   stamp=signal["timestamp_ms"]
   result=portfolio_simulate(rows_by_symbol,stamp,stamp+STEP,STRATEGIES["no_trend_filter"],.0008,{},8,"unranked_desc")
  finally:
   replay_module.calculate=original
  self.assertEqual(result["opened_positions"],8)
  self.assertEqual(result["capacity_skips_by_direction"]["LONG"],2)
 def test_short_first_portfolio_priority_selects_short_when_capacity_is_one(self):
  rows={"a_long_usdt":[bar(i) for i in range(110)],"z_short_usdt":[bar(i) for i in range(110)]}
  import htma_oos_replay as replay_module
  original=replay_module.calculate
  stamp=rows["a_long_usdt"][101]["timestamp_ms"]
  def fake_calculate(candles):
   symbol="a_long_usdt" if candles is rows["a_long_usdt"] else "z_short_usdt"
   direction="LONG" if symbol.startswith("a_") else "SHORT"
   return {"signals":[{"direction":direction,"timestamp_ms":stamp,"entry":100,"risk_distance":2,
                       "sl":98 if direction=="LONG" else 102}]}
  replay_module.calculate=fake_calculate
  try:
   result=portfolio_simulate(rows,stamp,stamp+STEP,STRATEGIES["no_trend_filter"],.0008,{},1,"short_first")
  finally:
   replay_module.calculate=original
  self.assertEqual(result["opened_positions"],1)
  self.assertEqual(result["selected_by_direction"],{"SHORT":1})
  self.assertEqual(result["capacity_skips_by_direction"]["LONG"],1)


 def test_walk_forward_uses_disjoint_15_day_test_windows(self):
  rows=[bar(i) for i in range(90*24)]
  import htma_oos_replay as replay_module
  original=replay_module.calculate
  replay_module.calculate=lambda candles:{"signals":[]}
  try:
   result=replay_module.walk_forward({"btc_usdt":rows})
  finally:
   replay_module.calculate=original
  self.assertEqual(result["fold_count"],3)
  folds=result["folds"]
  self.assertEqual(folds[0]["test_start_index"],45*24)
  self.assertEqual(folds[0]["test_end_index_exclusive"],60*24)
  self.assertEqual(folds[1]["test_start_index"],60*24)
  self.assertEqual(folds[2]["test_end_index_exclusive"],90*24)
  self.assertEqual(result["aggregate_test"]["current_6_bars"]["all"]["trades"],0)

 def test_180_day_walk_forward_uses_four_disjoint_30_day_test_windows(self):
  rows=[bar(i) for i in range(180*24)]
  import htma_oos_replay as replay_module
  original=replay_module.calculate
  replay_module.calculate=lambda candles:{"signals":[]}
  try:
   result=replay_module.walk_forward({"btc_usdt":rows},train_days=60,test_days=30)
  finally:
   replay_module.calculate=original
  self.assertEqual(result["fold_count"],4)
  folds=result["folds"]
  self.assertEqual(folds[0]["test_start_index"],60*24)
  self.assertEqual(folds[0]["test_end_index_exclusive"],90*24)
  self.assertEqual(folds[1]["test_start_index"],90*24)
  self.assertEqual(folds[3]["test_end_index_exclusive"],180*24)

if __name__=="__main__":unittest.main()
