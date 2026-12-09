import unittest

from portfolio_risk_replay_1m import replay_trade_snapshots_1m
from xt_1m_trade_path_audit import MINUTE_MS, replay_1m


class PortfolioRiskReplay1mTests(unittest.TestCase):
    def trade(self, reason="SL", close=15 * MINUTE_MS):
        return {
            "setup_id": "btc_usdt:0", "symbol": "btc_usdt", "side": "LONG",
            "entry_ms": 0, "close_ms": close, "entry": "100",
            "initial_stop_price": "90", "fib_tp1": "110", "fib_tp2": "115",
            "fib_tp3": "120", "tp1_fraction": "0.5", "fee_cost_r": "0.02",
            "slippage_cost_r": "0.01", "funding_cost_r": "0.0",
            "cost_multiplier": "1.0", "r_gross": "-1.0", "exit_reason": reason,
        }

    def bars(self, count):
        return [{"time": i * MINUTE_MS, "open": 100.0, "high": 101.0,
                 "low": 99.0, "close": 100.0} for i in range(count)]

    def test_stop_reconciles_and_emits_terminal_1m_snapshot(self):
        trade = self.trade()
        bars = self.bars(15)
        bars[0]["low"] = 89.0
        path = replay_1m(trade, bars)
        self.assertTrue(path["passed"])
        rows, checks = replay_trade_snapshots_1m(trade, bars, [])
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[-1]["timestamp_ms"], MINUTE_MS)
        self.assertFalse(rows[-1]["is_open"])
        self.assertAlmostEqual(checks["gross_r_abs_diff"], 0.0)
        self.assertEqual(checks["conflicts"], [])

    def test_tp1_then_later_be_stop_is_not_false_ambiguity(self):
        trade = self.trade(reason="BE_STOP")
        trade["r_gross"] = "0.5075"
        bars = self.bars(15)
        bars[1]["high"], bars[1]["low"] = 111.0, 101.0
        bars[2]["open"], bars[2]["low"] = 101.0, 100.0
        path = replay_1m(trade, bars)
        self.assertTrue(path["passed"])
        rows, checks = replay_trade_snapshots_1m(trade, bars, [])
        self.assertAlmostEqual(rows[-1]["realized_r"], 0.5075)
        self.assertEqual(checks["conflicts"], [])

    def test_funding_is_charged_at_exact_settlement_minute(self):
        trade = self.trade(reason="TIME_EXIT", close=481 * MINUTE_MS)
        trade["r_gross"] = "0.0"
        trade["funding_cost_r"] = "0.01"
        bars = self.bars(481)
        funding = [{"time": 480 * MINUTE_MS, "funding_rate": 0.001}]
        rows, checks = replay_trade_snapshots_1m(trade, bars, funding)
        self.assertAlmostEqual(checks["funding_cost_abs_diff"], 0.0)
        self.assertAlmostEqual(rows[-1]["funding_cost_r"], 0.01)

    def test_missing_funding_settlement_minute_is_not_forward_filled(self):
        trade = self.trade(reason="TIME_EXIT", close=482 * MINUTE_MS)
        trade["r_gross"] = "0.0"
        trade["funding_cost_r"] = "0.01"
        bars = [x for x in self.bars(482) if x["time"] != 480 * MINUTE_MS]
        funding = [{"time": 480 * MINUTE_MS, "funding_rate": 0.001}]
        with self.assertRaisesRegex(ValueError, "missing exact 1m funding settlement candle"):
            replay_trade_snapshots_1m(trade, bars, funding)


if __name__ == "__main__":
    unittest.main()
