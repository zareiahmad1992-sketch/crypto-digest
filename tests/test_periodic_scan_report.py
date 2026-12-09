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
        self.assertIn("ارزهای شناسایی‌شده: <b>50</b>", message)
        self.assertIn("ارزهای بررسی‌شده: <b>46</b>", message)
        self.assertIn("فرصت‌های ردشده: <b>44</b>", message)
        self.assertIn("ETH/USDT", message)
        self.assertIn("تأیید انسانی", message)

    def test_btc_mismatch_is_not_a_global_scan_skip_reason(self):
        # The report records completed symbol work regardless of BTC regime.
        report = futures_alerts.empty_scan_report()
        report.update({"discovered": 50, "checked": 50, "rejected": 48})
        window = futures_alerts.accumulate_scan_report({}, report)
        message = futures_alerts.format_scan_report(window)
        self.assertIn("ارزهای شناسایی‌شده: <b>50</b>", message)
        self.assertIn("ارزهای بررسی‌شده: <b>50</b>", message)
        self.assertNotIn("عدم هم‌جهتی روند بیت‌کوین", message)

    def test_skipped_scan_report_keeps_checked_count_at_zero_and_explains_reason(self):
        state = {}
        window = futures_alerts.accumulate_scan_report(state, {
            **futures_alerts.empty_scan_report(),
            "skipped_reason": "عدم هم‌جهتی روند بیت‌کوین در ۴ساعت و ۱ساعت (BEARISH/BULLISH)",
        })
        message = futures_alerts.format_scan_report(window)
        self.assertIn("ارزهای بررسی‌شده: <b>0</b>", message)
        self.assertIn("چرخه‌های متوقف‌شده", message)
        self.assertIn("عدم هم‌جهتی روند بیت‌کوین", message)

    def test_each_symbol_is_trend_scanned_when_btc_timeframes_diverge(self):
        state = {"cooldowns": {}, "last_signal": {}}
        report = futures_alerts.empty_scan_report()
        candle_rows = [{"time": 1, "close": 100}] * 80
        with patch.object(futures_alerts, "get_liquid_symbols", return_value=["eth_usdt"]), \
             patch.object(futures_alerts, "get_klines", return_value=candle_rows), \
             patch.object(futures_alerts, "closed_only", side_effect=lambda rows, interval, now=None: rows), \
             patch.object(futures_alerts, "trend_from_closed_1h", side_effect=["BEARISH", "BULLISH"]), \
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


    def test_report_groups_symbols_by_four_hour_trend_and_shows_alignment(self):
        report = {
            **futures_alerts.empty_scan_report(),
            "discovered": 3, "checked": 3,
            "symbol_trends": [
                {"symbol": "btc_usdt", "trend_4h": "BULLISH", "trend_1h": "BULLISH", "status": "فرصت بالقوه"},
                {"symbol": "eth_usdt", "trend_4h": "BULLISH", "trend_1h": "BEARISH", "status": "روندها ناهمسو"},
                {"symbol": "sol_usdt", "trend_4h": "BEARISH", "trend_1h": "BEARISH", "status": "فیلتر شد"},
            ],
        }
        message = futures_alerts.format_scan_report(report)
        self.assertIn("روند ۴ساعته صعودی (2)", message)
        self.assertIn("روند ۴ساعته نزولی (1)", message)
        self.assertIn("هم‌جهت ۴H/۱H: <b>2</b>", message)
        self.assertIn("ناهمسو: <b>1</b>", message)
        self.assertLess(message.index("BTC/USDT"), message.index("SOL/USDT"))

    def test_report_contains_no_raw_exchange_symbol_suffix(self):
        message = futures_alerts.format_scan_report({
            **futures_alerts.empty_scan_report(),
            "symbol_trends": [{"symbol": "1000bonk_usdt", "trend_4h": "NEUTRAL", "trend_1h": "UNKNOWN", "status": "داده ناکافی"}],
        })
        self.assertIn("1000BONK/USDT", message)
        self.assertNotIn("1000bonk_usdt", message)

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


if __name__ == "__main__":
    unittest.main()
