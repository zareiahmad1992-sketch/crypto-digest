import unittest
from unittest.mock import patch
from research.btc_lab.paper_order_guards import prepare_guarded_paper_order, prepare_guarded_paper_order_from_binance
from research.btc_lab.binance_paper_market_data import BinancePaperDataUnavailable

def signal():
    return {"policy_id":"btc-forward-v1","candidate":"donchian20","horizon_hours":1,"setup_close_time_ms":1000,"confirmation_close_time_ms":2000,"entry_open_time_ms":2001,"side":"LONG","confirmation_status":"CONFIRMED","authorization_status":"ENTRY_READY","entry_mark_price":100000.0,"risk_plan":{"side":"LONG","stop_loss":99000.0}}
def risk():
    return {"status":"SIZED_RESEARCH_ONLY","quantity_btc":0.01,"entry_reference":100000.0,"stop_reference":99000.0,"estimated_loss_including_assumed_costs":12.0,"order_submitted":False}
def metadata():
    return {"source":"binance_usdm_exchange_info","retrieved_at_ms":1000,"symbol":"BTCUSDT","contractType":"PERPETUAL","status":"TRADING","quoteAsset":"USDT","marginAsset":"USDT","filters":[{"filterType":"PRICE_FILTER","tickSize":"0.1","minPrice":"0.1","maxPrice":"10000000"},{"filterType":"LOT_SIZE","stepSize":"0.001","minQty":"0.001","maxQty":"1000"},{"filterType":"MARKET_LOT_SIZE","stepSize":"0.001","minQty":"0.001","maxQty":"500"},{"filterType":"MIN_NOTIONAL","notional":"150"}]}
def funding():
    return [{"source":"binance_usdm_funding_rate","funding_time_ms":9000,"funding_rate":"0.001","mark_price":"100000"}]

class GuardedPaperOrderTests(unittest.TestCase):
    def call_guard(self, **kwargs):
        args={"contract_metadata":metadata(),"as_of_ms":2000,"expected_funding_times_ms":[9000],"funding_records":funding(),"max_total_risk_usdt":20.0}
        args.update(kwargs)
        return prepare_guarded_paper_order(signal(),risk(),**args)
    def test_valid_contract_and_complete_funding_required(self):
        result=self.call_guard()
        self.assertEqual(result["status"],"READY_FOR_PAPER")
        self.assertEqual(result["market_cost_validation"]["status"],"VALIDATED")
        self.assertAlmostEqual(result["market_cost_validation"]["funding_reserve_usdt"],1.0)
        self.assertFalse(result["order_submitted"])
    def test_missing_metadata_blocks_plan(self):
        result=self.call_guard(contract_metadata=None)
        self.assertEqual(result["status"],"BLOCKED")
        self.assertEqual(result["reason"],"CONTRACT_METADATA_REQUIRED")
    def test_missing_funding_record_blocks_plan(self):
        result=self.call_guard(funding_records=[])
        self.assertEqual(result["status"],"BLOCKED")
        self.assertEqual(result["reason"],"FUNDING_SCHEDULE_MISMATCH")
    def test_funding_reserve_counts_toward_total_risk_budget(self):
        result=self.call_guard(max_total_risk_usdt=12.5)
        self.assertEqual(result["status"],"BLOCKED")
        self.assertEqual(result["reason"],"TOTAL_RISK_BUDGET_EXCEEDED")
    @patch("research.btc_lab.paper_order_guards.collect_paper_market_inputs")
    def test_official_snapshot_is_collected_and_wired_into_guard(self, collect):
        collect.return_value={"contract_metadata":metadata(),"funding_records":funding(),"collected_at_ms":2000,"source":"binance_usdm_public_rest","order_submitted":False}
        result=prepare_guarded_paper_order_from_binance(signal(),risk(),as_of_ms=2000,expected_funding_times_ms=[9000],max_total_risk_usdt=20.0)
        self.assertEqual(result["status"],"READY_FOR_PAPER")
        self.assertEqual(result["market_cost_validation"]["collection_source"],"binance_usdm_public_rest")
        collect.assert_called_once()
    @patch("research.btc_lab.paper_order_guards.collect_paper_market_inputs")
    def test_official_snapshot_failure_blocks_without_ledger_plan(self, collect):
        collect.side_effect=BinancePaperDataUnavailable("OFFICIAL_BINANCE_DATA_UNAVAILABLE")
        result=prepare_guarded_paper_order_from_binance(signal(),risk(),as_of_ms=2000,expected_funding_times_ms=[9000],max_total_risk_usdt=20.0)
        self.assertEqual(result["status"],"BLOCKED")
        self.assertEqual(result["reason"],"OFFICIAL_BINANCE_DATA_UNAVAILABLE")
        self.assertFalse(result["order_submitted"])
    def test_confirmation_and_authorization_still_required(self):
        changed=signal(); changed["confirmation_status"]="WAITING"
        result=prepare_guarded_paper_order(changed,risk(),contract_metadata=metadata(),as_of_ms=2000,expected_funding_times_ms=[9000],funding_records=funding(),max_total_risk_usdt=20.0)
        self.assertEqual(result["reason"],"ENTRY_CONFIRMATION_REQUIRED")

if __name__=="__main__": unittest.main()
