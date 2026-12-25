"""End-to-end Telegram lifecycle routing tests for isolated Trend+MACD SHORTs.

All Telegram calls are stubbed: these tests never contact the live channel.
"""
import tempfile
import unittest
from pathlib import Path

from htma_lifecycle import (
    advance,
    create_position,
    enqueue_notification,
    flush_notification_outbox,
    is_short_trade,
    save_state,
    passes_symbol_performance_gate,
)


def candle(ts, *, open_=99.0, high=99.5, low=98.0, close=99.0):
    return {
        "timestamp_ms": ts,
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "volume": 1.0,
    }


class TrendMacdTelegramLifecycleE2ETests(unittest.TestCase):
    def setUp(self):
        self.entry_ts = 1_800_000_000_000
        self.signal = {
            "direction": "SHORT",
            "timestamp_ms": self.entry_ts,
            "entry": 100.0,
            "risk_distance": 2.0,
            "sl": 102.0,
        }

    def test_trend_macd_tp1_and_breakeven_sl_reply_to_original_entry(self):
        position = create_position(
            "eth_usdt", "1h", self.signal, strategy="TREND_MACD"
        )
        position["telegram_message_id"] = 778899
        state = {
            "version": 1,
            "symbols": {
                "eth_usdt": {"active": position, "history": []},
            },
            "notification_outbox": [],
            "signal_audit": [],
        }
        self.assertFalse(is_short_trade(state, position["trade_id"]))
        sent = []

        # First closed candle reaches SHORT TP1 (98.0): one third closes and
        # the stop moves to entry (100.0).
        tp1_messages, done = advance(
            position,
            [candle(self.entry_ts + 3_600_000, high=99.0, low=97.8, close=98.2)],
            "1h",
        )
        self.assertFalse(done)
        self.assertEqual(position["active_stop_stage"], "BE")
        self.assertEqual(position["active_stop"], position["entry"])
        self.assertEqual(position["next_target_index"], 1)
        self.assertTrue(tp1_messages)

        enqueue_notification(
            state, "lifecycle:tm:tp1", "lifecycle", tp1_messages[0],
            symbol="eth_usdt", trade_id=position["trade_id"],
            reply_to_message_id=position["telegram_message_id"],
        )

        # The following closed candle returns to entry and hits breakeven.
        be_messages, done = advance(
            position,
            [candle(self.entry_ts + 7_200_000, open_=99.8, high=100.2, low=99.6, close=100.0)],
            "1h",
        )
        self.assertTrue(done)
        self.assertEqual(position["exit_reason"], "SL")
        self.assertEqual(position["active_stop_stage"], "BE")
        self.assertTrue(be_messages)
        enqueue_notification(
            state, "lifecycle:tm:be", "lifecycle", be_messages[0],
            symbol="eth_usdt", trade_id=position["trade_id"],
            reply_to_message_id=position["telegram_message_id"],
        )

        with tempfile.TemporaryDirectory() as directory:
            delivered = flush_notification_outbox(
                state,
                lambda token, channel, message, reply_id=None: (
                    sent.append((message, reply_id))
                    or {"ok": True, "result": {"message_id": 9000 + len(sent)}}
                ),
                "test-token",
                "test-channel",
                Path(directory) / "state.json",
            )

        self.assertEqual(delivered, 2)
        self.assertEqual(len(sent), 2)
        self.assertEqual([item[1] for item in sent], [778899, 778899])
        self.assertEqual(state["notification_outbox"], [])

    def test_trend_macd_bypasses_legacy_symbol_gate_but_legacy_does_not(self):
        from htma_lifecycle import SUPPRESSED_SYMBOLS

        symbol = sorted(SUPPRESSED_SYMBOLS)[0]
        trend_macd = {"direction": "SHORT", "strategy": "TREND_MACD"}
        legacy = {"direction": "SHORT", "strategy": "HTMA_MARKITTICK"}

        self.assertTrue(passes_symbol_performance_gate(symbol, trend_macd))
        self.assertFalse(passes_symbol_performance_gate(symbol, legacy))
        self.assertTrue(passes_symbol_performance_gate("eth_usdt", legacy))

    def test_legacy_short_is_suppressed_but_trend_macd_short_is_delivered(self):
        legacy = create_position("btc_usdt", "1h", self.signal)
        trend_macd = create_position(
            "eth_usdt", "1h", self.signal, strategy="TREND_MACD"
        )
        state = {
            "version": 1,
            "symbols": {
                "btc_usdt": {"active": legacy, "history": []},
                "eth_usdt": {"active": trend_macd, "history": []},
            },
            "notification_outbox": [],
            "signal_audit": [],
        }
        self.assertTrue(is_short_trade(state, legacy["trade_id"]))
        self.assertFalse(is_short_trade(state, trend_macd["trade_id"]))
        enqueue_notification(
            state, "entry:legacy", "entry", "legacy private",
            symbol="btc_usdt", trade_id=legacy["trade_id"],
        )
        enqueue_notification(
            state, "entry:trend-macd", "entry", "Trend+MACD public",
            symbol="eth_usdt", trade_id=trend_macd["trade_id"],
        )
        delivered_messages = []

        with tempfile.TemporaryDirectory() as directory:
            delivered = flush_notification_outbox(
                state,
                lambda token, channel, message, reply_id=None: (
                    delivered_messages.append(message)
                    or {"ok": True, "result": {"message_id": 12345}}
                ),
                "test-token",
                "test-channel",
                Path(directory) / "state.json",
            )

        self.assertEqual(delivered, 1)
        self.assertEqual(delivered_messages, ["Trend+MACD public"])
        self.assertEqual(len(state.get("shadow_short_notifications", [])), 1)
        self.assertEqual(state["notification_outbox"], [])


if __name__ == "__main__":
    unittest.main()
