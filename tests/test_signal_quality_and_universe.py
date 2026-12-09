import unittest
from datetime import datetime, timezone

import futures_alerts as fa


class SignalQualityTests(unittest.TestCase):
    def test_missing_optional_data_is_not_counted_as_failed_confirmation(self):
        flags = [True, True, True, True, False, None, None, None, None]
        passed, available, required = fa.confirmation_quality(flags)
        self.assertEqual((passed, available, required), (4, 5, 4))

    def test_more_available_data_raises_required_confirmation_count(self):
        flags = [True, True, True, True, False, True, False, True, None]
        passed, available, required = fa.confirmation_quality(flags)
        self.assertEqual((passed, available, required), (6, 8, 6))

    def test_only_high_score_and_required_confirmations_are_displayed(self):
        self.assertTrue(fa.is_high_quality_signal({
            "confirmation_count": 4,
            "required_confirmation_count": 4,
            "available_confirmation_count": 5,
            "confluence_score": 75,
        }))
        self.assertFalse(fa.is_high_quality_signal({
            "confirmation_count": 5,
            "required_confirmation_count": 5,
            "available_confirmation_count": 6,
            "confluence_score": 74,
        }))
        self.assertFalse(fa.is_high_quality_signal({
            "confirmation_count": 3,
            "required_confirmation_count": 4,
            "available_confirmation_count": 5,
            "confluence_score": 90,
        }))


