import unittest

from htma_post_stop_audit import build_reviews, _validate_stop_execution


def candle(ts, o, h, l, c):
    return {"timestamp_ms": ts, "open": o, "high": h, "low": l, "close": c, "volume": 1}


def state_for(direction="LONG"):
    entry = 100.0
    risk = 10.0
    sign = 1 if direction == "LONG" else -1
    exit_price = entry - sign * risk
    tp1 = entry + sign * risk
    trade = {
        "trade_id": "demo:1h:1000", "trace_id": "demo-trace",
        "symbol": "demo_usdt", "timeframe": "1h", "direction": direction,
        "entry": entry, "entry_ts": 1000, "risk_distance": risk,
        "targets": [tp1, entry + sign * risk * 2, entry + sign * risk * 3],
        "active_stop": exit_price, "active_stop_stage": "SL", "realized_r": -1.0,
        "closed": True, "exit_reason": "SL", "exit_ts": 1_000_000,
        "exit_price": exit_price, "telegram_message_id": 123,
    }
    return {"symbols": {"demo_usdt": {"history": [trade]}}}


class PostStopAuditTests(unittest.TestCase):
    def test_future_candles_are_not_used_before_horizon_due(self):
        state = state_for()
        report = build_reviews(state, fetcher=lambda *a: [], now_ms=1_000_000 + 23 * 3_600_000)
        self.assertEqual(report["reviews"][0]["checkpoints"]["24h"]["status"], "pending")
        self.assertEqual(report["reviews"][0]["checkpoints"]["48h"]["status"], "pending")

    def test_long_tp1_revisit_classification(self):
        state = state_for("LONG")
        rows = [candle(1_000_000 + i * 3_600_000, 90, 111, 89, 105) for i in range(1, 49)]
        report = build_reviews(state, fetcher=lambda *a: rows, now_ms=1_000_000 + 49 * 3_600_000)
        cp = report["reviews"][0]["checkpoints"]["24h"]
        self.assertEqual(cp["status"], "complete")
        self.assertEqual(cp["classification"], "possibly_too_tight_tp1_revisited")
        self.assertTrue(cp["tp1_revisited"])

    def test_short_adverse_continuation_classification(self):
        state = state_for("SHORT")
        rows = [candle(1_000_000 + i * 3_600_000, 120, 121, 91, 115) for i in range(1, 25)] + [candle(1_000_000 + i * 3_600_000, 110, 111, 91, 105) for i in range(25, 49)]
        report = build_reviews(state, fetcher=lambda *a: rows, now_ms=1_000_000 + 50 * 3_600_000)
        cp = report["reviews"][0]["checkpoints"]["24h"]
        self.assertEqual(cp["classification"], "stop_correct_adverse_continuation")
        self.assertTrue(cp["adverse_1r_reached"])

    def test_missing_candles_are_not_silently_classified(self):
        state = state_for()
        rows = [candle(1_000_000 + i * 3_600_000, 90, 91, 89, 90) for i in range(2, 25)]
        report = build_reviews(state, fetcher=lambda *a: rows, now_ms=1_000_000 + 50 * 3_600_000)
        cp = report["reviews"][0]["checkpoints"]["24h"]
        self.assertEqual(cp["status"], "incomplete_data")

    def test_long_stop_fill_is_reconciled_against_exit_ohlc(self):
        trade = state_for("LONG")["symbols"]["demo_usdt"]["history"][0]
        rows = [candle(trade["exit_ts"], 100.0, 101.0, 88.0, 90.0)]
        result = _validate_stop_execution(trade, rows)
        self.assertEqual(result["status"], "verified")
        self.assertTrue(result["stop_touched"])
        self.assertAlmostEqual(result["expected_fill_price"], trade["exit_price"])
        self.assertTrue(result["net_r_matches"])

    def test_short_stop_fill_is_reconciled_against_exit_ohlc(self):
        trade = state_for("SHORT")["symbols"]["demo_usdt"]["history"][0]
        rows = [candle(trade["exit_ts"], 100.0, 112.0, 99.0, 110.0)]
        result = _validate_stop_execution(trade, rows)
        self.assertEqual(result["status"], "verified")
        self.assertTrue(result["stop_touched"])
        self.assertAlmostEqual(result["expected_fill_price"], trade["exit_price"])

    def test_stop_exit_mismatch_is_flagged(self):
        trade = state_for("LONG")["symbols"]["demo_usdt"]["history"][0]
        trade["exit_price"] = 95.0
        rows = [candle(trade["exit_ts"], 100.0, 101.0, 88.0, 90.0)]
        result = _validate_stop_execution(trade, rows)
        self.assertEqual(result["status"], "mismatch")
        self.assertFalse(result["stored_exit_matches_expected_fill"])

    def test_missing_exit_candle_is_not_assumed_verified(self):
        trade = state_for("LONG")["symbols"]["demo_usdt"]["history"][0]
        result = _validate_stop_execution(trade, [])
        self.assertEqual(result["status"], "missing_or_duplicate_exit_candle")

    def test_non_stop_closed_trades_are_ignored(self):
        state = state_for()
        state["symbols"]["demo_usdt"]["history"][0]["exit_reason"] = "TP3"
        report = build_reviews(state, fetcher=lambda *a: [], now_ms=100_000_000)
        self.assertEqual(report["trade_count"], 0)


if __name__ == "__main__":
    unittest.main()
