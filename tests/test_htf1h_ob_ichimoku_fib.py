import unittest

from htf1h_ob_ichimoku_fib import (
    COHORT_15, entry_distance_ok, fibonacci_targets, fib_tp1_gate,
    ichimoku_values, stop_distance_ok, structural_stop,
    update_ob_lifecycle, volume_confirmed,
)


class TestOBIchimokuFibHelpers(unittest.TestCase):
    def test_fixed_cohort_exactly_15(self):
        self.assertEqual(len(COHORT_15), 15)
        self.assertEqual(COHORT_15[0], "btc_usdt")
        self.assertEqual(COHORT_15[-1], "near_usdt")

    def test_ob_touch_then_close_through_invalidates_long(self):
        ob = {"side": "LONG", "low": 100.0, "high": 105.0,
              "touched": False, "invalidated": False}
        untouched = update_ob_lifecycle(ob, {"time": 1, "low": 106, "high": 108, "close": 107})
        self.assertFalse(untouched["touched"])
        touched = update_ob_lifecycle(untouched, {"time": 2, "low": 102, "high": 106, "close": 104})
        self.assertTrue(touched["touched"])
        broken = update_ob_lifecycle(touched, {"time": 3, "low": 98, "high": 102, "close": 99})
        self.assertTrue(broken["invalidated"])

    def test_short_ob_invalidates_above_distal_edge(self):
        ob = {"side": "SHORT", "low": 100.0, "high": 105.0,
              "touched": True, "invalidated": False}
        result = update_ob_lifecycle(ob, {"time": 4, "low": 104, "high": 107, "close": 106})
        self.assertTrue(result["invalidated"])

    def test_entry_distance_uses_near_edge(self):
        ob = {"low": 100.0, "high": 105.0}
        self.assertTrue(entry_distance_ok(106.0, ob, "LONG", 2.5, 0.5))
        self.assertFalse(entry_distance_ok(107.0, ob, "LONG", 2.5, 0.5))

    def test_structural_stop_and_pct_gate(self):
        ob = {"low": 100.0, "high": 105.0}
        sl, pct = structural_stop(103.0, ob, "LONG", 4.0)
        self.assertAlmostEqual(sl, 99.0)
        self.assertAlmostEqual(pct, 4.0 / 103.0)
        self.assertTrue(stop_distance_ok(0.01))
        self.assertFalse(stop_distance_ok(0.0079))
        self.assertFalse(stop_distance_ok(0.0351))

    def test_extension_targets_are_monotonic(self):
        long = fibonacci_targets(100, 110, "LONG", "extension")
        self.assertLess(long[0.382], long[0.5])
        self.assertLess(long[0.5], long[0.618])
        short = fibonacci_targets(110, 100, "SHORT", "extension")
        self.assertGreater(short[0.382], short[0.5])
        self.assertGreater(short[0.5], short[0.618])

    def test_retracement_targets_match_exact_ratios(self):
        long = fibonacci_targets(100, 110, "LONG", "retracement")
        self.assertAlmostEqual(long[0.382], 106.18)
        self.assertAlmostEqual(long[0.5], 105.0)
        self.assertAlmostEqual(long[0.618], 103.82)

    def test_kumo_uses_values_from_26_bars_earlier(self):
        candles = []
        for i in range(110):
            base = 100.0 + i * 0.1
            candles.append({"time": i, "open": base, "high": base + 2,
                            "low": base - 2, "close": base + 0.5, "volume": 100})
        before = ichimoku_values(candles)
        altered = [dict(x) for x in candles]
        for i in range(84, 110):
            altered[i]["high"] += 50
            altered[i]["low"] -= 50
        after = ichimoku_values(altered)
        self.assertAlmostEqual(before["senkou_a"], after["senkou_a"])
        self.assertAlmostEqual(before["senkou_b"], after["senkou_b"])

    def test_volume_baseline_excludes_signal_bar(self):
        candles = [{"volume": 100.0} for _ in range(20)] + [{"volume": 111.0}]
        self.assertTrue(volume_confirmed(candles, 1.1, 20))
        candles[-1]["volume"] = 109.0
        self.assertFalse(volume_confirmed(candles, 1.1, 20))

    def test_fib_net_reward_gate(self):
        targets = {0.382: 113.5, 0.5: 115.0, 0.618: 118.0}
        ok, net_r = fib_tp1_gate(110.0, 108.0, targets, "LONG",
                                 fee_rate=0.0005, slippage_rate=0.0002)
        self.assertTrue(ok)
        self.assertGreater(net_r, 1.1)


if __name__ == "__main__":
    unittest.main()
