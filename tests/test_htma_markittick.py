import os
import tempfile
import unittest
from unittest.mock import patch

from htma_markittick import (
    INTERVAL_MS, calculate, closed_candles, deliver_telegram,
    format_signal, parse_candles, validate_candles, _get_json,
)


def make_candles(n=240):
    rows = []
    for i in range(n):
        # Deterministic cyclic/trending series exercises both HTMA directions.
        close = 100 + 0.035 * i + 4.0 * __import__("math").sin(i / 8.0)
        open_ = close - 0.2 * __import__("math").cos(i / 3.0)
        rows.append({
            "timestamp_ms": 1_700_000_000_000 + i * INTERVAL_MS["1h"],
            "open": open_, "high": max(open_, close) + 0.7,
            "low": min(open_, close) - 0.7, "close": close, "volume": 100 + i,
        })
    return rows


class HTMAMarkitTickTests(unittest.TestCase):
    def test_parse_sorts_and_deduplicates_xt_rows(self):
        payload = {"returnCode": 0, "result": [
            {"t": 1700003600, "o": "11", "h": "12", "l": "10", "c": "11.5", "s": "abc_usdt"},
            {"t": 1700000000, "o": "10", "h": "11", "l": "9", "c": "10.5", "s": "abc_usdt"},
            {"t": 1700000000, "o": "10", "h": "11", "l": "9", "c": "10.5", "s": "abc_usdt"},
        ]}
        rows = parse_candles(payload, "abc_usdt")
        self.assertEqual(len(rows), 2)
        self.assertLess(rows[0]["timestamp_ms"], rows[1]["timestamp_ms"])

    def test_closed_candles_excludes_in_progress_bar(self):
        rows = make_candles(3)
        now = rows[-1]["timestamp_ms"] + INTERVAL_MS["1h"] - 1
        closed = closed_candles(rows, "1h", now)
        self.assertEqual(len(closed), 2)

    def test_validation_rejects_insufficient_or_stale_history(self):
        rows = make_candles(101)
        ok, reason = validate_candles(rows, "1h", rows[-1]["timestamp_ms"] + INTERVAL_MS["1h"])
        self.assertFalse(ok)
        self.assertEqual(reason, "insufficient_history")

    def test_calculation_is_deterministic_and_targets_are_symmetric(self):
        rows = make_candles()
        result = calculate(rows)
        self.assertIn(result["trend"], {"bullish", "bearish", "neutral"})
        self.assertTrue(result["signals"])
        for signal in result["signals"]:
            risk = abs(signal["entry"] - signal["sl"])
            if signal["direction"] == "LONG":
                self.assertAlmostEqual(signal["tp1"] - signal["entry"], risk)
                self.assertAlmostEqual(signal["tp2"] - signal["entry"], 2 * risk)
                self.assertAlmostEqual(signal["tp3"] - signal["entry"], 3 * risk)
                self.assertLess(signal["sl"], signal["entry"])
            else:
                self.assertAlmostEqual(signal["entry"] - signal["tp1"], risk)
                self.assertAlmostEqual(signal["entry"] - signal["tp2"], 2 * risk)
                self.assertAlmostEqual(signal["entry"] - signal["tp3"], 3 * risk)
                self.assertGreater(signal["sl"], signal["entry"])

    def test_future_extension_does_not_change_prior_signal_history(self):
        rows = make_candles(220)
        prefix = calculate(rows[:180])
        extended = calculate(rows)
        self.assertEqual(prefix["signals"], extended["signals"][:len(prefix["signals"])])

    def test_signal_card_uses_project_persian_layout_and_disclaimer(self):
        result = calculate(make_candles())
        signal = result["signals"][-1]
        text = format_signal("btc_usdt", "1h", signal, now_ms=signal["timestamp_ms"] + INTERVAL_MS["1h"])
        self.assertIn("سیگنال", text)
        self.assertIn("\n", text)
        self.assertNotIn("\\n", text)
        self.assertIn("HTMA [MarkitTick]", text)
        self.assertIn("اهداف سود", text)
        self.assertIn("+1R", text)
        self.assertIn("+2R", text)
        self.assertIn("+3R", text)
        self.assertIn("ربات سفارش ثبت نمی‌کند", text)

    def test_telegram_delivery_is_disabled_by_default(self):
        report = {"timeframe": "1h", "results": []}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"HTMA_TELEGRAM_SEND_ENABLED": "0"}, clear=False):
            state_path = os.path.join(tmp, "state.json")
            result = deliver_telegram(report, state_path=state_path)
            self.assertTrue(result["suppressed"])
            self.assertFalse(os.path.exists(state_path))



    def test_contract_symbol_list_normalizes_exchange_symbol_formats(self):
        from htma_markittick import fetch_contract_symbols, normalize_contract_symbol
        calls=[]
        payload={"returnCode":0,"result":[{"symbol":"BTC_USDT"},{"symbol":"ethusdt"},{"name":"ignored"}]}
        symbols=fetch_contract_symbols(lambda url: calls.append(url) or payload)
        self.assertEqual(symbols,{"btcusdt","ethusdt"})
        self.assertEqual(normalize_contract_symbol("SHIB/USDT"),"shibusdt")
        self.assertIn("/future/market/v3/public/symbol/list",calls[0])

    def test_contract_preflight_falls_back_to_all_tickers_response(self):
        from htma_markittick import fetch_contract_symbols, TICKER_LIST
        calls=[]
        responses=[
            {"result":{"unexpected":"object"}},
            {"returnCode":0,"result":[{"s":"BTC_USDT"},{"s":"ETHUSDT"}]},
        ]
        def fetch_json(url):
            calls.append(url)
            return responses[len(calls)-1]
        symbols=fetch_contract_symbols(fetch_json)
        self.assertEqual(symbols,{"btcusdt","ethusdt"})
        self.assertEqual(calls[-1],TICKER_LIST)
        self.assertEqual(len(calls),2)

    def test_xt_market_error_reports_nested_invalid_symbol_code(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self): return b'{"returnCode":1,"error":{"code":"invalid_symbol","msg":"Symbol does not exist"}}'
        with patch("htma_markittick.urllib.request.urlopen",return_value=Response()):
            with self.assertRaisesRegex(ValueError,"invalid_symbol"):
                _get_json("https://fapi.xt.com/test")

if __name__ == "__main__":
    unittest.main()
