import unittest

# Cursor and coverage edge-case regression tests for XT public funding history.

from xt_funding_history import _parse_page, fetch_funding_history, funding_cost_r


class FakeExchange:
    XT_API_BASE = "https://fapi.xt.com"

    def __init__(self, pages):
        self.pages = list(pages)
        self.calls = []

    def http_get_json(self, url, params=None, retries=2, timeout=15):
        self.calls.append(dict(params or {}))
        if not self.pages:
            return None
        return self.pages.pop(0)


class XTFundingHistoryTests(unittest.TestCase):
    def test_parses_documented_funding_records(self):
        rows, prev, nxt, error = _parse_page({
            "returnCode": 0,
            "result": {
                "hasPrev": True, "hasNext": False,
                "items": [
                    {"id": "2", "createdTime": 1700000000, "fundingRate": "0.0001", "symbol": "BTC_USDT"},
                ],
            },
        })
        self.assertIsNone(error)
        self.assertTrue(prev)
        self.assertFalse(nxt)
        self.assertEqual(rows[0]["time"], 1700000000000)
        self.assertEqual(rows[0]["symbol"], "btc_usdt")

    def test_follows_prev_cursor_and_deduplicates(self):
        exchange = FakeExchange([
            {"returnCode": 0, "result": {"hasPrev": True, "hasNext": False,
             "items": [{"id": 3, "createdTime": 3000, "fundingRate": 0.0003, "symbol": "btc_usdt"}]}},
            {"returnCode": 0, "result": {"hasPrev": False, "hasNext": False,
             "items": [
                 {"id": 2, "createdTime": 2000, "fundingRate": 0.0002, "symbol": "btc_usdt"},
                 {"id": 3, "createdTime": 3000, "fundingRate": 0.0003, "symbol": "btc_usdt"},
             ]}},
        ])
        rows, diag = fetch_funding_history(exchange, "BTC_USDT", 2000000, 3000000)
        self.assertEqual([x["id"] for x in rows], [2, 3])
        self.assertTrue(diag["coverage_complete"])
        self.assertEqual(exchange.calls[1]["direction"], "PREV")
        self.assertEqual(exchange.calls[1]["id"], 3)

    def test_incomplete_history_is_flagged(self):
        exchange = FakeExchange([
            {"returnCode": 0, "result": {"hasPrev": True, "hasNext": False,
             "items": [{"id": 9, "createdTime": 90000, "fundingRate": 0.0001, "symbol": "btc_usdt"}]}},
        ])
        rows, diag = fetch_funding_history(exchange, "btc_usdt", 1000000, 90000000)
        self.assertFalse(diag["coverage_complete"])
        self.assertEqual(len(rows), 1)

    def test_funding_cost_sign_is_directional(self):
        events = [{"time": 2000, "funding_rate": 0.001}]
        self.assertAlmostEqual(funding_cost_r(events, 1000, 3000, "LONG", 100, 1), 0.1)
        self.assertAlmostEqual(funding_cost_r(events, 1000, 3000, "SHORT", 100, 1), -0.1)


if __name__ == "__main__":
    unittest.main()
