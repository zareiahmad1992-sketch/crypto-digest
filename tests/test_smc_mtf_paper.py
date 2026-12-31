import unittest
from unittest.mock import patch

from smc_mtf_4h_1h_15m_paper import (
    build_mtf_message, ema, htf_bias, net_r, normalize_state, pivots,
    qualify_mtf, queue_mtf_alert, record_signal, send_pending_telegram,
    replay_history, setup, stats, update_mtf_bias, update_trades,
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
        "bar_ms": 123456,
    }


def bar(ts, low, high, open_price=103.0, close=104.0):
    return {"t": ts, "o": open_price, "h": high, "l": low, "c": close, "v": 10.0}


class TestSmcMtfPaper(unittest.TestCase):
    def test_ema_length_and_seed(self):
        self.assertEqual(ema([1, 2, 3, 4], 3), [None, None, 2.0, 3.0])

    def test_pivots_require_right_confirmation(self):
        bars = [{"h": 2, "l": 1}, {"h": 5, "l": 0}, {"h": 3, "l": 2}]
        self.assertEqual(pivots(bars, 1), (5, 0))

    def test_htf_bias_direction(self):
        rising = [{"c": float(i + 1)} for i in range(30)]
        falling = [{"c": float(30 - i)} for i in range(30)]
        self.assertTrue(htf_bias(rising, "LONG"))
        self.assertFalse(htf_bias(rising, "SHORT"))
        self.assertTrue(htf_bias(falling, "SHORT"))

    def test_setup_recognizes_confirmed_long_and_short(self):
        long_setup = setup(candles_for_setup("LONG"))
        short_setup = setup(candles_for_setup("SHORT"))
        self.assertIsNotNone(long_setup)
        self.assertIsNotNone(short_setup)
        self.assertEqual(long_setup["side"], "LONG")
        self.assertEqual(short_setup["side"], "SHORT")
        self.assertLess(long_setup["zone_low"], long_setup["zone_high"])
        self.assertLess(short_setup["zone_low"], short_setup["zone_high"])

    def test_mtf_bias_remains_armed_after_origin_candle(self):
        state = normalize_state({})
        bars4 = candles_for_setup("LONG")
        sig = setup(bars4)
        bias = update_mtf_bias(state, "btc_usdt", sig, bars4)
        self.assertEqual(bias["side"], "LONG")
        later = [dict(x) for x in bars4]
        later[-1] = dict(later[-1], t=later[-1]["t"] + 2 * 4 * 60 * 60 * 1000, c=101.2)
        self.assertEqual(update_mtf_bias(state, "btc_usdt", None, later)["side"], "LONG")

    def test_mtf_bias_expires_and_invalidates(self):
        state = normalize_state({})
        bars4 = candles_for_setup("LONG")
        sig = setup(bars4)
        update_mtf_bias(state, "btc_usdt", sig, bars4)
        expired = [dict(x) for x in bars4]
        expired[-1] = dict(expired[-1], t=expired[-1]["t"] + 7 * 4 * 60 * 60 * 1000, c=101.0)
        self.assertIsNone(update_mtf_bias(state, "btc_usdt", None, expired))
        self.assertNotIn("btc_usdt", state["mtf_bias"])

        state = normalize_state({})
        update_mtf_bias(state, "btc_usdt", sig, bars4)
        invalid = [dict(x) for x in bars4]
        invalid[-1] = dict(invalid[-1], t=invalid[-1]["t"] + 4 * 60 * 60 * 1000, c=98.0)
        self.assertIsNone(update_mtf_bias(state, "btc_usdt", None, invalid))

    def test_mtf_requires_same_direction_and_1h_confirmation(self):
        rising = [{"c": float(i + 1)} for i in range(30)]
        bias = {"side": "LONG", "origin_bar_ms": 1}
        self.assertTrue(qualify_mtf(bias, {"side": "LONG"}, rising))
        self.assertFalse(qualify_mtf(bias, {"side": "SHORT"}, rising))
        self.assertFalse(qualify_mtf(None, {"side": "LONG"}, rising))

    def test_limit_order_is_pending_until_price_touches_entry(self):
        state = normalize_state({})
        record_signal(state, "btc_usdt", "4H_1H_15M_MTF", sample_signal(), 900000)
        trade = state["trades"][0]
        update_trades(state, "btc_usdt", [bar(900000, 101.0, 105.0)])
        self.assertEqual(trade["status"], "PENDING")
        update_trades(state, "btc_usdt", [bar(1800000, 99.5, 104.0)])
        self.assertEqual(trade["status"], "OPEN")
        self.assertEqual(trade["fill_bar_ms"], 1800000)

    def test_limit_order_expires_without_fill(self):
        state = normalize_state({})
        record_signal(state, "btc_usdt", "4H_BASELINE", sample_signal(), 900000)
        bars = [bar((i + 1) * 900000, 101.0, 105.0) for i in range(24)]
        update_trades(state, "btc_usdt", bars)
        self.assertEqual(state["trades"][0]["status"], "EXPIRED_NO_FILL")
        self.assertEqual(stats(state["trades"], "4H_BASELINE")["expired_without_fill"], 1)
        self.assertEqual(stats(state["trades"], "4H_BASELINE")["closed"], 0)

    def test_tp1_moves_sl_to_breakeven_and_then_closes_be(self):
        state = normalize_state({})
        record_signal(state, "btc_usdt", "4H_BASELINE", sample_signal(), 900000)
        trade = state["trades"][0]
        update_trades(state, "btc_usdt", [
            bar(900000, 99.5, 104.0),
            bar(1800000, 100.5, 111.0),
        ])
        self.assertEqual(trade["status"], "OPEN")
        self.assertTrue(trade["tp1_hit"])
        self.assertEqual(trade["sl"], trade["entry"])
        update_trades(state, "btc_usdt", [bar(2700000, 99.0, 105.0)])
        self.assertEqual(trade["status"], "CLOSED_BE")
        self.assertLess(trade["net_r"], 0)

    def test_same_candle_stop_has_priority_over_tp2(self):
        state = normalize_state({})
        record_signal(state, "btc_usdt", "4H_BASELINE", sample_signal(), 900000)
        trade = state["trades"][0]
        update_trades(state, "btc_usdt", [bar(900000, 89.0, 125.0)])
        self.assertEqual(trade["status"], "CLOSED_SL")
        self.assertLess(trade["net_r"], 0)

    def test_net_r_includes_round_trip_costs(self):
        self.assertLess(net_r({"side": "LONG", "entry": 100.0, "risk": 10.0}, 110.0), 1.0)

    def test_state_migration_archives_old_assumed_fill_trades(self):
        old = {
            "seen": ["old-signal"],
            "trades": [{"id": "old-trade", "status": "CLOSED_TP2", "net_r": 1.63}],
            "telegram_sent": {"old-alert": {"message_id": 1}},
        }
        state = normalize_state(old)
        self.assertEqual(state["schema_version"], 2)
        self.assertEqual(state["trades"], [])
        self.assertEqual(state["legacy_trades"][0]["id"], "old-trade")
        self.assertEqual(state["legacy_seen"], ["old-signal"])
        self.assertIn("old-alert", state["telegram_sent"])

    def test_fresh_state_initializes_all_runtime_maps(self):
        state = normalize_state({})
        self.assertEqual(state["seen"], [])
        self.assertEqual(state["trades"], [])
        self.assertEqual(state["telegram_sent"], {})
        self.assertEqual(state["telegram_outbox"], {})
        self.assertEqual(state["mtf_bias"], {})

    def test_telegram_outbox_retries_and_deduplicates(self):
        state = normalize_state({})
        bias = {"side": "LONG", "origin_bar_ms": 1000, "age_4h_bars": 1}
        sig = sample_signal()
        sig["bar_ms"] = 2000
        key = queue_mtf_alert(state, "btc_usdt", bias, sig)
        self.assertIsNotNone(key)
        self.assertIsNone(queue_mtf_alert(state, "btc_usdt", bias, sig))
        with patch("smc_mtf_4h_1h_15m_paper.telegram", side_effect=RuntimeError("temporary")):
            sent, errors = send_pending_telegram("token", "-100", state)
        self.assertEqual(sent, [])
        self.assertEqual(len(errors), 1)
        self.assertEqual(state["telegram_outbox"][key]["attempts"], 1)
        with patch("smc_mtf_4h_1h_15m_paper.telegram", return_value={"message_id": 77}) as send:
            sent, errors = send_pending_telegram("token", "-100", state)
            self.assertEqual(send.call_count, 1)
            self.assertEqual(send.call_args.args[1], "sendMessage")
            self.assertEqual(send.call_args.args[2]["chat_id"], "-100")
        self.assertEqual(sent, [key])
        self.assertEqual(errors, [])
        self.assertEqual(state["telegram_sent"][key]["message_id"], 77)
        self.assertEqual(state["telegram_outbox"], {})
        with patch("smc_mtf_4h_1h_15m_paper.telegram") as send:
            self.assertEqual(send_pending_telegram("token", "-100", state), ([], []))
            send.assert_not_called()

    def test_alert_message_labels_limit_entry_and_escapes_html(self):
        bias = {"side": "LONG", "origin_bar_ms": 1000, "age_4h_bars": 2}
        message = build_mtf_message("BTC&USDT", bias, sample_signal(), "trace-key")
        self.assertIn("BTC&amp;USDT", message)
        self.assertIn("Limit", message)
        self.assertIn("بدون سفارش واقعی", message)

    def test_historical_replay_uses_only_closed_bars_and_builds_mtf_entry(self):
        four_hour = candles_for_setup("LONG")
        origin_open = 200 * 4 * 60 * 60 * 1000
        for i, item in enumerate(four_hour):
            item["t"] = origin_open + i * 4 * 60 * 60 * 1000
        origin_close = origin_open + 40 * 4 * 60 * 60 * 1000

        one_hour = []
        for i in range(50):
            close = 50.0 + i
            one_hour.append({
                "t": origin_close - 50 * 60 * 60 * 1000 + i * 60 * 60 * 1000,
                "o": close - 0.2, "h": close + 0.2, "l": close - 0.3,
                "c": close, "v": 100.0,
            })

        fifteen_min = candles_for_setup("LONG")
        for i, item in enumerate(fifteen_min):
            item["t"] = origin_close - (len(fifteen_min) - 1 - i) * 15 * 60 * 1000

        replay = replay_history("btc_usdt", four_hour, one_hour, fifteen_min)
        funnel = replay["funnel"]
        self.assertEqual(funnel["fresh_4h_setups"], 1)
        self.assertEqual(funnel["fresh_15m_setups"], 1)
        self.assertEqual(funnel["mtf_entries"], 1)
        self.assertEqual(replay["comparison"]["4H_1H_15M_MTF"]["pending_entry"], 1)

    def test_universe_selection_function_is_available_without_live_api_call(self):
        from smc_mtf_4h_1h_15m_paper import select_universe
        self.assertTrue(callable(select_universe))


if __name__ == "__main__":
    unittest.main()
