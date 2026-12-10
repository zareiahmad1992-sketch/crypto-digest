import unittest
from support_resistance import confirmed_pivots, detect_support_resistance, classic_pivots


def candles(values):
    return [{"open":o,"high":h,"low":l,"close":c,"volume":v} for o,h,l,c,v in values]


class SupportResistanceTests(unittest.TestCase):
    def test_pivot_waits_for_right_confirmation_bars(self):
        rows=candles([(10,11,9,10,100),(10,12,9,11,100),(11,15,10,13,150),
                      (12,13,10,11,100),(11,12,9,10,100),(10,11,8,9,100)])
        early=confirmed_pivots(rows,left=2,right=2,as_of_index=3)
        confirmed=confirmed_pivots(rows,left=2,right=2,as_of_index=4)
        self.assertFalse(any(p[1]==2 and p[3]=="HIGH" for p in early))
        self.assertTrue(any(p[1]==2 and p[3]=="HIGH" for p in confirmed))

    def test_future_bars_cannot_change_past_snapshot(self):
        rows=candles([(10,11,9,10,100)]*40)
        rows[20]={"open":10,"high":14,"low":9,"close":12,"volume":200}
        past=detect_support_resistance(rows,as_of_index=25,left=2,right=2)
        extended=rows+candles([(12,20,11,19,500)]*10)
        replayed=detect_support_resistance(extended,as_of_index=25,left=2,right=2)
        self.assertEqual(past,replayed)

    def test_flat_plateau_does_not_create_duplicate_pivots(self):
        rows=candles([(10,12,9,11,100)]*20)
        self.assertEqual(confirmed_pivots(rows,left=2,right=2),[])

    def test_traditional_pivot_formula(self):
        levels=classic_pivots(110,90,100)
        self.assertAlmostEqual(levels["P"],100)
        self.assertAlmostEqual(levels["R1"],110)
        self.assertAlmostEqual(levels["S1"],90)
        self.assertAlmostEqual(levels["R2"],120)
        self.assertAlmostEqual(levels["S2"],80)

    def test_bad_as_of_index_is_rejected(self):
        with self.assertRaises(ValueError):
            detect_support_resistance(candles([(10,11,9,10,100)]*30),as_of_index=40)

    def test_empty_input_returns_empty_levels(self):
        self.assertEqual(detect_support_resistance([]),{"as_of_index":-1,"levels":[]})


if __name__=="__main__":
    unittest.main()
