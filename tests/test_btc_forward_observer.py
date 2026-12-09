import unittest

from research.btc_lab.forward_observer import POLICY_PATH, classify_target_scenarios


class ForwardPolicyTests(unittest.TestCase):
    def test_trade_is_matured_only_when_all_target_scenarios_close(self):
        self.assertEqual(
            classify_target_scenarios({"1R": {"status": "CLOSED"}, "2R": {"status": "CLOSED"}}),
            "MATURED",
        )
        self.assertEqual(
            classify_target_scenarios({"1R": {"status": "CLOSED"}, "2R": {"status": "INCOMPLETE_DATA_GAP"}}),
            "INCOMPLETE_DATA_GAP",
        )
        self.assertEqual(
            classify_target_scenarios({"1R": {"status": "CLOSED"}, "2R": {"status": "MISSING_ENTRY_MARK"}}),
            "MISSING_EXECUTION_DATA",
        )
        self.assertEqual(
            classify_target_scenarios({"1R": {"status": "NO_HORIZON_MARK"}}),
            "INSUFFICIENT_HORIZON_DATA",
        )

    def test_policy_has_frozen_boundary_and_fixed_rules(self):
        import json
        policy = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
        self.assertEqual(policy["policy_id"], "btc-forward-v1")
        self.assertGreater(policy["freeze_after_ms"], 0)
        self.assertEqual(policy["confirmation"]["max_wait_closed_15m_bars"], 4)
        self.assertEqual(policy["targets_r"], [1, 2, 3])
        self.assertEqual(
            policy["signal_source"], "binance_usdm_last_trade_ohlc"
        )
        self.assertEqual(
            policy["execution_source"], "binance_usdm_mark_price_ohlc"
        )


if __name__ == "__main__":
    unittest.main()
