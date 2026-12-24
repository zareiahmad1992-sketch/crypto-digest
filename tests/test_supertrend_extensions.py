import unittest
from supertrend_extensions import calculate, parse_candles, select_top_performers


def candles_from_closes(closes, width=2.0):
    rows=[]
    for i, close in enumerate(closes):
        rows.append({"timestamp_ms": i * 900000, "open": close, "high": close + width/2,
                     "low": close - width/2, "close": close, "volume": 100+i})
    return rows


class SupertrendExtensionsTests(unittest.TestCase):
    def test_universe_metadata_reports_balanced_watchlist_sides(self):
        from supertrend_extensions import universe_metadata
        meta=universe_metadata([
            {"universe_side":"LONG_WATCH","change_24h_pct":12.345},
            {"universe_side":"SHORT_WATCH","change_24h_pct":-8.765},
            {"universe_side":"PRIORITY","change_24h_pct":0.0},
        ])
        self.assertEqual(meta["selected_side_counts"], {
            "LONG_WATCH":1,"SHORT_WATCH":1,"PRIORITY":1})
        self.assertIn("balanced top 24h gainers and losers",meta["universe_rule"])
        self.assertEqual(meta["selected_change_min_pct"],-8.765)
        self.assertEqual(meta["selected_change_max_pct"],12.345)

    def test_requires_sufficient_history(self):
        with self.assertRaises(ValueError):
            calculate(candles_from_closes([100.0] * 101))

    def test_returns_four_targets_from_confirmed_flip(self):
        closes = [100.0] * 130 + [90.0] * 10 + [90.0 + 2.0 * i for i in range(30)]
        result = calculate(candles_from_closes(closes, width=1.0))
        self.assertTrue(result["flips"])
        self.assertEqual(len(result["flips"][-1]["targets"]), 4)
        self.assertEqual(result["parameters"]["atr_multiplier"], 5.0)
        self.assertEqual(result["parameters"]["deviation_multiplier"], 2.7)

    def test_parse_candles_normalizes_seconds_and_sorts(self):
        payload={"returnCode":0,"result":[
            {"t":1700000900,"o":"10","h":"12","l":"9","c":"11","a":"5","s":"abc_usdt"},
            {"t":1700000000,"o":"9","h":"11","l":"8","c":"10","a":"4","s":"abc_usdt"}]}
        parsed=parse_candles(payload,"abc_usdt")
        self.assertEqual(parsed[0]["timestamp_ms"],1700000000000)
        self.assertEqual(len(parsed),2)

    def test_balanced_gainers_and_losers_respects_perpetual_and_turnover_floor(self):
        symbols = ["a_usdt", "b_usdt", "c_usdt", "d_usdt", "illiquid_usdt", "spot_usdt"]
        def fake(url, params=None):
            if url.endswith("/symbol/list"):
                return {"returnCode":0,"result":[
                    {"symbol":s,"contractType":"PERPETUAL","quoteCoin":"usdt"}
                    for s in symbols if s != "spot_usdt"] + [
                    {"symbol":"spot_usdt","contractType":"SPOT","quoteCoin":"usdt"}]}
            return {"returnCode":0,"result":[
                {"s":"a_usdt","o":"100","c":"110","v":"500000"},
                {"s":"b_usdt","o":"100","c":"105","v":"500000"},
                {"s":"c_usdt","o":"100","c":"90","v":"500000"},
                {"s":"d_usdt","o":"100","c":"95","v":"500000"},
                {"s":"illiquid_usdt","o":"100","c":"80","v":"1000"},
                {"s":"spot_usdt","o":"100","c":"80","v":"500000"}]}
        result=select_top_performers(4,250000,fetch_json=fake)
        self.assertEqual({x["symbol"] for x in result},{"a_usdt","b_usdt","c_usdt","d_usdt"})
        self.assertEqual(sum(x["universe_side"]=="LONG_WATCH" for x in result),2)
        self.assertEqual(sum(x["universe_side"]=="SHORT_WATCH" for x in result),2)

    def test_priority_symbols_are_kept_and_unfilled_side_is_backfilled(self):
        def fake(url, params=None):
            if url.endswith("/symbol/list"):
                return {"returnCode":0,"result":[
                    {"symbol":"skyai_usdt","contractType":"PERPETUAL","quoteCoin":"usdt"},
                    {"symbol":"a_usdt","contractType":"PERPETUAL","quoteCoin":"usdt"},
                    {"symbol":"b_usdt","contractType":"PERPETUAL","quoteCoin":"usdt"}]}
            return {"returnCode":0,"result":[
                {"s":"skyai_usdt","o":"100","c":"90","v":"500000"},
                {"s":"a_usdt","o":"100","c":"110","v":"500000"},
                {"s":"b_usdt","o":"100","c":"105","v":"500000"}]}
        result=select_top_performers(3,250000,fetch_json=fake)
        self.assertEqual([x["symbol"] for x in result][0],"skyai_usdt")
        self.assertEqual(len(result),3)
        self.assertEqual(sum(x["universe_side"]=="LONG_WATCH" for x in result),2)


if __name__ == "__main__":
    unittest.main()
