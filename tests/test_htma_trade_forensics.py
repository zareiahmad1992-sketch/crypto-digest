import unittest

from htma_trade_forensics import build_report, candle_features


class HTMATradeForensicsTests(unittest.TestCase):
    def test_exit_trend_tag_is_not_mislabeled_as_pre_entry(self):
        rows = []
        for i in range(22):
            close = 99.0 if i >= 15 else 100.0
            rows.append({
                "timestamp_ms": i * 3_600_000,
                "open": 100.0, "high": 101.0, "low": 99.0,
                "close": close, "volume": 10.0,
            })
        rows[21] = {
            "timestamp_ms": 21 * 3_600_000,
            "open": 100.0, "high": 103.0, "low": 97.0,
            "close": 99.0, "volume": 30.0,
        }
        features = candle_features(rows, 21, {
            "direction": "LONG", "active_stop": 98.0, "risk_distance": 2.0,
        })
        self.assertIn("pre_exit_six_candle_trend_not_aligned", features["tags"])
        self.assertNotIn("pre_entry_six_candle_trend_not_aligned", features["tags"])
        self.assertIn("stop_candle_range_spike", features["tags"])
        self.assertIn("stop_candle_volume_spike", features["tags"])

    def test_report_distinguishes_initial_stop_from_protective_stop_exits(self):
        rows = []
        for i in range(30):
            rows.append({
                "timestamp_ms": i * 3_600_000,
                "open": 100.0, "high": 101.0, "low": 99.0,
                "close": 100.0, "volume": float(i + 1),
            })
        state = {"symbols": {"demo_usdt": {"history": [
            {
                "symbol": "demo_usdt", "timeframe": "1h", "direction": "LONG",
                "entry": 100.0, "entry_ts": 20 * 3_600_000,
                "exit_ts": 25 * 3_600_000, "exit_reason": "SL",
                "active_stop_stage": "SL", "realized_r": -1.0, "closed": True,
            },
            {
                "symbol": "demo_usdt", "timeframe": "1h", "direction": "LONG",
                "entry": 100.0, "entry_ts": 20 * 3_600_000,
                "exit_ts": 26 * 3_600_000, "exit_reason": "SL",
                "active_stop_stage": "BE", "realized_r": 0.2, "closed": True,
            },
            {
                "symbol": "demo_usdt", "timeframe": "1h", "direction": "LONG",
                "entry": 100.0, "entry_ts": 20 * 3_600_000,
                "exit_ts": 27 * 3_600_000, "exit_reason": "SL",
                "active_stop_stage": "TP1", "realized_r": 0.5, "closed": True,
            },
        ]}}}
        from unittest.mock import patch
        with patch("htma_trade_forensics.closed_candles", side_effect=lambda candles, tf, now: candles):
            report = build_report(state, fetcher=lambda *args: rows, now_ms=40 * 3_600_000)
        self.assertEqual(report["stop_loss_count"], 3)  # retained for compatibility
        self.assertEqual(report["initial_stop_loss_count"], 1)
        self.assertEqual(report["breakeven_stop_exit_count"], 1)
        self.assertEqual(report["profit_protecting_stop_exit_count"], 1)
        self.assertEqual(report["stop_exit_stage_counts"], {"SL": 1, "BE": 1, "TP1": 1})
        self.assertIn("median_entry_volume_ratio", report["winner_vs_loser_entry_context"]["winners"])
        self.assertNotIn("mean_entry_volume_ratio", report["winner_vs_loser_entry_context"]["winners"])


    def test_directional_performance_separates_coin_and_direction(self):
        from htma_trade_forensics import directional_performance

        trades = [
            ("btc_usdt", {"direction": "LONG", "realized_r": 1.0, "entry_ts": 1}),
            ("btc_usdt", {"direction": "LONG", "realized_r": -1.0, "entry_ts": 2}),
            ("btc_usdt", {"direction": "SHORT", "realized_r": -1.0, "entry_ts": 3}),
            ("eth_usdt", {"direction": "SHORT", "realized_r": 2.0, "entry_ts": 4}),
            ("eth_usdt", {"direction": "SHORT", "realized_r": 1.0, "entry_ts": 5}),
        ]
        result = directional_performance(trades)

        self.assertEqual(result["by_direction"]["LONG"]["trades"], 2)
        self.assertEqual(result["by_direction"]["LONG"]["net_r"], 0.0)
        self.assertEqual(result["by_direction"]["SHORT"]["trades"], 3)
        self.assertEqual(result["by_direction"]["SHORT"]["net_r"], 2.0)
        btc_short = next(x for x in result["by_symbol_and_direction"]
                         if x["symbol"] == "btc_usdt" and x["direction"] == "SHORT")
        self.assertEqual(btc_short["net_r"], -1.0)
        self.assertIsNotNone(btc_short["sample_warning"])
        self.assertEqual(result["chronological_trade_cohorts"]["first_70_percent"]["all_directions"]["trades"], 3)
        self.assertIn("not a fresh signal replay", result["chronological_split_note"])

    def test_stop_diagnostics_are_split_by_direction(self):
        from htma_trade_forensics import stop_diagnostics_by_direction

        reviews = [
            {"direction": "LONG", "exit_reason": "SL", "stop_stage": "SL",
             "status": "reviewed", "stop_forensics": {"tags": ["volume_spike"]}},
            {"direction": "SHORT", "exit_reason": "SL", "stop_stage": "BE",
             "status": "reviewed", "stop_forensics": {"tags": ["trend_misaligned"]}},
            {"direction": "SHORT", "exit_reason": "TP3", "stop_stage": None,
             "status": "reviewed", "stop_forensics": None},
        ]
        result = stop_diagnostics_by_direction(reviews)
        self.assertEqual(result["LONG"]["stop_stages"], {"SL": 1})
        self.assertEqual(result["SHORT"]["stop_stages"], {"BE": 1})
        self.assertEqual(result["SHORT"]["diagnostic_tags"], {"trend_misaligned": 1})


if __name__ == "__main__":
    unittest.main()
