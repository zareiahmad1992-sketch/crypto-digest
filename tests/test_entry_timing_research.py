import unittest
from entry_timing_research import COHORT, pullback_fill


class EntryTimingTests(unittest.TestCase):
    def test_entry_timing_uses_exact_official_frozen_15_symbol_cohort(self):
        self.assertEqual(COHORT, (
            "btc_usdt", "eth_usdt", "sol_usdt", "bnb_usdt", "xrp_usdt",
            "ada_usdt", "ltc_usdt", "doge_usdt", "link_usdt", "avax_usdt",
            "bch_usdt", "trx_usdt", "dot_usdt", "uni_usdt", "xlm_usdt",
        ))
        self.assertEqual(len(COHORT), 15)
        self.assertEqual(len(set(COHORT)), 15)

    def candidate(self):
        return {"symbol":"btc_usdt","side":"LONG","entry":100.0,"entry_ms":0,
                "sl":98.0,"tp1":102.0,"tp2":104.0,"tp3":106.0}

    def test_pullback_limit_records_fill(self):
        rows=[{"time":0,"open":100.0,"high":101.0,"low":99.8,"close":100.0}]
        # ATR=2/1.5, limit=99.6667; no SL/TP touched.
        rows += [{"time":900000,"open":100.0,"high":100.5,"low":99.5,"close":100.1}]
        rows += [{"time":1800000,"open":100.1,"high":100.8,"low":99.8,"close":100.2}]
        filled,status=pullback_fill(self.candidate(),rows,wait_bars=2)
        self.assertEqual(status,"filled")
        self.assertAlmostEqual(filled["entry"],99.6666667,places=5)
        self.assertEqual(filled["management_start_ms"],1800000)

    def test_pullback_unfilled_is_explicit(self):
        rows=[{"time":0,"open":100.0,"high":101.0,"low":99.8,"close":100.0},
              {"time":900000,"open":100.0,"high":100.5,"low":99.8,"close":100.1},
              {"time":1800000,"open":100.1,"high":100.8,"low":99.8,"close":100.2}]
        filled,status=pullback_fill(self.candidate(),rows,wait_bars=2)
        self.assertIsNone(filled)
        self.assertEqual(status,"unfilled")

if __name__=="__main__":unittest.main()
