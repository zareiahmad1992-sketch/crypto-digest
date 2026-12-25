import unittest

from htma_lifecycle import (
    SUPPRESSED_SYMBOLS,
    direction_performance_label,
    entry_message,
    is_backtest_highlight,
    refresh_performance_highlights,
)


def trade(direction, realized_r, index):
    return {
        "closed": True,
        "direction": direction,
        "realized_r": realized_r,
        "entry_ts": 1_700_000_000_000 + index,
        "exit_ts": 1_700_000_000_100 + index,
    }


class DirectionalWeakCoinTests(unittest.TestCase):
    def test_overall_weak_coin_can_keep_only_its_proven_direction(self):
        # GRT is negative overall, but its LONG history passes all directional
        # thresholds while SHORT is consistently negative.
        state = {
            "symbols": {
                "grt_usdt": {
                    "active": None,
                    "history": [
                        trade("LONG", 1.0, 1),
                        trade("LONG", 1.0, 2),
                        trade("LONG", 0.5, 3),
                        trade("SHORT", -1.0, 4),
                        trade("SHORT", -1.0, 5),
                        trade("SHORT", -1.0, 6),
                    ],
                }
            }
        }
        refresh_performance_highlights(state)

        self.assertIn("grt_usdt", SUPPRESSED_SYMBOLS)
        self.assertNotIn("grt_usdt", state["strong_performer_profiles"])
        self.assertTrue(is_backtest_highlight("grt_usdt", "LONG"))
        self.assertFalse(is_backtest_highlight("grt_usdt", "SHORT"))
        self.assertIn("grt_usdt:LONG", state["strong_performer_direction_profiles"])
        self.assertNotIn("grt_usdt:SHORT", state["strong_performer_direction_profiles"])

    def test_directional_tiers_are_separate_and_strategy_scoped(self):
        state = {
            "symbols": {
                "etc_usdt": {
                    "history": [
                        trade("LONG", 1.0, 1),
                        trade("LONG", 1.0, 2),
                        trade("LONG", 1.0, 3),
                        trade("LONG", 1.0, 4),
                        trade("LONG", -1.0, 5),
                    ]
                },
                "tia_usdt": {
                    "history": [
                        trade("LONG", 0.5, 10),
                        trade("LONG", 0.5, 11),
                        trade("LONG", -0.1, 12),
                        trade("LONG", -0.1, 13),
                        trade("SHORT", 0.5, 14),
                        trade("SHORT", 0.5, 15),
                        trade("SHORT", -0.1, 16),
                        trade("SHORT", -0.1, 17),
                    ]
                },
                "op_usdt": {
                    "history": [
                        trade("SHORT", 0.5, 20),
                        trade("SHORT", 0.1, 21),
                        trade("SHORT", -0.3, 22),
                    ]
                },
            }
        }
        refresh_performance_highlights(state)

        self.assertIn("عملکرد عالی", direction_performance_label("etc_usdt", "LONG"))
        self.assertIn("خوب", direction_performance_label("tia_usdt", "LONG"))
        self.assertIn("خوب", direction_performance_label("tia_usdt", "SHORT"))
        self.assertIn("نسبتاً خوب", direction_performance_label("op_usdt", "SHORT"))
        self.assertIn("در حال ارزیابی", direction_performance_label("etc_usdt", "SHORT"))

    def test_trend_macd_label_does_not_reuse_legacy_short_history(self):
        state = {
            "symbols": {
                "tia_usdt": {
                    "history": [
                        trade("SHORT", 0.5, 30),
                        trade("SHORT", 0.5, 31),
                        trade("SHORT", -0.1, 32),
                        trade("SHORT", -0.1, 33),
                        {**trade("SHORT", 0.5, 34), "strategy": "TREND_MACD"},
                        {**trade("SHORT", 0.1, 35), "strategy": "TREND_MACD"},
                        {**trade("SHORT", -0.3, 36), "strategy": "TREND_MACD"},
                    ]
                }
            }
        }
        refresh_performance_highlights(state)
        legacy = direction_performance_label("tia_usdt", "SHORT", "HTMA_MARKITTICK")
        trend_macd = direction_performance_label("tia_usdt", "SHORT", "TREND_MACD")
        self.assertIn("خوب", legacy)
        self.assertIn("نسبتاً خوب", trend_macd)

    def test_entry_message_uses_correct_strategy_specific_direction_tier(self):
        state = {
            "symbols": {
                "tia_usdt": {
                    "history": [
                        {**trade("SHORT", 0.5, 40), "strategy": "HTMA_MARKITTICK"},
                        {**trade("SHORT", 0.5, 41), "strategy": "HTMA_MARKITTICK"},
                        {**trade("SHORT", -0.1, 42), "strategy": "HTMA_MARKITTICK"},
                        {**trade("SHORT", -0.1, 43), "strategy": "HTMA_MARKITTICK"},
                        {**trade("SHORT", 0.5, 44), "strategy": "TREND_MACD"},
                        {**trade("SHORT", 0.1, 45), "strategy": "TREND_MACD"},
                        {**trade("SHORT", -0.3, 46), "strategy": "TREND_MACD"},
                    ]
                }
            }
        }
        refresh_performance_highlights(state)
        sig = {
            "direction": "SHORT", "timestamp_ms": 1_700_000_000_000,
            "entry": 10.0, "atr": 0.5, "risk_distance": 1.0,
            "sl": 11.0, "tp1": 9.0, "tp2": 8.0, "tp3": 7.0,
        }
        position = {
            "symbol": "tia_usdt", "timeframe": "1h", "direction": "SHORT",
            "strategy": "TREND_MACD", "trade_id": "tia_usdt:1h:1700000000000:trend_macd",
            "trace_id": "HTMA-TM-TIAUSDT-1H-SHORT-1700000000000",
        }
        message = entry_message(position, sig, 1_700_000_100_000)
        self.assertIn("نسبتاً خوب", message)
        self.assertNotIn("عملکرد خوب در SHORT", message)

    def test_negative_direction_does_not_pass_strong_gate(self):
        state = {
            "symbols": {
                "trx_usdt": {
                    "active": None,
                    "history": [
                        trade("SHORT", -1.0, 1),
                        trade("SHORT", -1.0, 2),
                        trade("SHORT", -1.0, 3),
                    ],
                }
            }
        }
        refresh_performance_highlights(state)
        self.assertFalse(is_backtest_highlight("trx_usdt", "SHORT"))


if __name__ == "__main__":
    unittest.main()
