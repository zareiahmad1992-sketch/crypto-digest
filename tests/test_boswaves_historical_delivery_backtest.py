import unittest

from boswaves_historical_delivery_backtest import (
    next_scan_slot, replay_symbol, summarize, fetch_candles_range,
)


def make_candles(closes, width=1.0):
    rows = []
    for i, close in enumerate(closes):
        rows.append({
            "timestamp_ms": 1_700_000_000_000 + i * 900_000,
            "open": close, "high": close + width / 2,
            "low": close - width / 2, "close": close, "volume": 100.0,
        })
    return rows


class HistoricalDeliveryBacktestTests(unittest.TestCase):
    def test_next_scan_slot_is_strictly_later_even_on_cron_boundary(self):
        self.assertEqual(next_scan_slot(900_000), 1_200_000)
        self.assertEqual(next_scan_slot(901_000), 1_200_000)
        self.assertEqual(next_scan_slot(1_199_999), 1_200_000)

    def test_replay_emits_simulated_events_without_live_delivery(self):
        closes = [100.0] * 130 + [90.0] * 10 + [90.0 + 2.0 * i for i in range(30)]
        candles = make_candles(closes)
        events = replay_symbol("abc_usdt", candles, "15m")
        self.assertTrue(events)
        self.assertTrue(all(e["delivery_mode"] == "simulated_only_no_telegram" for e in events))
        self.assertTrue(all(e["simulated_detection_ms"] > e["candle_close_ms"] for e in events))
        self.assertTrue(all(0 < e["schedule_delay_seconds"] <= 300 for e in events))

    def test_summary_explicitly_reports_zero_telegram_calls(self):
        events = [{
            "symbol": "abc_usdt", "trade_id": "abc_usdt:1",
            "schedule_delay_seconds": 300,
        }]
        report = summarize(events, ["abc_usdt", "def_usdt"], 1_700_000_000_000, 1_700_001_000_000)
        self.assertEqual(report["simulated_messages"], 1)
        self.assertEqual(report["telegram_api_calls"], 0)
        self.assertEqual(report["symbols_without_signals"], 1)

    def test_historical_pagination_uses_exclusive_cursor_and_deduplicates(self):
        calls = []
        base = 1_700_000_000_000
        def fake(url, params=None):
            calls.append(dict(params))
            if len(calls) == 1:
                return {"returnCode": 0, "result": [
                    {"t": base + 900_000, "o": "2", "h": "3", "l": "1", "c": "2", "s": "abc_usdt"},
                    {"t": base, "o": "1", "h": "2", "l": "0.5", "c": "1", "s": "abc_usdt"},
                ]}
            return {"returnCode": 0, "result": []}
        rows = fetch_candles_range("abc_usdt", "15m", base, base + 1_800_000, fetch_json=fake, sleep=lambda _: None)
        self.assertEqual(len(rows), 2)
        self.assertEqual(calls[0]["limit"], 1500)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["startTime"], base)


if __name__ == "__main__":
    unittest.main()
