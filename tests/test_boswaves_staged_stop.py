import unittest

from boswaves_signal_tracker import stop_after_target, closed_monitor_candles


class StagedBreakEvenStopTests(unittest.TestCase):
    def trade(self, direction):
        return {
            "direction": direction,
            "entry": 100.0,
            "stop": 95.0 if direction == "bullish" else 105.0,
            "targets": ([
                {"index": 1, "price": 105.0},
                {"index": 2, "price": 110.0},
                {"index": 3, "price": 115.0},
                {"index": 4, "price": 120.0},
            ] if direction == "bullish" else [
                {"index": 1, "price": 95.0},
                {"index": 2, "price": 90.0},
                {"index": 3, "price": 85.0},
                {"index": 4, "price": 80.0},
            ]),
        }

    def test_long_stop_moves_entry_then_prior_target(self):
        t = self.trade("bullish")
        self.assertEqual(stop_after_target(t, 1), 100.0)
        t["stop"] = stop_after_target(t, 1)
        self.assertEqual(stop_after_target(t, 2), 105.0)
        t["stop"] = 108.0
        self.assertEqual(stop_after_target(t, 2), 108.0)  # never loosen

    def test_short_stop_moves_entry_then_prior_target(self):
        t = self.trade("bearish")
        self.assertEqual(stop_after_target(t, 1), 100.0)
        t["stop"] = stop_after_target(t, 1)
        self.assertEqual(stop_after_target(t, 2), 95.0)
        t["stop"] = 92.0
        self.assertEqual(stop_after_target(t, 2), 92.0)  # never loosen

    def test_tp3_advances_stop_to_tp2(self):
        long_trade = self.trade("bullish")
        short_trade = self.trade("bearish")
        self.assertEqual(stop_after_target(long_trade, 3), 110.0)
        self.assertEqual(stop_after_target(short_trade, 3), 90.0)

    def test_five_minute_monitor_uses_only_closed_bars_after_entry(self):
        bars = [
            {"timestamp_ms": 1000, "high": 101, "low": 99},
            {"timestamp_ms": 301000, "high": 102, "low": 98},
            {"timestamp_ms": 601000, "high": 103, "low": 97},
        ]
        # At 606000, the third bar is still open; first bar is at/before entry.
        result = closed_monitor_candles(bars, 606000, after_ms=1000)
        self.assertEqual([x["timestamp_ms"] for x in result], [301000])


if __name__ == "__main__":
    unittest.main()
