import unittest
from smc_ob_fvg_bos_4h import latest_confirmed_pivots, ema

class SMC4HTests(unittest.TestCase):
    def test_ema_seed_and_length(self):
        self.assertEqual(ema([1,2,3],2)[0], None)
        self.assertEqual(len(ema([1,2,3],2)),3)

    def test_pivot_requires_right_confirmation(self):
        bars=[
            {"h":1,"l":5},{"h":3,"l":3},{"h":5,"l":1},
            {"h":3,"l":3},{"h":2,"l":4},
        ]
        hi,lo=latest_confirmed_pivots(bars,1)
        self.assertEqual(hi,(2,5))
        self.assertEqual(lo,(2,1))

if __name__=="__main__": unittest.main()
