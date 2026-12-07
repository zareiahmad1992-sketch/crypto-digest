import unittest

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


def page(items, has_prev=False, has_next=False):
    return {"returnCode": 0, "result": {
        "hasPrev": has_prev, "hasNext": has_next, "items": items,
    }}


def row(record_id, timestamp_ms):
    return {"id": record_id, "createdTime": timestamp_ms // 1000, "fundingRate": "0.0001",
            "symbol": "btc_usdt", "collectionInternal": 1}


class XTFundingHistoryTests(unittest.TestCase):
    def test_parses_documented_funding_records_and_string_flags(self):
        rows, prev, nxt, error = _parse_page({
            "returnCode": 0,
            "result": {"hasPrev": "true", "hasNext": "false",
                       "items": [row(2, 1700000000000)]},
        })
        self.assertIsNone(error)
        self.assertTrue(prev)
        self.assertFalse(nxt)
        self.assertEqual(rows[0]["time"], 1700000000000)
        self.assertEqual(rows[0]["symbol"], "btc_usdt")

    def test_prev_cursor_uses_first_item_of_previous_page_and_walks_multiple_pages(self):
        exchange = FakeExchange([
            page([row(3, 3000000), row(2, 2000000)], has_prev=True),
            page([row(2, 2000000), row(1, 1000000)], has_prev=True),
            page([row(1, 1000000), row(0, 0)], has_prev=False),
        ])
        rows, diag = fetch_funding_history(exchange, "BTC_USDT", 0, 3000000, limit=2)
        self.assertEqual([x["id"] for x in rows], [0, 1, 2, 3])
        self.assertEqual(exchange.calls[1]["direction"], "PREV")
        self.assertEqual(exchange.calls[1]["id"], 3)
        self.assertEqual(exchange.calls[2]["id"], 2)
        self.assertTrue(diag["coverage_complete"])
        self.assertEqual(diag["pages"], 3)

    def test_next_cursor_uses_last_item_of_previous_page(self):
        exchange = FakeExchange([
            page([row(1, 1000000), row(2, 2000000)], has_next=True),
            page([row(2, 2000000), row(3, 3000000)], has_next=False),
        ])
        rows, diag = fetch_funding_history(exchange, "btc_usdt", 1000000, 3000000, limit=2)
        self.assertEqual([x["id"] for x in rows], [1, 2, 3])
        self.assertEqual(exchange.calls[1]["direction"], "NEXT")
        self.assertEqual(exchange.calls[1]["id"], 2)
        self.assertTrue(diag["coverage_complete"])

    def test_incomplete_history_is_flagged_with_pagination_diagnostics(self):
        exchange = FakeExchange([
            page([row(9, 90000000)], has_prev=True),
            page([row(8, 80000000)], has_prev=False),
        ])
        rows, diag = fetch_funding_history(exchange, "btc_usdt", 1000000, 90000000)
        self.assertFalse(diag["coverage_complete"])
        self.assertEqual(len(rows), 2)
        self.assertEqual(diag["pages"], 2)
        self.assertIn("PREV", diag["direction_state"])
        self.assertEqual(len(diag["page_trace"]), 2)

    def test_funding_cost_sign_is_directional(self):
        events = [{"time": 2000, "funding_rate": 0.001}]
        self.assertAlmostEqual(funding_cost_r(events, 1000, 3000, "LONG", 100, 1), 0.1)
        self.assertAlmostEqual(funding_cost_r(events, 1000, 3000, "SHORT", 100, 1), -0.1)


if __name__ == "__main__":
    unittest.main()
