import unittest

from htf1h_ob_ichimoku_fib import (
    COHORT_15, entry_distance_ok, fibonacci_targets, fib_tp1_gate,
    ichimoku_values, stop_distance_ok, structural_stop, path_event_metrics,
    update_ob_lifecycle, volume_confirmed, excursion_metrics,
)


class TestOBIchimokuFibHelpers(unittest.TestCase):
    def test_fixed_cohort_exactly_15_large_cap_established_symbols(self):
        self.assertEqual(len(COHORT_15), 15)
        self.assertEqual(COHORT_15, (
            "btc_usdt", "eth_usdt", "sol_usdt", "bnb_usdt", "xrp_usdt",
            "ada_usdt", "ltc_usdt", "doge_usdt", "link_usdt", "avax_usdt",
            "bch_usdt", "trx_usdt", "dot_usdt", "uni_usdt", "xlm_usdt",
        ))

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

    def test_support_resistance_extends_stop_beyond_more_distant_confirmed_level(self):
        ob = {"low": 100.0, "high": 105.0}
        long_stop, _ = structural_stop(103.0, ob, "LONG", 4.0, support=98.0)
        short_stop, _ = structural_stop(106.0, ob, "SHORT", 4.0, resistance=107.0)
        self.assertAlmostEqual(long_stop, 97.0)
        self.assertAlmostEqual(short_stop, 108.0)

    def test_extension_targets_use_1382_1500_1618_and_direction(self):
        long = fibonacci_targets(100, 110, "LONG")
        self.assertEqual(set(long), {1.382, 1.5, 1.618})
        self.assertAlmostEqual(long[1.382], 113.82)
        self.assertAlmostEqual(long[1.5], 115.0)
        self.assertAlmostEqual(long[1.618], 116.18)
        self.assertLess(long[1.382], long[1.5])
        self.assertLess(long[1.5], long[1.618])
        short = fibonacci_targets(110, 100, "SHORT")
        self.assertAlmostEqual(short[1.382], 96.18)
        self.assertAlmostEqual(short[1.5], 95.0)
        self.assertAlmostEqual(short[1.618], 93.82)
        self.assertGreater(short[1.382], short[1.5])
        self.assertGreater(short[1.5], short[1.618])

    def test_extension_rejects_wrong_anchor_direction(self):
        with self.assertRaises(ValueError):
            fibonacci_targets(110, 100, "LONG")
        with self.assertRaises(ValueError):
            fibonacci_targets(100, 110, "SHORT")

    def test_volume_baseline_excludes_signal_bar(self):
        candles = [{"volume": 100.0} for _ in range(20)] + [{"volume": 111.0}]
        self.assertTrue(volume_confirmed(candles, 1.1, 20))
        candles[-1]["volume"] = 109.0
        self.assertFalse(volume_confirmed(candles, 1.1, 20))

    def test_fib_net_reward_gate(self):
        targets = {1.382: 113.5, 1.5: 115.0, 1.618: 118.0}
        ok, net_r = fib_tp1_gate(110.0, 108.0, targets, "LONG",
                                 fee_rate=0.0005, slippage_rate=0.0002)
        self.assertTrue(ok)
        self.assertGreater(net_r, 1.1)

    def test_path_event_metrics_marks_same_candle_as_ambiguous(self):
        candles = [{'time': 10, 'high': 112.0, 'low': 94.0}]
        result = path_event_metrics(candles, 100.0, 95.0, 'LONG', 10, 10, [103.0, 105.0, 108.0])
        self.assertEqual(result['tp1_vs_stop_order'], 'SAME_CANDLE_AMBIGUOUS')
        self.assertEqual(result['mfe_time_ms'], 10)

    def test_excursion_metrics_long(self):
        result = excursion_metrics([{"time": 10, "high": 112.0, "low": 97.0}],
                                   100.0, 95.0, "LONG", 10, 10)
        self.assertAlmostEqual(result["mae_r"], 0.6)
        self.assertAlmostEqual(result["mfe_r"], 2.4)

    def test_excursion_metrics_short(self):
        result = excursion_metrics([{"time": 10, "high": 106.0, "low": 88.0}],
                                   100.0, 105.0, "SHORT", 10, 10)
        self.assertAlmostEqual(result["mae_r"], 1.2)
        self.assertAlmostEqual(result["mfe_r"], 2.4)

    def test_excursion_metrics_respects_entry_close_window(self):
        rows = [
            {"time": 9, "high": 150.0, "low": 50.0},
            {"time": 10, "high": 102.0, "low": 99.0},
            {"time": 11, "high": 200.0, "low": 1.0},
        ]
        result = excursion_metrics(rows, 100.0, 95.0, "LONG", 10, 10)
        self.assertAlmostEqual(result["mae_r"], 0.2)
        self.assertAlmostEqual(result["mfe_r"], 0.4)
        self.assertEqual(result["excursion_candles"], 1)


if __name__ == "__main__":
    unittest.main()
