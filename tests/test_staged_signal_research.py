import unittest
from staged_signal_research import (ema_series, adx_di, ichimoku, supertrend, entry_votes,
                                    closed_hour_index, agreed_side, ema_regime)


def candles(n=180):
    out=[]
    for i in range(n):
        c=100+i*0.25
        out.append({"time":i*900000,"open":c-0.1,"high":c+0.5,"low":c-0.5,
                    "close":c,"volume":100+i})
    return out


class StagedResearchTests(unittest.TestCase):
    def test_ema_has_warmup_and_trend(self):
        rows=candles(80)
        values=ema_series([x["close"] for x in rows],20)
        self.assertIsNone(values[18])
        self.assertGreater(values[-1],values[-2])

    def test_ema_regime_waits_until_both_averages_are_ready(self):
        self.assertEqual(ema_regime(123.0, None), "NEUTRAL")
        self.assertEqual(ema_regime(None, 120.0), "NEUTRAL")
        self.assertEqual(ema_regime(123.0, 120.0), "BULL")
        self.assertEqual(ema_regime(117.0, 120.0), "BEAR")
        self.assertEqual(ema_regime(120.0, 120.0), "NEUTRAL")

    def test_adx_di_are_bounded_and_directional(self):
        a,p,m=adx_di(candles(120))
        self.assertIsNotNone(a[-1])
        self.assertGreaterEqual(a[-1],0)
        self.assertLessEqual(a[-1],100)
        self.assertGreater(p[-1],m[-1])

    def test_ichimoku_waits_for_displaced_cloud(self):
        out=ichimoku(candles(100))
        self.assertIsNone(out[76])
        self.assertTrue(out[77]["bull"])

    def test_supertrend_returns_direction(self):
        out=supertrend(candles(100))
        self.assertEqual(out[-1],1)

    def test_entry_votes_use_previous_20_bars_for_breakout(self):
        rows=candles(100)
        rows[80]["close"]=rows[80]["high"]+2
        rows[80]["high"]=rows[80]["close"]+0.1
        votes=entry_votes(rows)
        self.assertIn("BREAKOUT_LONG",votes[80])
        self.assertTrue(votes[80]["BREAKOUT_LONG"])

    def test_hourly_lookup_uses_only_fully_closed_candles(self):
        ends=[100,200,300]
        self.assertEqual(closed_hour_index(ends,99),-1)
        self.assertEqual(closed_hour_index(ends,199),0)
        self.assertEqual(closed_hour_index(ends,200),1)

    def test_coin_direction_is_not_forced_to_copy_btc(self):
        self.assertEqual(agreed_side("BULL","BULL","BEAR","BEAR"),"LONG")
        self.assertEqual(agreed_side("BEAR","BEAR","BULL","BULL"),"SHORT")
        self.assertIsNone(agreed_side("BULL","BEAR","BEAR","BEAR"))

    def test_ichimoku_uses_displaced_cloud_and_no_future_bars(self):
        rows=candles(140)
        out=ichimoku(rows)
        self.assertIsNone(out[76])
        self.assertIsNotNone(out[77])
        baseline=out[90]
        changed=[dict(x) for x in rows]
        for row in changed[91:]:
            row["high"]+=1000
            row["low"]+=1000
            row["close"]+=1000
        self.assertEqual(ichimoku(changed)[90],baseline)


if __name__=="__main__":
    unittest.main()
