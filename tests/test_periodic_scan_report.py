import unittest
from unittest.mock import patch

import futures_alerts


class PeriodicScanReportTests(unittest.TestCase):
    def test_empty_report_does_not_claim_symbols_were_scanned(self):
        report = futures_alerts.empty_scan_report()
        self.assertEqual(report["discovered"], 0)
        self.assertEqual(report["checked"], 0)
        self.assertEqual(report["rejected"], 0)
        self.assertEqual(report["best"], [])
        self.assertEqual(report["symbol_trends"], [])

    def test_accumulates_real_counts_and_top_candidates_until_delivery(self):
        state = {}
        futures_alerts.accumulate_scan_report(state, {
            "discovered": 50, "checked": 42, "rejected": 40, "qualified": 2,
            "cooldown": 3,
            "best": [{"symbol": "eth_usdt", "side": "LONG", "score": 88, "confirmations": 7}],
        })
        window = futures_alerts.accumulate_scan_report(state, {
            "discovered": 48, "checked": 45, "rejected": 45, "qualified": 0,
            "skipped_reason": "BTC 4H/1H mismatch",
        })
        self.assertEqual(window["cycles"], 2)
        self.assertEqual(window["discovered"], 98)
        self.assertEqual(window["checked"], 87)
        self.assertEqual(window["rejected"], 85)
        self.assertEqual(window["qualified"], 2)
        self.assertEqual(window["skipped"]["BTC 4H/1H mismatch"], 1)
        self.assertEqual(window["best"][0]["symbol"], "eth_usdt")

    def test_report_formats_best_candidate_and_manual_approval_safety(self):
        message = futures_alerts.format_scan_report({
            "discovered": 50, "checked": 46, "rejected": 44, "qualified": 2,
            "cooldown": 1, "skipped": {},
            "best": [{"symbol": "eth_usdt", "side": "LONG", "score": 90, "confirmations": 8}],
        })
        self.assertIn("شناسایی‌شده: <b>50</b>", message)
        self.assertIn("بررسی‌شده: <b>46</b>", message)
        self.assertIn("فیلترشده: <b>44</b>", message)
        self.assertIn("ETH/USDT", message)
        self.assertIn("تأیید انسانی", message)

    def test_btc_mismatch_is_not_a_global_scan_skip_reason(self):
        # The report records completed symbol work regardless of BTC regime.
        report = futures_alerts.empty_scan_report()
        report.update({"discovered": 50, "checked": 50, "rejected": 48})
        window = futures_alerts.accumulate_scan_report({}, report)
        message = futures_alerts.format_scan_report(window)
        self.assertIn("شناسایی‌شده: <b>50</b>", message)
        self.assertIn("بررسی‌شده: <b>50</b>", message)
        self.assertNotIn("عدم هم‌جهتی روند بیت‌کوین", message)

    def test_skipped_scan_report_keeps_checked_count_at_zero_and_explains_reason(self):
        state = {}
        window = futures_alerts.accumulate_scan_report(state, {
            **futures_alerts.empty_scan_report(),
            "skipped_reason": "عدم هم‌جهتی روند بیت‌کوین در ۴ساعت و ۱ساعت (BEARISH/BULLISH)",
        })
        message = futures_alerts.format_scan_report(window)
        self.assertIn("بررسی‌شده: <b>0</b>", message)
        self.assertIn("چرخه‌های متوقف‌شده", message)
        self.assertIn("عدم هم‌جهتی روند بیت‌کوین", message)

    def test_each_symbol_is_trend_scanned_when_btc_timeframes_diverge(self):
        state = {"cooldowns": {}, "last_signal": {}}
        report = futures_alerts.empty_scan_report()
        now = 1_796_774_500_000
        def candle_rows(interval):
            step = futures_alerts.INTERVAL_MS[interval]
            return [{"time": now - step * (80 - i) - 1000, "open": 99, "high": 101,
                     "low": 98, "close": 100, "volume": 200} for i in range(80)]
        with patch.object(futures_alerts, "now_ms", return_value=now), \\
             patch.object(futures_alerts, "get_liquid_symbols", return_value=["eth_usdt"]), \\
             patch.object(futures_alerts, "get_klines", side_effect=lambda sym, interval, limit: candle_rows(interval)), \\
             patch.object(futures_alerts, "closed_only", side_effect=lambda rows, interval, now=None: rows), \\
             patch.object(futures_alerts, "trend_from_closed_1h", side_effect=["BEARISH", "BULLISH"]), \\
             patch.object(futures_alerts, "evaluate_setup", return_value=(None, "trend_mismatch")):
            futures_alerts.scan_for_entries(
                positions={}, state=state, btc_trend="BULLISH",
                can_persist=False, diag_counts={}, allow_entries=False,
                btc_trend_4h="BEARISH", scan_report=report,
            )
        self.assertEqual(report["discovered"], 1)
        self.assertEqual(report["checked"], 1)
        self.assertEqual(report["symbol_trends"][0]["symbol"], "eth_usdt")
        self.assertEqual(report["symbol_trends"][0]["trend_4h"], "BULLISH")
        self.assertEqual(report["symbol_trends"][0]["trend_1h"], "BEARISH")
        self.assertEqual(report["symbol_trends"][0]["status"], "روندها ناهمسو")

    def test_report_shows_each_symbols_independent_timeframes(self):
        window = futures_alerts.accumulate_scan_report({}, {
            **futures_alerts.empty_scan_report(),
            "discovered": 2, "checked": 2,
            "symbol_trends": [
                {"symbol": "eth_usdt", "trend_4h": "BULLISH", "trend_1h": "BEARISH", "status": "روندها ناهمسو"},
                {"symbol": "sol_usdt", "trend_4h": "BULLISH", "trend_1h": "BULLISH", "status": "فرصت بالقوه"},
            ],
        })
        message = futures_alerts.format_scan_report(window)
        self.assertIn("ETH/USDT", message)
        self.assertIn("SOL/USDT", message)
        self.assertIn("۴H", message)
        self.assertIn("۱H", message)
        self.assertIn("روند ۴ساعته صعودی", message)
        self.assertIn("هم‌جهت", message)
        self.assertIn("ناهمسو", message)
        self.assertIn("صعودی", message)
        self.assertIn("نزولی", message)

    def test_long_multi_symbol_report_is_split_for_telegram(self):
        report = "\n".join(f"• COIN{i}/USDT | 4H: صعودی | 1H: نزولی" for i in range(150))
        chunks = futures_alerts.split_telegram_report(report)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= 2800 for chunk in chunks))
        self.assertEqual(sum(len(chunk.splitlines()) for chunk in chunks), 150)

    def test_scheduled_five_minute_tick_always_triggers_channel_report(self):
        self.assertTrue(futures_alerts.radar_heartbeat_due(1000, 1100, event_name="schedule"))

    def test_manual_and_push_runs_still_respect_heartbeat_interval(self):
        self.assertFalse(futures_alerts.radar_heartbeat_due(1000, 1100, event_name="workflow_dispatch"))
        self.assertTrue(futures_alerts.radar_heartbeat_due(1000, 1300, event_name="push"))

    def test_report_says_no_qualified_opportunity_when_none_exists(self):
        message = futures_alerts.format_scan_report(futures_alerts.empty_scan_report())
        self.assertIn("فرصت واجد شرایطی پیدا نشد", message)



    def test_closed_candle_validation_rejects_stale_duplicate_and_gapped_data(self):
        now = 10_000_000
        interval = futures_alerts.INTERVAL_MS["15m"]
        good = [
            {"time": now - interval * 2 - 1000},
            {"time": now - interval - 1000},
        ]
        self.assertEqual(futures_alerts.validate_closed_candles(good, "15m", now), (True, "ok"))
        stale = [{"time": now - interval * 5}, {"time": now - interval * 4}]
        self.assertEqual(futures_alerts.validate_closed_candles(stale, "15m", now)[1], "stale_data")
        duplicate = [good[0], good[0]]
        self.assertEqual(futures_alerts.validate_closed_candles(duplicate, "15m", now)[1], "candle_order")
        gap = [{"time": now - int(interval * 4.2)}, {"time": now - int(interval * 2.6)}]
        self.assertEqual(futures_alerts.validate_closed_candles(gap, "15m", now)[1], "candle_gap")

    def test_candle_cache_reuses_fresh_snapshot_and_persists_atomically(self):
        import tempfile
        from pathlib import Path
        original_path = futures_alerts.CANDLE_CACHE_FILE
        original_cache = futures_alerts._CANDLE_CACHE
        original_dirty = futures_alerts._CANDLE_CACHE_DIRTY
        try:
            with tempfile.TemporaryDirectory() as directory:
                futures_alerts.CANDLE_CACHE_FILE = str(Path(directory) / "candles.json")
                futures_alerts._CANDLE_CACHE = {}
                futures_alerts._CANDLE_CACHE_DIRTY = False
                payload = {"returnCode": 0, "result": [
                    {"t": "1796838000000", "o": "1", "h": "2", "l": "0.5", "c": "1.5", "v": "10"}
                ]}
                with patch.object(futures_alerts, "http_get_json", return_value=payload) as request, patch.object(futures_alerts.time, "time", return_value=1796839000):
                    first = futures_alerts.get_klines("eth_usdt", "1h", 80)
                    second = futures_alerts.get_klines("eth_usdt", "1h", 80)
                self.assertEqual(first, second)
                request.assert_called_once()
                self.assertTrue(futures_alerts.save_candle_cache())
                self.assertTrue(Path(futures_alerts.CANDLE_CACHE_FILE).exists())
        finally:
            futures_alerts.CANDLE_CACHE_FILE = original_path
            futures_alerts._CANDLE_CACHE = original_cache
            futures_alerts._CANDLE_CACHE_DIRTY = original_dirty

    def test_scan_universe_default_is_configured_for_up_to_500_symbols(self):
        self.assertGreaterEqual(futures_alerts.MAX_SCAN_SYMBOLS, 50)
        self.assertLessEqual(futures_alerts.MAX_SCAN_SYMBOLS, 500)


if __name__ == "__main__":
    unittest.main()
