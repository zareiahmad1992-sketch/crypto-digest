"""Ten regression checks for HTMA / Trend+MACD strategy isolation.

Telegram delivery is stubbed; these tests never contact a live channel.
"""
import re
import tempfile
import unittest
from pathlib import Path

from htma_lifecycle import (
    SUPPRESSED_SYMBOLS,
    canonical_trace_id,
    create_position,
    enqueue_notification,
    flush_notification_outbox,
    is_short_trade,
    passes_symbol_performance_gate,
)
from htma_short_trend_macd import short_trend_macd_confirmed


def descending_candles(count=260):
    rows = []
    for i in range(count):
        close = 300.0 - i * 0.5
        rows.append({
            "timestamp_ms": 1_800_000_000_000 + i * 3_600_000,
            "open": close + 0.05,
            "high": close + 0.15,
            "low": close - 0.15,
            "close": close,
            "volume": 100.0,
        })
    return rows


class StrategyIsolationTenChecks(unittest.TestCase):
    def setUp(self):
        self.signal = {
            "direction": "SHORT",
            "timestamp_ms": 1_800_000_000_000,
            "entry": 100.0,
            "risk_distance": 2.0,
            "sl": 102.0,
        }
        self.symbol = sorted(SUPPRESSED_SYMBOLS)[0]

    def test_01_trend_macd_does_not_inherit_legacy_symbol_suppression(self):
        self.assertTrue(passes_symbol_performance_gate(
            self.symbol, {"direction": "SHORT", "strategy": "TREND_MACD"}))

    def test_02_legacy_short_still_obeys_legacy_symbol_suppression(self):
        self.assertFalse(passes_symbol_performance_gate(
            self.symbol, {"direction": "SHORT", "strategy": "HTMA_MARKITTICK"}))

    def test_03_legacy_short_is_classified_as_private(self):
        position = create_position("btc_usdt", "1h", self.signal)
        state = {"symbols": {"btc_usdt": {"active": position, "history": []}}}
        self.assertTrue(is_short_trade(state, position["trade_id"]))

    def test_04_trend_macd_short_is_not_classified_as_legacy_private(self):
        position = create_position("btc_usdt", "1h", self.signal, strategy="TREND_MACD")
        state = {"symbols": {"btc_usdt": {"active": position, "history": []}}}
        self.assertFalse(is_short_trade(state, position["trade_id"]))

    def test_05_legacy_and_trend_macd_trace_ids_are_disjoint(self):
        legacy = create_position("btc_usdt", "1h", self.signal)
        trend = create_position("btc_usdt", "1h", self.signal, strategy="TREND_MACD")
        legacy_id = canonical_trace_id(legacy, "btc_usdt")
        trend_id = canonical_trace_id(trend, "btc_usdt")
        self.assertNotEqual(legacy_id, trend_id)
        self.assertTrue(legacy_id.startswith("HTMA-"))
        self.assertTrue(trend_id.startswith("HTMA-TM-"))

    def test_06_outbox_suppresses_legacy_short_without_suppressing_trend_macd(self):
        legacy = create_position("btc_usdt", "1h", self.signal)
        trend = create_position("eth_usdt", "1h", self.signal, strategy="TREND_MACD")
        state = {
            "symbols": {
                "btc_usdt": {"active": legacy, "history": []},
                "eth_usdt": {"active": trend, "history": []},
            },
            "notification_outbox": [],
            "signal_audit": [],
        }
        enqueue_notification(state, "legacy", "entry", "legacy", "btc_usdt", legacy["trade_id"])
        enqueue_notification(state, "trend", "entry", "trend", "eth_usdt", trend["trade_id"])
        sent = []
        with tempfile.TemporaryDirectory() as directory:
            count = flush_notification_outbox(
                state,
                lambda token, chat, message, reply=None: (
                    sent.append((message, reply)) or {"ok": True, "result": {"message_id": 101}}),
                "stub", "stub", Path(directory) / "state.json")
        self.assertEqual(count, 1)
        self.assertEqual(sent, [("trend", None)])

    def test_07_outbox_deduplicates_identical_notification_ids(self):
        state = {"notification_outbox": []}
        self.assertTrue(enqueue_notification(state, "same-id", "entry", "first"))
        self.assertFalse(enqueue_notification(state, "same-id", "entry", "duplicate"))
        self.assertEqual(len(state["notification_outbox"]), 1)

    def test_08_lifecycle_reply_target_is_preserved_in_outbox(self):
        state = {"notification_outbox": []}
        enqueue_notification(state, "reply", "lifecycle", "TP1", trade_id="t-1",
                             reply_to_message_id=778899)
        self.assertEqual(state["notification_outbox"][0]["reply_to_message_id"], 778899)

    def test_09_trend_macd_filter_rejects_non_short_directions(self):
        candles = descending_candles()
        self.assertFalse(short_trend_macd_confirmed(
            candles, {"direction": "LONG", "timestamp_ms": candles[-1]["timestamp_ms"]}))

    def test_10_trend_macd_uses_signal_candle_and_ignores_future_candles(self):
        candles = descending_candles()
        signal_index = 220
        signal = {"direction": "SHORT", "timestamp_ms": candles[signal_index]["timestamp_ms"]}
        baseline = short_trend_macd_confirmed(candles, signal)
        future = candles + [{
            "timestamp_ms": candles[-1]["timestamp_ms"] + 3_600_000,
            "open": 500.0, "high": 900.0, "low": 400.0,
            "close": 850.0, "volume": 9999.0,
        }]
        self.assertEqual(short_trend_macd_confirmed(future, signal), baseline)
        self.assertTrue(baseline)


if __name__ == "__main__":
    unittest.main()
