import unittest

from xt_fee_schedule import normalize_fee_schedule, fee_for_symbol


class XTFeeScheduleTests(unittest.TestCase):
    def test_xt_documented_result_list_and_taker_fee_field(self):
        fees, diag = normalize_fee_schedule({
            "returnCode": 0,
            "result": [
                {"symbol": "BTC_USDT", "takerFee": "0.0008"},
                {"symbol": "ETH_USDT", "makerFee": "0.0002", "takerFee": 0.0007},
            ],
        }, fallback=0.0006, requested_symbols=["btc_usdt", "eth_usdt", "xrp_usdt"])
        self.assertEqual(fees, {"btc_usdt": 0.0008, "eth_usdt": 0.0007})
        self.assertEqual(diag["matched_symbols"], 2)
        self.assertEqual(diag["missing_symbols"], ["xrp_usdt"])

    def test_symbol_to_fee_map_and_wrapped_json(self):
        fees, _ = normalize_fee_schedule({
            "data": '{"btc_usdt":"0.0007","eth_usdt":0.0009}'
        })
        self.assertEqual(fees, {"btc_usdt": 0.0007, "eth_usdt": 0.0009})

    def test_nested_result_object_with_items(self):
        fees, diag = normalize_fee_schedule({
            "returnCode": 0,
            "result": {
                "total": 2,
                "items": [
                    {"symbol": "BTC_USDT", "takerFee": "0.0008"},
                    {"symbol": "ETH_USDT", "takerFee": "0.0007"},
                ],
                "extra": {"source": "cache"},
            },
        }, requested_symbols=["btc_usdt", "eth_usdt"])
        self.assertEqual(fees, {"btc_usdt": 0.0008, "eth_usdt": 0.0007})
        self.assertEqual(diag["matched_symbols"], 2)

    def test_rejects_bad_or_failed_payload(self):
        fees, diag = normalize_fee_schedule({"returnCode": 1001, "result": []})
        self.assertEqual(fees, {})
        self.assertEqual(diag["return_code"], 1001)
        self.assertEqual(diag["fee_symbols"], 0)

    def test_fee_floor_is_conservative(self):
        self.assertEqual(fee_for_symbol("BTC_USDT", {"btc_usdt": 0.0008}, 0.0006), 0.0008)
        self.assertEqual(fee_for_symbol("ETH_USDT", {"eth_usdt": 0.0002}, 0.0006), 0.0006)


if __name__ == "__main__":
    unittest.main()
