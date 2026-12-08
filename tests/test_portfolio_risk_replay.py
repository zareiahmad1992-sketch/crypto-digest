import unittest

from portfolio_risk_replay import replay_trade_snapshots


class PortfolioRiskReplayTests(unittest.TestCase):
    def trade(self):
        return {
            "setup_id": "btc_usdt:1000", "symbol": "btc_usdt", "side": "LONG",
            "entry_ms": 1000, "close_ms": 2701000, "entry": 100.0,
            "initial_stop_price": 90.0, "fib_tp1": 110.0,
            "fib_tp2": 115.0, "fib_tp3": 120.0, "tp1_fraction": 0.5,
            "cost_multiplier": 1.0, "fee_cost_r": 0.02,
            "slippage_cost_r": 0.01, "funding_cost_r": 0.0184875,
            "r_gross": 1.375, "exit_reason": "TP3",
        }

    def candles(self):
        return [
            {"time": 1000, "close_time": 901000, "open": 100.0, "high": 102.0,
             "low": 99.0, "close": 101.0},
            {"time": 901000, "close_time": 1801000, "open": 101.0, "high": 111.0,
             "low": 100.5, "close": 110.0},
            {"time": 1801000, "close_time": 2701000, "open": 110.0, "high": 116.0,
             "low": 109.0, "close": 115.5},
            {"time": 2701000, "close_time": 3601000, "open": 115.5, "high": 121.0,
             "low": 114.0, "close": 120.0},
        ]

    def test_replays_partial_exits_and_settlement_funding(self):
        # Funding is processed at candle open before the candle's target logic.
        funding = [
            {"time": 901000, "funding_rate": 0.001},
            {"time": 1801000, "funding_rate": 0.001},
            {"time": 2701000, "funding_rate": 0.001},
        ]
        rows, checks = replay_trade_snapshots(self.trade(), self.candles(), funding)
        self.assertEqual(checks["snapshot_count"], len(rows))
        self.assertEqual(checks["r_gross_abs_diff"], 0.0)
        self.assertAlmostEqual(checks["funding_cost_abs_diff"], 0.0, places=10)
        self.assertEqual(rows[-1]["is_open"], False)
        self.assertEqual(rows[-1]["unrealized_r"], 0.0)
        self.assertAlmostEqual(rows[-1]["realized_r"], 1.375)

    def test_rejects_terminal_trade_mismatch(self):
        trade = self.trade()
        trade["r_gross"] = 1.2
        with self.assertRaisesRegex(ValueError, "terminal replay mismatch"):
            replay_trade_snapshots(trade, self.candles(), [
                {"time": 901000, "funding_rate": 0.001},
                {"time": 1801000, "funding_rate": 0.001},
                {"time": 2701000, "funding_rate": 0.001},
            ])


if __name__ == "__main__":
    unittest.main()
