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
            "confluence_score": 75,
        }))
        self.assertFalse(fa.is_high_quality_signal({
            "confirmation_count": 5,
            "required_confirmation_count": 5,
            "confluence_score": 74,
        }))
        self.assertFalse(fa.is_high_quality_signal({
            "confirmation_count": 3,
            "required_confirmation_count": 4,
            "confluence_score": 90,
        }))


class FocusUniverseTests(unittest.TestCase):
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
