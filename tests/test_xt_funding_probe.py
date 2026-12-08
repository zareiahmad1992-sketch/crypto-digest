from pathlib import Path
import tempfile, unittest
from unittest.mock import patch
import xt_funding_probe as p

def item(i,t,rate="0.0001"):
    return {"id":i,"createdTime":t,"fundingRate":rate,"symbol":"btc_usdt","collectionInternal":28800}
def payload(items,prev=False,nxt=False,code=0):
    return {"returnCode":code,"result":{"items":items,"hasPrev":prev,"hasNext":nxt}}

class FundingProbeTests(unittest.TestCase):
    def test_actual_result_items_and_created_time(self):
        rows,raw,prev,nxt,code,err=p.parse_xt_page(payload([item(3,1760000000000)],True))
        self.assertEqual((raw,len(rows),rows[0]["time_ms"],prev,nxt,code,err),(1,1,1760000000000,True,False,0,None))
    def test_invalid_row_is_raw_not_valid(self):
        rows,raw,*_=p.parse_xt_page(payload([item(1,1760000000000),{"id":2}]))
        self.assertEqual((raw,len(rows)),(2,1))
    def test_nonzero_return_code_is_error(self):
        rows,raw,_,_,code,err=p.parse_xt_page(payload([],code=1001))
        self.assertEqual((rows,raw,code),([],0,1001)); self.assertIn("returnCode=1001",err)
    def test_missing_flags_remain_unknown(self):
        _,_,prev,nxt,_,_=p.parse_xt_page({"returnCode":0,"result":{"items":[]}})
        self.assertIsNone(prev); self.assertIsNone(nxt)
    def test_raw_text_exact(self):
        raw='{ "returnCode": 0 }\n'
        with tempfile.TemporaryDirectory() as d:
            path=p.write_raw(Path(d),"BTC/USDT",1,raw)
            self.assertEqual(Path(path).read_text(),raw)
    def test_initial_then_prev_cursor_uses_first_id(self):
        start=p.parse_utc_ms("2025-12-13T00:00:00Z"); end=p.parse_utc_ms("2026-12-08T08:00:00Z"); t=start+1000
        replies=[(200,{},'{}',payload([item(20,t),item(19,t+1000)],True),None),(200,{},'{}',payload([item(18,t-1000)]),None)]
        with tempfile.TemporaryDirectory() as d, patch.object(p,"http_get_raw",side_effect=replies) as mocked:
            result=p.probe_symbol("BTC/USDT",start,end,base_url="https://example.test",page_limit=100,max_pages=5,raw_dir=Path(d),sleep_sec=0)
        self.assertEqual(mocked.call_args_list[0].args[1],{"symbol":"btc_usdt","limit":100})
        self.assertEqual(mocked.call_args_list[1].args[1]["direction"],"PREV")
        self.assertEqual(mocked.call_args_list[1].args[1]["id"],20)
        self.assertEqual(result["pages_fetched"],2)
    def test_return_code_200_is_not_treated_as_success(self):
        rows,raw,_,_,code,err=p.parse_xt_page(payload([],code=200))
        self.assertEqual((rows,raw,code),([],0,200))
        self.assertIn("returnCode=200",err)

    def test_next_fallback_uses_last_initial_id_and_last_page_id(self):
        start=p.parse_utc_ms("2025-12-13T00:00:00Z")
        end=p.parse_utc_ms("2026-12-08T08:00:00Z")
        t=start + 100*24*60*60*1000
        initial_items=[item(20,t),item(21,t+28_800_000)]
        next_items=[item(22,t+57_600_000),item(23,t+86_400_000)]
        replies=[
            (200,{},'{}',payload(initial_items,prev=False,nxt=True),None),
            (200,{},'{}',payload(next_items,prev=False,nxt=False),None),
        ]
        with tempfile.TemporaryDirectory() as d, patch.object(p,"http_get_raw",side_effect=replies) as mocked:
            result=p.probe_symbol("BTC/USDT",start,end,base_url="https://example.test",page_limit=100,max_pages=5,raw_dir=Path(d),sleep_sec=0)
        self.assertEqual(mocked.call_count,2)
        self.assertEqual(mocked.call_args_list[1].args[1]["direction"],"NEXT")
        self.assertEqual(mocked.call_args_list[1].args[1]["id"],21)
        self.assertEqual(result["direction_state"]["NEXT"]["last_cursor"],23)
        self.assertFalse(result["direction_state"]["NEXT"]["has_more"])

    def test_http_error_not_empty_success(self):
        start=p.parse_utc_ms("2025-12-13T00:00:00Z"); end=p.parse_utc_ms("2026-12-08T08:00:00Z")
        with tempfile.TemporaryDirectory() as d, patch.object(p,"http_get_raw",return_value=(503,{},"bad",None,"HTTPStatusError: 503")):
            result=p.probe_symbol("BTC/USDT",start,end,base_url="https://example.test",raw_dir=Path(d),sleep_sec=0)
        self.assertEqual(result["error_count"],1); self.assertEqual(result["stop_reason"],"error")

if __name__=="__main__": unittest.main()
