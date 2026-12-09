import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from research.btc_lab.paper_session import prepare_paper_session, restore_paper_session, apply_paper_session_fill
from research.btc_lab.paper_ledger import PaperLedger
from research.btc_lab.paper_safety_latch import PaperSafetyLatch

def signal():
    return {"policy_id":"btc-forward-v1","candidate":"donchian20","horizon_hours":1,"setup_close_time_ms":1000,"confirmation_close_time_ms":2000,"entry_open_time_ms":2001,"side":"LONG","confirmation_status":"CONFIRMED","authorization_status":"ENTRY_READY","entry_mark_price":100000.0,"risk_plan":{"side":"LONG","stop_loss":99000.0}}
def metadata():
    return {"source":"binance_usdm_exchange_info","retrieved_at_ms":1000,"symbol":"BTCUSDT","contractType":"PERPETUAL","status":"TRADING","quoteAsset":"USDT","marginAsset":"USDT","filters":[{"filterType":"PRICE_FILTER","tickSize":"0.1","minPrice":"0.1","maxPrice":"10000000"},{"filterType":"LOT_SIZE","stepSize":"0.001","minQty":"0.001","maxQty":"1000"},{"filterType":"MARKET_LOT_SIZE","stepSize":"0.001","minQty":"0.001","maxQty":"500"},{"filterType":"MIN_NOTIONAL","notional":"150"}]}

class PaperSessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.ledger=PaperLedger(Path(self.tmp.name)/"ledger.jsonl")
        self.latch=PaperSafetyLatch(Path(self.tmp.name)/"latch.json")
        self.latch.activate("initialize closed paper latch")
        self.latch.reset(acknowledgement=PaperSafetyLatch.reset_acknowledgement(),reason="reviewed test reset")
    def tearDown(self): self.tmp.cleanup()
    @patch("research.btc_lab.paper_session.collect_paper_market_inputs",create=True)
    def test_unconfirmed_entry_is_blocked_before_risk_or_network(self, unused):
        candidate=signal(); candidate["confirmation_status"]="WAITING"
        result=prepare_paper_session(candidate,self.ledger,self.latch,equity=11500,spread_bps=1,data_age_seconds=1,as_of_ms=2000,expected_funding_times_ms=[9000],max_total_risk_usdt=100)
        self.assertEqual(result["reason"],"ENTRY_CONFIRMATION_REQUIRED")
    def test_session_api_restores_and_routes_guarded_fill(self):
        plan={"status":"READY_FOR_PAPER","signal_id":"b"*64,"policy_id":"btc-forward-v1","candidate":"donchian20","horizon_hours":1,"setup_close_time_ms":1000,"signal_close_time_ms":2000,"entry_open_time_ms":2001,"side":"LONG","entry_reference":100.0,"stop_loss":99.0,"quantity_btc":0.01,"risk_per_btc":1.0,"execution_mode":"PAPER_ONLY","exchange_order_id":None,"order_submitted":False,"market_cost_validation":{"status":"VALIDATED","max_total_risk_usdt":2.0,"funding_reserve_usdt":0.0}}
        self.ledger.record_plan(plan)
        result=apply_paper_session_fill({},plan,{"source":"binance_usdm_mark_price","symbol":"BTCUSDT","interval":"15m","open_time_ms":2001,"open":100.0},max_entry_deviation_bps=10,ledger=self.ledger)
        self.assertEqual(result["status"],"PAPER_OPEN")
        restored=restore_paper_session(PaperLedger(self.ledger.path))
        self.assertEqual(restored["status"],"RECOVERED")
        self.assertIn(plan["signal_id"],restored["open_positions"])
    def test_missing_latch_blocks_session(self):
        missing=PaperSafetyLatch(Path(self.tmp.name)/"missing.json")
        result=prepare_paper_session(signal(),self.ledger,missing,equity=11500,spread_bps=1,data_age_seconds=1,as_of_ms=2000,expected_funding_times_ms=[9000],max_total_risk_usdt=100)
        self.assertEqual(result["status"],"BLOCKED")
        self.assertIn("PERSISTENT_KILL_SWITCH_UNAVAILABLE",result["reason"])
    @patch("research.btc_lab.paper_order_guards.collect_paper_market_inputs")
    def test_session_sizes_validates_and_persists_paper_plan(self, collect):
        collect.return_value={"contract_metadata":metadata(),"funding_records":[{"source":"binance_usdm_funding_rate","funding_time_ms":9000,"funding_rate":"0","mark_price":"100000"}],"collected_at_ms":2000,"source":"binance_usdm_public_rest","order_submitted":False}
        result=prepare_paper_session(signal(),self.ledger,self.latch,equity=11500,spread_bps=1,data_age_seconds=1,as_of_ms=2000,expected_funding_times_ms=[9000],max_total_risk_usdt=100)
        self.assertEqual(result["status"],"READY_FOR_PAPER")
        self.assertEqual(result["execution_mode"],"PAPER_ONLY")
        self.assertFalse(result["order_submitted"])
        self.assertEqual(self.ledger.recover()["positions"][result["signal_id"]]["status"],"READY_FOR_PAPER")

if __name__=="__main__": unittest.main()