class FocusUniverseTests(unittest.TestCase):

    def test_signal_grades_keep_watch_only_below_entry_quality(self):
        self.assertEqual(fa.signal_grade({
            "confirmation_count": 5, "available_confirmation_count": 5,
            "confluence_score": 90, "gate_reasons": [],
        }), "A+")
        self.assertEqual(fa.signal_grade({
            "confirmation_count": 4, "available_confirmation_count": 5,
            "confluence_score": 78, "gate_reasons": [],
        }), "A")
        self.assertEqual(fa.signal_grade({
            "confirmation_count": 4, "available_confirmation_count": 5,
            "confluence_score": 70, "gate_reasons": [],
        }), "B")
        self.assertFalse(fa.is_high_quality_signal({
            "confirmation_count": 4, "available_confirmation_count": 5,
            "confluence_score": 70, "gate_reasons": [],
        }))

    def test_failed_soft_gate_is_graded_c_even_with_high_score(self):
        self.assertEqual(fa.signal_grade({
            "confirmation_count": 5, "available_confirmation_count": 5,
            "confluence_score": 99, "gate_reasons": ["volume"],
        }), "C")

    def test_missing_core_quality_gate_blocks_entry_even_if_score_is_high(self):
        self.assertFalse(fa.is_high_quality_signal({
            "confirmation_count": 5, "available_confirmation_count": 5,
            "confluence_score": 95, "gate_reasons": ["volume"],
        }))

    def test_default_scan_universe_cap_is_30_symbols(self):
        self.assertEqual(fa.MAX_SCAN_SYMBOLS, 30)

    def test_dynamic_universe_ranks_active_usdt_perpetuals_by_turnover(self):
        original = fa.http_get_json
        def fake(url, params=None, retries=2, timeout=10):
            if url.endswith("/future/market/v3/public/symbol/list"):
                return {"returnCode": 0, "result": [
                    {"symbol": "btc_usdt", "contractType": "perpetual", "quoteCoin": "USDT", "tradeSwitch": True},
                    {"symbol": "eth_usdt", "contractType": "perpetual", "quoteCoin": "USDT", "tradeSwitch": True},
                    {"symbol": "newcoin_usdt", "contractType": "perpetual", "quoteCoin": "USDT", "tradeSwitch": True},
                    {"symbol": "foo_usdt", "contractType": "delivery", "quoteCoin": "USDT", "tradeSwitch": True},
                    {"symbol": "bar_btc", "contractType": "perpetual", "quoteCoin": "BTC", "tradeSwitch": True},
                ]}
            return {"returnCode": 0, "result": [
                {"s": "btc_usdt", "v": "10000000"},
                {"s": "eth_usdt", "v": "20000000"},
                {"s": "newcoin_usdt", "v": "99000000"},
                {"s": "foo_usdt", "v": "90000000"},
                {"s": "bar_btc", "v": "80000000"},
            ]}
        fa.http_get_json = fake
        try:
            self.assertEqual(fa.get_liquid_symbols(2), ["btc_usdt", "eth_usdt"])
        finally:
            fa.http_get_json = original

    def test_empty_v3_metadata_recovers_from_documented_v1_symbol_list(self):
        original = fa.http_get_json
        def fake(url, params=None, retries=2, timeout=10):
            if url.endswith("/future/market/v3/public/symbol/list"):
                return {"returnCode": 0, "result": []}
            if url.endswith("/future/market/v1/public/symbol/list"):
                return {"returnCode": 0, "result": [
                    {"symbol": "btc_usdt", "contractType": "perpetual", "quoteCoin": "USDT", "tradeSwitch": True},
                    {"symbol": "newcoin_usdt", "contractType": "perpetual", "quoteCoin": "USDT", "tradeSwitch": True},
                    {"symbol": "dated_usdt", "contractType": "delivery", "quoteCoin": "USDT", "tradeSwitch": True},
                ]}
            return {"returnCode": 0, "result": [
                {"s": "btc_usdt", "v": "10000000"},
                {"s": "newcoin_usdt", "v": "20000000"},
                {"s": "dated_usdt", "v": "90000000"},
            ]}
        fa.http_get_json = fake
        try:
            selected = fa.get_liquid_symbols(10)
            self.assertIn("btc_usdt", selected)
            self.assertNotIn("newcoin_usdt", selected)
            self.assertNotIn("dated_usdt", selected)
        finally:
            fa.http_get_json = original

    def test_universe_uses_valid_tickers_when_turnover_threshold_excludes_everything(self):
        original = fa.http_get_json
        original_threshold = fa.MIN_24H_TURNOVER_USDT
        def fake(url, params=None, retries=2, timeout=10):
            if url.endswith("/future/market/v3/public/symbol/list"):
                return {"returnCode": 0, "result": [
                    {"symbol": "btc_usdt", "contractType": "perpetual", "quoteCoin": "USDT", "tradeSwitch": True},
                    {"symbol": "newcoin_usdt", "contractType": "perpetual", "quoteCoin": "USDT", "tradeSwitch": True},
                ]}
            return {"returnCode": 0, "result": [
                {"s": "btc_usdt", "v": "10"},
                {"s": "newcoin_usdt", "v": "20"},
            ]}
        fa.http_get_json = fake
        fa.MIN_24H_TURNOVER_USDT = 250000
        try:
            selected = fa.get_liquid_symbols(10)
            self.assertNotIn("newcoin_usdt", selected)
            self.assertIn("btc_usdt", selected)
        finally:
            fa.http_get_json = original
            fa.MIN_24H_TURNOVER_USDT = original_threshold

    def test_universe_uses_configuration_when_ticker_feed_is_unavailable(self):
        original = fa.http_get_json
        def fake(url, params=None, retries=2, timeout=10):
            if url.endswith("/future/market/v3/public/symbol/list"):
                return {"returnCode": 0, "result": [
                    {"symbol": "btc_usdt", "contractType": "perpetual", "quoteCoin": "USDT", "tradeSwitch": True},
                    {"symbol": "newcoin_usdt", "contractType": "perpetual", "quoteCoin": "USDT", "tradeSwitch": True},
                    {"symbol": "oldcoin_usdt", "contractType": "delivery", "quoteCoin": "USDT", "tradeSwitch": True},
                ]}
            return None
        fa.http_get_json = fake
        try:
            selected = fa.get_liquid_symbols(20)
            self.assertNotIn("newcoin_usdt", selected)
            self.assertNotIn("oldcoin_usdt", selected)
        finally:
            fa.http_get_json = original

    def test_directional_correlation_recognizes_same_risk_direction(self):
        a = [{"time": i * 900000, "close": 100 + i} for i in range(40)]
        b = [{"time": i * 900000, "close": 200 + 2 * i} for i in range(40)]
        same = fa.directional_return_correlation(a, b, "LONG", "LONG")
        opposite = fa.directional_return_correlation(a, b, "LONG", "SHORT")
        self.assertGreater(same, 0.95)
        self.assertLess(opposite, -0.95)

    def test_insufficient_per_symbol_history_keeps_core_universe(self):
        now = int(datetime(2026, 12, 6, tzinfo=timezone.utc).timestamp() * 1000)
        history = [
            {"id": f"trade-{i}", "symbol": "btc_usdt", "close_ms": now - i * 60_000, "r_net": 0.5, "features": {"confirmation_count": 5}}
            for i in range(10)
        ]
        self.assertEqual(fa.select_focus_symbols(history, now), fa.CORE_SYMBOLS)

    def test_legacy_records_do_not_qualify_symbols(self):
        now = int(datetime(2026, 12, 6, tzinfo=timezone.utc).timestamp() * 1000)
        history = []
        for i in range(fa.SYMBOL_MIN_SAMPLE):
            history.append({
                "id": f"Llegacy-{i}",
                "symbol": fa.CORE_SYMBOLS[0],
                "close_ms": now - i * 60_000,
                "r_net": 1.0,
                "features": {"confirmation_count": 9},
            })
        self.assertEqual(fa.select_focus_symbols(history, now), fa.CORE_SYMBOLS)

    def test_universe_is_narrowed_only_when_six_symbols_pass_minimum_sample(self):
        now = int(datetime(2026, 12, 6, tzinfo=timezone.utc).timestamp() * 1000)
        history = []
        for symbol in fa.CORE_SYMBOLS[:6]:
            for i in range(fa.SYMBOL_MIN_SAMPLE):
                history.append({
                    "symbol": symbol,
                    "close_ms": now - (fa.SYMBOL_MIN_SAMPLE - i) * 60_000,
                    "r_net": 0.3 if i % 3 else -0.1,
                    "id": f"{symbol}-{i}",
                    "features": {"confirmation_count": 5},
                })
        selected = fa.select_focus_symbols(history, now)
        self.assertEqual(len(selected), fa.FOCUS_SYMBOL_COUNT)
        self.assertEqual(set(selected), set(fa.CORE_SYMBOLS[:6]))


if __name__ == "__main__":
    unittest.main()



class ScanTimingTelemetryTests(unittest.TestCase):
    def test_duration_percentiles_use_nearest_rank_and_handle_empty_samples(self):
        self.assertEqual(fa._duration_percentile_ms([], 95), 0.0)
        self.assertEqual(fa._duration_percentile_ms([40, 10, 30, 20], 50), 20.0)
        self.assertEqual(fa._duration_percentile_ms([40, 10, 30, 20], 95), 40.0)

    def test_duration_percentiles_clamp_percentile_bounds(self):
        self.assertEqual(fa._duration_percentile_ms([3, 1, 2], -5), 1.0)
        self.assertEqual(fa._duration_percentile_ms([3, 1, 2], 150), 3.0)
