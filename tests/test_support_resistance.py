import unittest
from support_resistance import atr_values, confirmed_pivots, detect_support_resistance, classic_pivots, merge_timeframe_levels


def candles(values):
    return [{"open":o,"high":h,"low":l,"close":c,"volume":v} for o,h,l,c,v in values]


class SupportResistanceTests(unittest.TestCase):
    def test_pivot_waits_for_right_confirmation_bars(self):
        rows=candles([(10,11,9,10,100),(10,12,9,11,100),(11,15,10,13,150),(12,13,10,11,100),(11,12,9,10,100),(10,11,8,9,100)])
        early=confirmed_pivots(rows,left=2,right=2,as_of_index=3)
        confirmed=confirmed_pivots(rows,left=2,right=2,as_of_index=4)
        self.assertFalse(any(p[1]==2 and p[3]=="HIGH" for p in early))
        self.assertTrue(any(p[1]==2 and p[3]=="HIGH" for p in confirmed))

    def test_future_bars_cannot_change_past_snapshot(self):
        rows=candles([(10,11,9,10,100)]*40)
        rows[20]={"open":10,"high":14,"low":9,"close":12,"volume":200}
        past=detect_support_resistance(rows,as_of_index=25,left=2,right=2)
        extended=rows+candles([(12,20,11,19,500)]*10)
        self.assertEqual(past,detect_support_resistance(extended,as_of_index=25,left=2,right=2))

    def test_flat_plateau_does_not_create_duplicate_pivots(self):
        self.assertEqual(confirmed_pivots(candles([(10,12,9,11,100)]*20),left=2,right=2),[])

    def test_atr_resets_after_invalid_candle(self):
        rows=candles([(10,12,9,11,100)]*4)
        rows[2]={"open":10,"high":8,"low":9,"close":10,"volume":100}
        self.assertIsNone(atr_values(rows,period=2)[3])

    def test_traditional_pivot_formula(self):
        levels=classic_pivots(110,90,100)
        self.assertAlmostEqual(levels["P"],100)
        self.assertAlmostEqual(levels["R1"],110)
        self.assertAlmostEqual(levels["S1"],90)
        self.assertAlmostEqual(levels["R2"],120)
        self.assertAlmostEqual(levels["S2"],80)

    def test_invalid_previous_ohlc_rejected(self):
        with self.assertRaises(ValueError):
            classic_pivots(110,90,120)

    def test_bad_as_of_index_is_rejected(self):
        with self.assertRaises(ValueError):
            detect_support_resistance(candles([(10,11,9,10,100)]*30),as_of_index=40)

    def test_invalid_parameters_are_rejected(self):
        with self.assertRaises(ValueError):
            detect_support_resistance(candles([(10,11,9,10,100)]*30),left=0)

    def test_empty_input_returns_empty_levels(self):
        self.assertEqual(detect_support_resistance([]),{"as_of_index":-1,"levels":[]})

    def test_upside_move_does_not_break_a_support_zone(self):
        rows=[]
        for i in range(60):
            rows.append({"open":10.5,"high":11.0,"low":10.0,"close":10.5,"volume":100})
        for i,low in ((15,9.80),(30,9.82),(45,9.81)):
            rows[i]={"open":10.5,"high":10.8,"low":low,"close":10.4,"volume":150}
        result=detect_support_resistance(rows,left=2,right=2,atr_period=5,timeframe="30m")
        supports=[level for level in result["levels"] if level["origin_side"]=="LOW"]
        self.assertTrue(supports)
        self.assertEqual(supports[0]["status"],"ACTIVE")
        self.assertEqual(supports[0]["role"],"SUPPORT")

    def test_level_freshness_metadata_is_exposed(self):
        rows = []
        for _ in range(60):
            rows.append({"open": 10.5, "high": 11.0, "low": 10.0,
                         "close": 10.5, "volume": 100})
        for i, low in ((15, 9.80), (30, 9.82), (45, 9.81)):
            rows[i] = {"open": 10.5, "high": 10.8, "low": low,
                       "close": 10.4, "volume": 150}
        result = detect_support_resistance(
            rows, left=2, right=2, atr_period=5, timeframe="30m"
        )
        support = next(x for x in result["levels"] if x["origin_side"] == "LOW")
        self.assertGreaterEqual(support["age_bars"], 0)
        self.assertGreaterEqual(support["recency_score"], 0)
        self.assertLessEqual(support["recency_score"], 100)

    def test_support_break_and_retest_flips_role_to_resistance(self):
        rows = [
            {"open": 10.5, "high": 11.0, "low": 10.0,
             "close": 10.5, "volume": 100}
            for _ in range(62)
        ]
        for i, low in ((15, 9.80), (30, 9.82), (45, 9.81)):
            rows[i] = {"open": 10.5, "high": 10.8, "low": low,
                       "close": 10.4, "volume": 150}
        for i in (55, 56):
            rows[i] = {"open": 9.3, "high": 9.4, "low": 9.1,
                       "close": 9.3, "volume": 180}
        rows[57] = {"open": 9.7, "high": 9.9, "low": 9.5,
                    "close": 9.7, "volume": 160}
        rows[58] = {"open": 9.7, "high": 9.85, "low": 9.55,
                    "close": 9.65, "volume": 120}
        rows[59] = {"open": 9.65, "high": 9.8, "low": 9.5,
                    "close": 9.6, "volume": 120}
        result = detect_support_resistance(
            rows, left=2, right=2, atr_period=5, timeframe="30m"
        )
        flipped = [
            x for x in result["levels"]
            if x["origin_side"] == "LOW" and x["status"] == "ROLE_FLIPPED"
        ]
        self.assertTrue(flipped)
        self.assertEqual(flipped[0]["role"], "RESISTANCE")

    def test_confirmed_break_without_retest_stays_broken(self):
        rows = [
            {"open": 10.5, "high": 11.0, "low": 10.0,
             "close": 10.5, "volume": 100}
            for _ in range(62)
        ]
        for i, low in ((15, 9.80), (30, 9.82), (45, 9.81)):
            rows[i] = {"open": 10.5, "high": 10.8, "low": low,
                       "close": 10.4, "volume": 150}
        for i in (55, 56, 57, 58, 59):
            rows[i] = {"open": 9.3, "high": 9.4, "low": 9.1,
                       "close": 9.3, "volume": 180}
        result = detect_support_resistance(
            rows, left=2, right=2, atr_period=5, timeframe="30m"
        )
        broken = [
            x for x in result["levels"]
            if x["origin_side"] == "LOW" and x["status"] == "BROKEN"
        ]
        self.assertTrue(broken)

    def test_timeframe_confluence_is_merged(self):
        merged=merge_timeframe_levels([
            [{"role":"SUPPORT","center":100,"low":99,"high":101,"score":70,"timeframe":"30m"}],
            [{"role":"SUPPORT","center":100.1,"low":99.5,"high":100.5,"score":80,"timeframe":"4h"}],
        ])
        self.assertEqual(len(merged),1)
        self.assertEqual(merged[0]["confluence"],2)
        self.assertEqual(set(merged[0]["timeframes"]),{"30m","4h"})


if __name__=="__main__":
    unittest.main()
