import tempfile
import unittest
from pathlib import Path
from research.btc_lab.paper_fill_guards import guarded_paper_fill,recover_paper_session
from research.btc_lab.paper_ledger import PaperLedger

def plan():
 return {"status":"READY_FOR_PAPER","signal_id":"a"*64,"policy_id":"btc-forward-v1","candidate":"donchian20","horizon_hours":1,"setup_close_time_ms":1000,"signal_close_time_ms":2000,"entry_open_time_ms":2001,"side":"LONG","entry_reference":100.0,"stop_loss":99.0,"quantity_btc":0.1,"risk_per_btc":1.0,"execution_mode":"PAPER_ONLY","exchange_order_id":None,"order_submitted":False,"market_cost_validation":{"status":"VALIDATED","max_total_risk_usdt":0.05,"funding_reserve_usdt":0.0}}
def bar(price=100.0):
 return {"source":"binance_usdm_mark_price","symbol":"BTCUSDT","interval":"15m","open_time_ms":2001,"open":price}

class PaperFillGuardTests(unittest.TestCase):
 def test_entry_deviation_is_blocked(self):
  result=guarded_paper_fill({},plan(),bar(100.2),max_entry_deviation_bps=10)
  self.assertEqual(result["reason"],"ENTRY_DEVIATION_LIMIT_EXCEEDED")
 def test_actual_risk_above_budget_is_blocked(self):
  result=guarded_paper_fill({},plan(),bar(100.0),max_entry_deviation_bps=10)
  self.assertEqual(result["reason"],"ACTUAL_FILL_RISK_BUDGET_EXCEEDED")
 def test_valid_fill_is_paper_only_and_has_cost_audit(self):
  p=plan(); p["quantity_btc"]=0.01; p["market_cost_validation"]["max_total_risk_usdt"]=2
  result=guarded_paper_fill({},p,bar(),max_entry_deviation_bps=10)
  self.assertEqual(result["status"],"PAPER_OPEN")
  self.assertFalse(result["order_submitted"])
  self.assertEqual(result["entry_deviation_bps"],0)
 def test_restart_recovers_pending_and_open_positions(self):
  with tempfile.TemporaryDirectory() as d:
   ledger=PaperLedger(Path(d)/"ledger.jsonl"); p=plan(); p["quantity_btc"]=0.01
   ledger.record_plan(p)
   position={**p,"status":"PAPER_OPEN","entry_fill_mark_price":100.0,"entry_fill_time_ms":2001,"risk_per_btc_actual":1.0,"execution_source":"binance_usdm_mark_price"}
   ledger.record_fill(position)
   result=recover_paper_session(PaperLedger(Path(d)/"ledger.jsonl"))
   self.assertEqual(result["status"],"RECOVERED")
   self.assertIn(p["signal_id"],result["open_positions"])
   self.assertFalse(result["order_submitted"])

if __name__=="__main__": unittest.main()
