import unittest
from unittest.mock import patch

from simple_mtf_strategy import aligned_direction, opposing_order_block, order_block_target
import futures_alerts as engine


class SimpleMultiTimeframeTests(unittest.TestCase):
    def test_long_requires_symbol_4h_and_1h_bullish(self):
        self.assertEqual(aligned_direction("BULLISH", "BULLISH"), "BULLISH")

    def test_short_requires_symbol_4h_and_1h_bearish(self):
        self.assertEqual(aligned_direction("BEARISH", "BEARISH"), "BEARISH")

    def test_mixed_or_unknown_symbol_trend_blocks_entry(self):
        self.assertIsNone(aligned_direction("BEARISH", "BULLISH"))
        self.assertIsNone(aligned_direction("UNKNOWN", "BULLISH"))

    def test_btc_mismatch_does_not_override_symbol_direction(self):
        context = {"btc_4h": "BEARISH", "btc_1h": "BULLISH",
                   "symbol_4h": "BULLISH", "symbol_1h": "BULLISH",
                   "order_block_30m": {"low": 110, "high": 112}}
        with patch.object(engine, "calc_ema", side_effect=[99.0, 98.0]), \
             patch.object(engine, "calc_atr", return_value=1.0), \
             patch.object(engine, "calc_rsi", return_value=60.0), \
             patch.object(engine, "compute_position_size", return_value={"stop_pct": 1.0}):
            candles = [{"time": 0, "open": 99.0, "high": 101.0, "low": 98.0,
                        "close": 100.0, "volume": 100.0} for _ in range(60)]
            candles[-1].update({"time": 0, "open": 99.0, "high": 101.0,
                               "low": 98.0, "close": 100.0, "volume": 200.0})
            setup, reason = engine.evaluate_setup(
                "eth_usdt", candles, "BULLISH", lambda: 100.0, lambda: "BULLISH",
                now=900000, mtf_context=context,
            )
        self.assertIsNotNone(setup)
        self.assertEqual(setup["side"], "LONG")

    def test_live_engine_requires_symbol_4h_and_1h_alignment(self):
        context = {"btc_4h": "BULLISH", "btc_1h": "BULLISH",
                   "symbol_4h": "BEARISH", "symbol_1h": "BULLISH",
                   "order_block_30m": {"low": 105, "high": 108}}
        setup, reason = engine.evaluate_setup(
            "eth_usdt", [{}] * 60, "BULLISH", lambda: 100.0, lambda: "BULLISH",
            now=1, mtf_context=context,
        )
        self.assertIsNone(setup)
        self.assertEqual(reason, "trend_mismatch")

    def test_live_engine_requires_30m_order_block(self):
        context = {"symbol_4h": "BULLISH", "symbol_1h": "BULLISH",
                   "order_block_30m": None}
        setup, reason = engine.evaluate_setup(
            "eth_usdt", [{}] * 60, "BULLISH", lambda: 100.0, lambda: "BULLISH",
            now=1, mtf_context=context,
        )
        self.assertIsNone(setup)
        self.assertEqual(reason, "no_order_block")


    def test_4h_regime_does_not_call_flat_market_bullish(self):
        candles = [{"time": i, "open": 100.0, "high": 101.0, "low": 99.0,
                    "close": 100.0, "volume": 100.0} for i in range(80)]
        self.assertEqual(engine.trend_from_closed_4h(candles), "NEUTRAL")


    def test_pending_revalidation_uses_dedicated_4h_regime(self):
        now = 10_000_000
        candles = [{"time": 1, "open": 1, "high": 2, "low": 0.5,
                    "close": 1.5, "volume": 10}] * 80
        with patch.object(engine, "get_klines", return_value=candles), \
             patch.object(engine, "closed_only", side_effect=lambda rows, interval, now=None: rows), \
             patch.object(engine, "validate_closed_candles", return_value=(True, "ok")), \
             patch.object(engine, "get_4h_trend", return_value="BULLISH"), \
             patch.object(engine, "trend_from_closed_1h", return_value="BULLISH") as trend_1h, \
             patch.object(engine, "trend_from_closed_4h", return_value="BULLISH") as trend_4h, \
             patch.object(engine, "aligned_direction", return_value="BULLISH"), \
             patch.object(engine, "opposing_order_block", return_value=None), \
             patch.object(engine, "evaluate_setup", return_value=(None, "signal_changed")):
            result, reason = engine.revalidate_pending_approval(
                {"symbol": "eth_usdt", "trigger_time": now - 1},
                {}, now=now, btc_trend_4h="BULLISH",
            )
        self.assertIsNone(result)
        self.assertEqual(reason, "signal_changed")
        trend_1h.assert_called_once_with(candles)
        trend_4h.assert_called_once_with(candles)

    def test_pending_revalidation_rejects_invalid_candle_snapshot(self):
        now = 10_000_000
        candles = [{"time": 1, "open": 1, "high": 2, "low": 0.5,
                    "close": 1.5, "volume": 10}] * 80
        with patch.object(engine, "get_klines", return_value=candles), \
             patch.object(engine, "closed_only", side_effect=lambda rows, interval, now=None: rows), \
             patch.object(engine, "validate_closed_candles", return_value=(False, "stale_data")) as validate, \
             patch.object(engine, "trend_from_closed_1h") as trend_1h, \
             patch.object(engine, "trend_from_closed_4h") as trend_4h:
            result, reason = engine.revalidate_pending_approval(
                {"symbol": "eth_usdt", "trigger_time": now - 1},
                {}, now=now, btc_trend_4h="BULLISH",
            )
        self.assertIsNone(result)
        self.assertEqual(reason, "market_data_15m:stale_data")
        validate.assert_called_once()
        trend_1h.assert_not_called()
        trend_4h.assert_not_called()

    @patch("simple_mtf_strategy.latest_order_block")
    def test_stale_order_block_is_rejected(self, detect):
        detect.return_value = {"side": "SHORT", "index": 2, "detected_at_index": 5,
                               "low": 100.0, "high": 101.0, "invalidated": False}
        candles = [{"low": 110.0, "high": 111.0} for _ in range(40)]
        self.assertIsNone(opposing_order_block(candles, "LONG"))

    @patch("simple_mtf_strategy.latest_order_block")
    def test_fresh_opposing_order_block_is_accepted(self, detect):
        detect.return_value = {"side": "SHORT", "index": 20, "detected_at_index": 25,
                               "low": 100.0, "high": 101.0, "invalidated": False}
        candles = [{"low": 110.0, "high": 111.0} for _ in range(40)]
        self.assertIsNotNone(opposing_order_block(candles, "LONG"))

    @patch("simple_mtf_strategy.latest_order_block")
    def test_retested_order_block_is_rejected(self, detect):
        detect.return_value = {"side": "SHORT", "index": 20, "detected_at_index": 25,
                               "low": 100.0, "high": 101.0, "invalidated": False}
        candles = [{"low": 110.0, "high": 111.0} for _ in range(40)]
        candles[35] = {"low": 100.5, "high": 102.0}
        self.assertIsNone(opposing_order_block(candles, "LONG"))


class CuratedUniverseTests(unittest.TestCase):
    def test_radar_universe_is_capped_at_thirty_curated_symbols(self):
        self.assertEqual(len(engine.CORE_SYMBOLS), 30)
        self.assertEqual(len(engine.FALLBACK_SYMBOLS), 30)
        self.assertLessEqual(engine.MAX_SCAN_SYMBOLS, 30)
        self.assertEqual(len(set(engine.CORE_SYMBOLS)), 30)

    def test_curated_universe_prioritizes_major_liquid_markets(self):
        expected = {"btc_usdt", "eth_usdt", "bnb_usdt", "xrp_usdt", "sol_usdt"}
        self.assertTrue(expected.issubset(set(engine.CORE_SYMBOLS)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
