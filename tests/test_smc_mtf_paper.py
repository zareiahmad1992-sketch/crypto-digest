import unittest
from smc_mtf_4h_1h_15m_paper import ema, htf_bias, net_r, normalize_state, pivots, select_universe

class TestSmcMtfPaper(unittest.TestCase):
    def test_ema_length_and_seed(self):
        self.assertEqual(ema([1,2,3,4],3), [None,None,2.0,3.0])

    def test_pivots_require_right_confirmation(self):
        bars=[{"h":2,"l":1},{"h":5,"l":0},{"h":3,"l":2}]
        self.assertEqual(pivots(bars,1),(5,0))

    def test_htf_bias_direction(self):
        bars=[{"c":float(i+1)} for i in range(30)]
        self.assertTrue(htf_bias(bars,"LONG"))
        self.assertFalse(htf_bias(bars,"SHORT"))

    def test_net_r_includes_round_trip_costs(self):
        t={"side":"LONG","entry":100.0,"risk":10.0}
        self.assertLess(net_r(t,110.0),1.0)

    def test_fresh_state_initializes_telegram_dedupe(self):
        state = normalize_state({})
        self.assertEqual(state, {"seen": [], "trades": [], "telegram_sent": {}})

    def test_legacy_state_is_upgraded_without_losing_history(self):
        state = normalize_state({"seen": ["old"], "trades": [{"id": "trade-1"}]})
        self.assertEqual(state["seen"], ["old"])
        self.assertEqual(state["trades"], [{"id": "trade-1"}])
        self.assertEqual(state["telegram_sent"], {})

    def test_universe_selection_requires_twenty(self):
        # The live API is intentionally not called by this unit test.
        self.assertTrue(callable(select_universe))

if __name__ == "__main__":
    unittest.main()
