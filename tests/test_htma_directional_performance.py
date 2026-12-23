import unittest

from htma_lifecycle import (
    SUPPRESSED_SYMBOLS,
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
