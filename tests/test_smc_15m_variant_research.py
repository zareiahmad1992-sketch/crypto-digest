import unittest
import time

from unittest.mock import patch
from smc_mtf_15m_variant_research import (
    choose_recent_zone, five_minute_confirm, _build_signal, _stats,
    entry_gate_reason, fetch_history, INTERVAL_MS, evaluate_candidates,
    is_retest_rejection, retest_entry_gap_ok, retest_age_valid,
)


class TestSmc15mVariantResearch(unittest.TestCase):
    def test_recent_zone_selects_newest_valid_matching_direction(self):
        zones = [
            [{"side": "LONG", "kind": "OB", "low": 9.0, "high": 10.0, "bar_index": 0}],
            [{"side": "SHORT", "kind": "FVG", "low": 11.0, "high": 12.0, "bar_index": 1}],
            [{"side": "LONG", "kind": "FVG", "low": 10.0, "high": 10.5, "bar_index": 2}],
            [],
        ]
        selected = choose_recent_zone(zones, 3, "LONG", 10.7, lookback=4)
        self.assertEqual(selected["bar_index"], 2)

    def test_recent_zone_rejects_invalidated_or_stale_zones(self):
        zones = [
            [{"side": "LONG", "kind": "OB", "low": 9.0, "high": 10.0, "bar_index": 0}],
            [],
            [],
            [],
            [],
        ]
        self.assertIsNone(choose_recent_zone(zones, 4, "LONG", 8.9, lookback=4))
        bearish = [[{"side": "SHORT", "kind": "OB", "low": 11.0, "high": 12.0, "bar_index": 0}], [], [], [], []]
        self.assertIsNone(choose_recent_zone(bearish, 4, "SHORT", 12.1, lookback=4))

    def test_5m_confirmation_uses_closed_bar_and_aligned_ema_break(self):
        bars = []
        for i in range(30):
            close = 100.0 if i < 29 else 101.0
            bars.append({
                "t": i * 300_000, "o": close - 0.2,
                "h": close + 0.1, "l": close - 0.3, "c": close, "v": 1.0,
            })
        close_times = [b["t"] + 300_000 for b in bars]
        self.assertTrue(five_minute_confirm(bars, close_times[-1], "LONG", close_times=close_times))
        # A decision made one millisecond before the last 5M candle closes cannot use it.
        self.assertFalse(five_minute_confirm(bars, close_times[-1] - 1, "LONG", close_times=close_times))

    def test_5m_confirmation_rejects_opposite_direction(self):
        bars = []
        for i in range(30):
            close = float(100 - i)
            bars.append({
                "t": i * 300_000, "o": close + 0.2,
                "h": close + 0.3, "l": close - 0.1, "c": close, "v": 1.0,
            })
        close_times = [b["t"] + 300_000 for b in bars]
        self.assertTrue(five_minute_confirm(bars, close_times[-1], "SHORT", close_times=close_times))
        self.assertFalse(five_minute_confirm(bars, close_times[-1], "LONG", close_times=close_times))

    def test_history_pagination_reads_backwards_without_gaps(self):
        step = INTERVAL_MS["5m"]
        base = (int(time.time() * 1000) // step - 20) * step
        rows = []
        for i in range(10):
            price = 100.0 + i
            rows.append({
                "t": base + i * step, "o": price, "h": price + 1,
                "l": price - 1, "c": price + 0.5, "a": 10,
            })
        with patch("smc_mtf_15m_variant_research.get_json", side_effect=[rows[5:], rows[:5]]) as mocked:
            bars, pages = fetch_history("btc_usdt", "5m", base, base + 10 * step)
        self.assertEqual(pages, 2)
        self.assertEqual(len(bars), 10)
        self.assertEqual([bar["t"] for bar in bars], [row["t"] for row in rows])
        first_end = mocked.call_args_list[0].args[1]["endTime"]
        second_end = mocked.call_args_list[1].args[1]["endTime"]
        self.assertLess(second_end, first_end)

    def test_history_pagination_fails_closed_on_repeated_page(self):
        step = INTERVAL_MS["5m"]
        base = (int(time.time() * 1000) // step - 20) * step
        repeated = [{
            "t": base + 5 * step, "o": 100.0, "h": 101.0,
            "l": 99.0, "c": 100.5, "a": 10,
        }]
        with patch("smc_mtf_15m_variant_research.get_json", side_effect=[repeated, repeated]):
            with self.assertRaisesRegex(RuntimeError, "pagination made no progress"):
                fetch_history("btc_usdt", "5m", base, base + 10 * step)

    def test_retest_requires_later_touch_and_rejection_close(self):
        zone = {"low": 100.0, "high": 102.0}
        long_reject = {"o": 101.4, "h": 104.0, "l": 101.2, "c": 103.2}
        long_no_touch = {"o": 102.5, "h": 104.0, "l": 102.2, "c": 103.2}
        short_reject = {"o": 100.8, "h": 101.0, "l": 98.0, "c": 99.0}
        short_no_touch = {"o": 99.0, "h": 99.8, "l": 97.0, "c": 98.0}
        self.assertTrue(is_retest_rejection(long_reject, zone, "LONG"))
        self.assertFalse(is_retest_rejection(long_no_touch, zone, "LONG"))
        self.assertTrue(is_retest_rejection(short_reject, zone, "SHORT"))
        self.assertFalse(is_retest_rejection(short_no_touch, zone, "SHORT"))

    def test_retest_entry_gap_guard_is_symmetric_and_caps_chasing(self):
        zone = {"low": 100.0, "high": 102.0}
        self.assertTrue(retest_entry_gap_ok("LONG", 102.5, 99.0, zone))
        self.assertFalse(retest_entry_gap_ok("LONG", 104.0, 99.0, zone))
        self.assertTrue(retest_entry_gap_ok("SHORT", 99.5, 103.0, zone))
        self.assertFalse(retest_entry_gap_ok("SHORT", 98.0, 103.0, zone))
        self.assertFalse(retest_entry_gap_ok("LONG", 103.0, 102.0, zone))

    def test_retest_must_be_after_bos_and_within_four_closed_bars(self):
        self.assertFalse(retest_age_valid(10, 10))
        self.assertTrue(retest_age_valid(10, 11))
        self.assertTrue(retest_age_valid(10, 14))
        self.assertFalse(retest_age_valid(10, 15))

    def test_retest_execution_rejects_next_open_that_chases_too_far(self):
        bars = [
            {"t": 0, "o": 101.0, "h": 103.0, "l": 100.0, "c": 102.5, "v": 1.0},
            {"t": 900_000, "o": 104.0, "h": 104.5, "l": 103.5, "c": 104.0, "v": 1.0},
        ]
        signal = {
            "side": "LONG", "sl": 99.0, "zone_low": 100.0, "zone_high": 102.0,
            "bar_close_ms": 900_000,
        }
        candidates = [{
            "index": 0, "signal": signal, "bias_origin_ms": 1,
            "entry_mode": "zone_retest",
        }]
        trades, counts = evaluate_candidates("btc_usdt", bars, candidates, 0, 10_000_000)
        self.assertEqual(trades, [])
        self.assertEqual(counts["retest_chase_rejected"], 1)
        self.assertEqual(counts["filled"], 0)

    def test_retest_execution_accepts_open_near_zone_and_uses_next_open(self):
        bars = [
            {"t": 0, "o": 101.0, "h": 103.0, "l": 100.0, "c": 102.5, "v": 1.0},
            {"t": 900_000, "o": 102.5, "h": 102.8, "l": 102.2, "c": 102.5, "v": 1.0},
        ]
        signal = {
            "side": "LONG", "sl": 99.0, "zone_low": 100.0, "zone_high": 102.0,
            "bar_close_ms": 900_000,
        }
        candidates = [{
            "index": 0, "signal": signal, "bias_origin_ms": 1,
            "entry_mode": "zone_retest",
        }]
        trades, counts = evaluate_candidates("btc_usdt", bars, candidates, 0, 10_000_000)
        self.assertEqual(counts["filled"], 1)
        self.assertEqual(counts["retest_chase_rejected"], 0)
        self.assertAlmostEqual(trades[0]["entry_price"], 102.5 * 1.0002, places=6)

    def test_entry_gate_reasons_distinguish_tp1_chase_and_valid_entry(self):
        base = {
            "side": "LONG", "entry": 100.0, "close": 104.0,
            "risk": 10.0, "sl": 90.0, "tp1": 110.0,
        }
        self.assertIsNone(entry_gate_reason(base))
        chased = dict(base, close=106.0)
        self.assertEqual(entry_gate_reason(chased), "chase_over_0_5R")
        tp_reached = dict(base, close=110.0)
        self.assertEqual(entry_gate_reason(tp_reached), "tp1_already_reached")
        stopped = dict(base, close=89.0)
        self.assertEqual(entry_gate_reason(stopped), "stop_already_broken")

    def test_signal_targets_use_zone_midpoint_and_positive_risk(self):
        bar = {"t": 1_000, "o": 10.1, "h": 10.5, "l": 10.0, "c": 10.4, "v": 1}
        zone = {"side": "LONG", "kind": "OB", "low": 9.8, "high": 10.0, "bar_index": 4}
        sig = _build_signal("LONG", zone, bar, 0.5, 5)
        self.assertEqual(sig["entry"], 9.9)
        self.assertGreater(sig["risk"], 0)
        self.assertGreater(sig["tp2"], sig["tp1"])

    def test_metrics_report_win_rate_net_r_and_drawdown(self):
        rows = [
            {"entry_ms": 1, "net_r": 1.0},
            {"entry_ms": 2, "net_r": -0.5},
            {"entry_ms": 3, "net_r": 0.5},
        ]
        stats = _stats(rows)
        self.assertEqual(stats["trades"], 3)
        self.assertEqual(stats["wins"], 2)
        self.assertAlmostEqual(stats["win_rate_pct"], 66.67, places=2)
        self.assertEqual(stats["net_r"], 1.0)
        self.assertEqual(stats["max_drawdown_r"], 0.5)


if __name__ == "__main__":
    unittest.main()
