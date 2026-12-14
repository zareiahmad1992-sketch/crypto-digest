import tempfile, unittest
from pathlib import Path
from htma_lifecycle import advance, create_position, load_state, save_state
BASE=1700000000000
def sig(d="LONG"):
    return {"direction":d,"timestamp_ms":BASE,"entry":100.0,"risk_distance":2.0,"sl":98.0 if d=="LONG" else 102.0}
def bar(n,o=100,h=101,l=99,c=100):
    return {"timestamp_ms":BASE+n*3600000,"open":o,"high":h,"low":l,"close":c}
class LifecycleTests(unittest.TestCase):
    def test_long_short_targets(self):
        p=create_position("btc_usdt","1h",sig())
        self.assertEqual(p["targets"],[102,104,106])
        self.assertEqual(p["trace_id"],f"HTMA-BTCUSDT-1H-LONG-{BASE}")
        self.assertEqual(p["signal_id"],p["trace_id"])
        self.assertEqual(create_position("btc_usdt","1h",sig("SHORT"))["targets"],[98,96,94])
    def test_tp1_be_and_tp2_trailing(self):
        p=create_position("btc_usdt","1h",sig()); _,done=advance(p,[bar(1,h=102.2)],"1h"); self.assertFalse(done); self.assertEqual(p["active_stop"],100)
        _,done=advance(p,[bar(2,o=102,h=104.2,l=101)],"1h"); self.assertFalse(done); self.assertEqual(p["active_stop"],102)
    def test_tp3_closes_at_two_r(self):
        p=create_position("btc_usdt","1h",sig()); advance(p,[bar(1,h=102.2),bar(2,o=102,h=104.2,l=101)],"1h")
        _,done=advance(p,[bar(3,o=104,h=106.2,l=103)],"1h"); self.assertTrue(done); self.assertEqual(p["exit_reason"],"TP3"); self.assertAlmostEqual(p["realized_r"],2.0)
    def test_same_bar_stop_precedes_target(self):
        p=create_position("btc_usdt","1h",sig()); _,done=advance(p,[bar(1,h=102.2,l=97)],"1h"); self.assertTrue(done); self.assertEqual(p["exit_reason"],"SL"); self.assertAlmostEqual(p["realized_r"],-1)
    def test_gap_stop_fills_at_open(self):
        p=create_position("btc_usdt","1h",sig()); _,done=advance(p,[bar(1,o=96,h=99,l=95)],"1h"); self.assertTrue(done); self.assertEqual(p["exit_price"],96); self.assertAlmostEqual(p["realized_r"],-2)
    def test_short_tp1(self):
        p=create_position("btc_usdt","1h",sig("SHORT")); _,done=advance(p,[bar(1,h=101,l=97.8)],"1h"); self.assertFalse(done); self.assertEqual(p["active_stop"],100)
    def test_gap_in_candles_fails_closed(self):
        p=create_position("btc_usdt","1h",sig())
        with self.assertRaisesRegex(RuntimeError,"candle_gap"): advance(p,[bar(2)],"1h")
    def test_corrupt_state_fails_closed(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"s.json"; p.write_text("{")
            with self.assertRaises(RuntimeError): load_state(p)
    def test_state_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"s.json"; s={"version":1,"symbols":{},"updated_at":None}; save_state(s,p); self.assertEqual(load_state(p)["version"],1)
    def test_trace_id_is_stable_and_direction_specific(self):
        long_id=create_position("btc_usdt","1h",sig())["trace_id"]
        short_id=create_position("btc_usdt","1h",sig("SHORT"))["trace_id"]
        self.assertNotEqual(long_id,short_id)
        self.assertEqual(long_id,create_position("btc_usdt","1h",sig())["trace_id"])

if __name__=="__main__": unittest.main()
