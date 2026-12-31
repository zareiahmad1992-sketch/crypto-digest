import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from smc_mtf_4h_1h_15m_indicator import (
    UNIVERSE_FILE, UNIVERSE_SIZE, build_mtf_message, ema, htf_bias,
    load_universe, normalize_state, pivots, qualify_mtf, queue_mtf_alert,
    send_pending_telegram, setup, update_mtf_bias, entry_is_still_valid,
)


def candles_for_setup(side):
    bars = []
    for i in range(40):
        price = 90.0 + (i % 3) * 0.1
        bars.append({
            "t": i * 900000, "o": price, "h": price + 0.2,
            "l": price - 0.2, "c": price + 0.02, "v": 100.0,
        })
    if side == "LONG":
        bars[-4] = {"t": bars[-4]["t"], "o": 98.0, "h": 99.0, "l": 97.0, "c": 98.2, "v": 100.0}
        bars[-3] = {"t": bars[-3]["t"], "o": 99.8, "h": 100.0, "l": 99.0, "c": 99.5, "v": 100.0}
        bars[-2] = {"t": bars[-2]["t"], "o": 99.0, "h": 99.8, "l": 98.8, "c": 99.5, "v": 100.0}
        bars[-1] = {"t": bars[-1]["t"], "o": 100.6, "h": 102.0, "l": 100.5, "c": 101.0, "v": 100.0}
    else:
        bars[-4] = {"t": bars[-4]["t"], "o": 102.0, "h": 103.0, "l": 101.0, "c": 101.8, "v": 100.0}
        bars[-3] = {"t": bars[-3]["t"], "o": 100.2, "h": 101.0, "l": 100.0, "c": 100.5, "v": 100.0}
        bars[-2] = {"t": bars[-2]["t"], "o": 101.0, "h": 101.2, "l": 100.2, "c": 100.5, "v": 100.0}
        bars[-1] = {"t": bars[-1]["t"], "o": 99.4, "h": 99.5, "l": 98.0, "c": 99.0, "v": 100.0}
    return bars


def sample_signal(side="LONG"):
    entry = 100.0
    sl = 90.0 if side == "LONG" else 110.0
    risk = abs(entry - sl)
    direction = 1 if side == "LONG" else -1
    return {
        "side": side, "entry": entry, "sl": sl,
        "tp1": entry + direction * risk,
        "tp2": entry + direction * risk * 2,
        "risk": risk, "zone_low": 99.0, "zone_high": 101.0,
        "bar_ms": 123456, "close": entry,
    }


