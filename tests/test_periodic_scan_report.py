import unittest

import futures_alerts


class PeriodicScanReportTests(unittest.TestCase):
    def test_empty_report_does_not_claim_symbols_were_scanned(self):
        report = futures_alerts.empty_scan_report()
        self.assertEqual(report["discovered"], 0)
        self.assertEqual(report["checked"], 0)
        self.assertEqual(report["rejected"], 0)
        self.assertEqual(report["best"], [])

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

    def test_btc_regime_gate_requires_directional_4h_1h_alignment(self):
        self.assertEqual(futures_alerts.btc_scan_gate_reason("BULLISH", "BULLISH"), "")
        self.assertEqual(futures_alerts.btc_scan_gate_reason("BEARISH", "BEARISH"), "")
        self.assertIn("عدم هم‌جهتی", futures_alerts.btc_scan_gate_reason("BEARISH", "BULLISH"))
        self.assertIn("جهت‌دار نیست", futures_alerts.btc_scan_gate_reason("UNKNOWN", "UNKNOWN"))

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

    def test_btc_paused_cycle_reports_discovered_universe_but_zero_checked(self):
        state = {}
        window = futures_alerts.accumulate_scan_report(state, {
            **futures_alerts.empty_scan_report(),
            "discovered": 50,
            "checked": 0,
            "skipped_reason": "عدم هم‌جهتی روند بیت‌کوین",
        })
        message = futures_alerts.format_scan_report(window)
        self.assertIn("ارزهای شناسایی‌شده: <b>50</b>", message)
        self.assertIn("ارزهای بررسی‌شده: <b>0</b>", message)
        self.assertIn("عدم هم‌جهتی روند بیت‌کوین", message)

    def test_report_says_no_qualified_opportunity_when_none_exists(self):
        message = futures_alerts.format_scan_report(futures_alerts.empty_scan_report())
        self.assertIn("فرصت واجد شرایطی پیدا نشد", message)


if __name__ == "__main__":
    unittest.main()
