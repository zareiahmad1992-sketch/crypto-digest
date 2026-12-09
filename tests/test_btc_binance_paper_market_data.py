import unittest
from unittest.mock import Mock
from research.btc_lab.binance_paper_market_data import collect_paper_market_inputs, BinancePaperDataUnavailable

class Response:
    def __init__(self, value): self.value=value
    def raise_for_status(self): pass
    def json(self): return self.value

class CollectorTests(unittest.TestCase):
    def test_collects_official_contract_and_exact_funding_record(self):
        info={"symbols":[{"symbol":"BTCUSDT","contractType":"PERPETUAL","status":"TRADING","quoteAsset":"USDT","marginAsset":"USDT","filters":[] }]}
        def get(url, params=None, timeout=None):
            if url.endswith("exchangeInfo"): return Response(info)
            return Response([{"fundingTime":9000,"fundingRate":"0.001","markPrice":"100000"}])
        result=collect_paper_market_inputs(expected_funding_times_ms=[9000],as_of_ms=10000,request_get=get)
        self.assertEqual(result["contract_metadata"]["source"],"binance_usdm_exchange_info")
        self.assertEqual(result["funding_records"][0]["source"],"binance_usdm_funding_rate")
        self.assertFalse(result["order_submitted"])
    def test_missing_exact_funding_timestamp_fails_closed(self):
        def get(url, params=None, timeout=None):
            return Response({"symbols":[{"symbol":"BTCUSDT","contractType":"PERPETUAL","status":"TRADING","quoteAsset":"USDT","marginAsset":"USDT","filters":[]}]} if url.endswith("exchangeInfo") else [])
        with self.assertRaisesRegex(BinancePaperDataUnavailable,"FUNDING_TIMESTAMP_NOT_UNIQUELY_AVAILABLE"):
            collect_paper_market_inputs(expected_funding_times_ms=[9000],as_of_ms=10000,request_get=get)
    def test_http_error_is_not_replaced_with_cached_data(self):
        def get(url, params=None, timeout=None): raise RuntimeError("network blocked")
        with self.assertRaises(RuntimeError):
            collect_paper_market_inputs(expected_funding_times_ms=[9000],as_of_ms=10000,request_get=get)

if __name__=="__main__": unittest.main()