class TestSmcMtfIndicator(unittest.TestCase):
    def test_ema_and_confirmed_pivots(self):
        self.assertEqual(ema([1, 2, 3, 4], 3), [None, None, 2.0, 3.0])
        self.assertEqual(pivots([{"h": 2, "l": 1}, {"h": 5, "l": 0}, {"h": 3, "l": 2}], 1), (5, 0))

    def test_setup_detects_both_directions_on_closed_bars(self):
        long_sig = setup(candles_for_setup("LONG"))
        short_sig = setup(candles_for_setup("SHORT"))
        self.assertEqual(long_sig["side"], "LONG")
        self.assertEqual(short_sig["side"], "SHORT")
        self.assertLess(long_sig["zone_low"], long_sig["zone_high"])
        self.assertLess(short_sig["zone_low"], short_sig["zone_high"])

    def test_one_hour_ema_confirmation_direction(self):
        rising = [{"c": float(i + 1)} for i in range(30)]
        falling = [{"c": float(30 - i)} for i in range(30)]
        self.assertTrue(htf_bias(rising, "LONG"))
        self.assertFalse(htf_bias(rising, "SHORT"))
        self.assertTrue(htf_bias(falling, "SHORT"))

    def test_4h_bias_persists_for_six_closed_bars_and_expires(self):
        state = normalize_state({})
        bars = candles_for_setup("LONG")
        sig = setup(bars)
        bias = update_mtf_bias(state, "btc_usdt", sig, bars)
        self.assertEqual(bias["side"], "LONG")
        later = [dict(x) for x in bars]
        later[-1] = dict(later[-1], t=later[-1]["t"] + 6 * 4 * 60 * 60 * 1000, c=101.2)
        self.assertEqual(update_mtf_bias(state, "btc_usdt", None, later)["side"], "LONG")
        expired = [dict(x) for x in later]
        expired[-1] = dict(expired[-1], t=expired[-1]["t"] + 4 * 60 * 60 * 1000)
        self.assertIsNone(update_mtf_bias(state, "btc_usdt", None, expired))

    def test_4h_bias_invalidates_when_structure_breaks(self):
        state = normalize_state({})
        bars = candles_for_setup("LONG")
        update_mtf_bias(state, "btc_usdt", setup(bars), bars)
        invalid = [dict(x) for x in bars]
        invalid[-1] = dict(invalid[-1], t=invalid[-1]["t"] + 4 * 60 * 60 * 1000, c=98.0)
        self.assertIsNone(update_mtf_bias(state, "btc_usdt", None, invalid))

    def test_mtf_gate_requires_direction_match_and_1h_alignment(self):
        rising = [{"c": float(i + 1)} for i in range(30)]
        bias = {"side": "LONG", "origin_bar_ms": 1}
        self.assertTrue(qualify_mtf(bias, sample_signal("LONG"), rising))
        self.assertFalse(qualify_mtf(bias, sample_signal("SHORT"), rising))
        self.assertFalse(qualify_mtf(None, sample_signal("LONG"), rising))

    def test_late_entries_are_rejected_after_tp1_or_chasing_more_than_half_r(self):
        long_sig = sample_signal("LONG")
        self.assertTrue(entry_is_still_valid(long_sig))
        long_sig["close"] = long_sig["entry"] + 0.6 * long_sig["risk"]
        self.assertFalse(entry_is_still_valid(long_sig))
        long_sig["close"] = long_sig["tp1"]
        self.assertFalse(entry_is_still_valid(long_sig))

        short_sig = sample_signal("SHORT")
        self.assertTrue(entry_is_still_valid(short_sig))
        short_sig["close"] = short_sig["entry"] - 0.6 * short_sig["risk"]
        self.assertFalse(entry_is_still_valid(short_sig))
        short_sig["close"] = short_sig["tp1"]
        self.assertFalse(entry_is_still_valid(short_sig))

    def test_live_signal_message_is_not_paper_and_has_trace(self):
        bias = {"side": "LONG", "origin_bar_ms": 1000, "age_4h_bars": 2}
        message = build_mtf_message("BTC&USDT", bias, sample_signal(), "trace-key")
        self.assertIn("BTC&amp;USDT", message)
        self.assertIn("SMC MTF", message)
        self.assertIn("شناسه سیگنال", message)
        self.assertIn("هیچ سفارش خودکاری", message)
        self.assertNotIn("Paper", message)
        self.assertNotIn("آزمایشی", message)

    def test_telegram_outbox_retries_and_deduplicates(self):
        state = normalize_state({})
        bias = {"side": "LONG", "origin_bar_ms": 1000, "age_4h_bars": 1}
        sig = sample_signal()
        sig["bar_ms"] = 2000
        key = queue_mtf_alert(state, "btc_usdt", bias, sig)
        self.assertIsNotNone(key)
        self.assertIsNone(queue_mtf_alert(state, "btc_usdt", bias, sig))
        with patch("smc_mtf_4h_1h_15m_indicator.telegram", side_effect=RuntimeError("temporary")):
            sent, errors = send_pending_telegram("token", "-100", state)
        self.assertEqual(sent, [])
        self.assertEqual(len(errors), 1)
        self.assertEqual(state["telegram_outbox"][key]["attempts"], 1)
        with patch("smc_mtf_4h_1h_15m_indicator.telegram", return_value={"message_id": 77}) as send:
            sent, errors = send_pending_telegram("token", "-100", state)
            self.assertEqual(send.call_count, 1)
            self.assertEqual(send.call_args.args[1], "sendMessage")
            self.assertEqual(send.call_args.args[2]["chat_id"], "-100")
        self.assertEqual(sent, [key])
        self.assertEqual(errors, [])
        self.assertEqual(state["telegram_sent"][key]["message_id"], 77)
        self.assertEqual(state["telegram_outbox"], {})
        with patch("smc_mtf_4h_1h_15m_indicator.telegram") as send:
            self.assertEqual(send_pending_telegram("token", "-100", state), ([], []))
            send.assert_not_called()

    def test_fresh_state_has_only_indicator_delivery_state(self):
        state = normalize_state({})
        self.assertEqual(state["schema_version"], 1)
        self.assertEqual(state["mtf_bias"], {})
        self.assertEqual(state["telegram_sent"], {})
        self.assertEqual(state["telegram_outbox"], {})
        self.assertNotIn("trades", state)


    def test_live_universe_refreshes_20_symbol_cache_to_50_and_isolated_from_paper(self):
        self.assertEqual(UNIVERSE_SIZE, 50)
        self.assertEqual(UNIVERSE_FILE.as_posix(), "data/smc_mtf_indicator_universe.json")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "universe.json"
            old_cache = {
                "version": 2,
                "symbols": [{"symbol": f"old_{i}_usdt"} for i in range(20)],
            }
            fresh_cache = {
                "version": 3,
                "selected_at_ms": 123,
                "symbols": [{"symbol": f"new_{i}_usdt"} for i in range(50)],
            }
            path.write_text(json.dumps(old_cache))
            with patch("smc_mtf_4h_1h_15m_indicator.UNIVERSE_FILE", path), \
                 patch("smc_mtf_4h_1h_15m_indicator.select_universe", return_value=fresh_cache) as selector:
                data = load_universe()
                selector.assert_called_once_with()
                self.assertEqual(len(data["symbols"]), 50)
                self.assertEqual(json.loads(path.read_text())["version"], 3)
                with patch("smc_mtf_4h_1h_15m_indicator.select_universe", side_effect=AssertionError("valid 50-symbol cache should be reused")):
                    cached = load_universe()
                self.assertEqual(len(cached["symbols"]), 50)



if __name__ == "__main__":
    unittest.main()
