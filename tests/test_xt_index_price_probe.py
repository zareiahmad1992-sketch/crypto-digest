import unittest

from xt_index_price_probe import nearest_sample, parse_index_payload, timestamp_ms


class XTIndexPriceProbeTests(unittest.TestCase):
    def test_parse_index_price_dto_milliseconds(self):
        rows = parse_index_payload({
            "returnCode": 0, "result": [
                {"p": "100.25", "s": "btc_usdt", "t": 1786804200000}
            ]
        }, "btc_usdt")
        self.assertEqual(rows[0]["timestamp_ms"], 1786804200000)
        self.assertEqual(rows[0]["index_price"], 100.25)

    def test_parse_index_price_dto_seconds(self):
        self.assertEqual(timestamp_ms(1786804200), 1786804200000)

    def test_reject_symbol_mismatch_and_non_success(self):
        with self.assertRaisesRegex(ValueError, "symbol mismatch"):
            parse_index_payload({"returnCode": 0, "result": [
                {"p": "100", "s": "eth_usdt", "t": 1786804200000}
            ]}, "btc_usdt")
        with self.assertRaisesRegex(ValueError, "returnCode"):
            parse_index_payload({"returnCode": 1, "result": []}, "btc_usdt")

    def test_nearest_sample_uses_actual_sample_without_interpolation(self):
        samples = [
            {"timestamp_ms": 1000, "index_price": 10.0},
            {"timestamp_ms": 3000, "index_price": 12.0},
        ]
        self.assertEqual(nearest_sample(samples, 2800)["index_price"], 12.0)
        self.assertIsNone(nearest_sample(samples, 5000, tolerance_ms=1000))


if __name__ == "__main__":
    unittest.main()
