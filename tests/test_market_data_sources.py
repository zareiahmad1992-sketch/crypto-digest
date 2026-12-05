import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from market_data_sources import observation, source_health, tabdeal_futures_orderbooks


class MarketDataQualityTests(unittest.TestCase):
    def test_invalid_price_is_not_usable(self):
        item = observation("test", "BTC", 0)
        self.assertFalse(item.valid)
        self.assertTrue(item.stale)

    def test_source_health_detects_disagreement(self):
        stamp = datetime.now(timezone.utc).isoformat()
        a = observation("a", "BTC", 100, source_timestamp=stamp)
        b = observation("b", "BTC", 103, source_timestamp=stamp)
        health = source_health([a, b])
        self.assertGreater(health["disagreement_pct"], 1.0)
        self.assertFalse(health["safe_to_trade"])

    @patch("market_data_sources.requests.get")
    def test_tabdeal_orderbook_spread_and_imbalance(self, mocked_get):
        class Response:
            def raise_for_status(self):
                return None
            def json(self):
                return {
                    "bids": [["100", "10"], ["99", "5"]],
                    "asks": [["101", "5"], ["102", "5"]],
                }
        mocked_get.return_value = Response()
        result = tabdeal_futures_orderbooks(["BTCUSDT"], limit=10)
        self.assertTrue(result["available"])
        row = result["data"]["BTC"]
        self.assertAlmostEqual(row["spread_bps"], 99.50248756, places=4)
        self.assertGreater(row["depth_imbalance"], 0)


if __name__ == "__main__":
    unittest.main()
