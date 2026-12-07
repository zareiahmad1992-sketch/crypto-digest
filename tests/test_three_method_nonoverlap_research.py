import unittest

import three_method_nonoverlap_research as research


class ConfirmedPivotTests(unittest.TestCase):
    def test_pivot_is_available_only_at_right_confirmation_bar(self):
        rows = [
            {"high": 1.0, "low": 3.0},
            {"high": 2.0, "low": 2.0},
            {"high": 5.0, "low": 1.0},
            {"high": 3.0, "low": 2.0},
            {"high": 4.0, "low": 3.0},
        ]
        highs, lows = research.confirmed_pivots(rows, left=2, right=2)
        self.assertNotIn(2, highs)
        self.assertEqual(highs[4], (2, 5.0))
        self.assertEqual(lows[4], (2, 1.0))


class ExclusiveAllocatorTests(unittest.TestCase):
    @staticmethod
    def trade(symbol, strategy, entry, close, trigger=0):
        return {
            "symbol": symbol,
            "strategy": strategy,
            "strategy_priority": research.METHOD_PRIORITY[strategy],
            "entry_ms": entry,
            "close_ms": close,
            "trigger_ms": trigger,
            "signal_id": f"{symbol}-{strategy}-{entry}-{trigger}",
        }

    def test_one_symbol_cannot_have_cross_method_overlap(self):
        rows = [
            self.trade("btc_usdt", "SR_REACTION", 100, 200),
            self.trade("btc_usdt", "BREAKOUT_RETEST", 150, 250),
            self.trade("btc_usdt", "ORDER_BLOCK", 200, 300),
            self.trade("eth_usdt", "ORDER_BLOCK", 160, 240),
        ]
        selected, rejected = research.select_nonoverlap(rows)
        self.assertEqual(
            [(t["symbol"], t["strategy"], t["entry_ms"]) for t in selected],
            [
                ("btc_usdt", "SR_REACTION", 100),
                ("eth_usdt", "ORDER_BLOCK", 160),
                ("btc_usdt", "ORDER_BLOCK", 200),
            ],
        )
        self.assertEqual(len(rejected), 1)
        self.assertEqual(rejected[0]["strategy"], "BREAKOUT_RETEST")

    def test_same_entry_uses_fixed_not_performance_selected_priority(self):
        rows = [
            self.trade("btc_usdt", "ORDER_BLOCK", 100, 180),
            self.trade("btc_usdt", "BREAKOUT_RETEST", 100, 170),
            self.trade("btc_usdt", "SR_REACTION", 100, 160),
        ]
        selected, rejected = research.select_nonoverlap(rows)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["strategy"], "SR_REACTION")
        self.assertEqual(len(rejected), 2)


if __name__ == "__main__":
    unittest.main()
