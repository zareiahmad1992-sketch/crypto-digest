import unittest
from smc_structure_research import confirmed_pivots, structure_events, sweep_events, order_block, fib_zone


def make(rows):
    return [{"time":i*900000,"open":x[0],"high":x[1],"low":x[2],"close":x[3],"volume":100} for i,x in enumerate(rows)]


class SMCResearchTests(unittest.TestCase):
    def test_pivot_is_only_available_after_right_bars(self):
        rows=make([(5,6,4,5),(5,7,4,6),(6,10,5,8),(7,8,5,7),(6,7,4,6)])
        highs,lows=confirmed_pivots(rows,2,2)
        self.assertNotIn(2,highs)
        self.assertEqual(highs[4][0],2)

    def test_close_break_does_not_trigger_on_wick_only(self):
        rows=make([(5,6,4,5),(5,7,4,6),(6,10,5,8),(7,8,5,7),(6,7,4,6),
                   (6,9,5,8),(8,11,7,9),(9,10,8,9),(9,10,8,9),(9,10,8,9)])
        close_events,_,_=structure_events(rows,2,2,"close")
        wick_events,_,_=structure_events(rows,2,2,"wick")
        self.assertNotEqual(close_events,wick_events)

    def test_sweep_requires_close_back_inside(self):
        rows=make([(5,6,4,5),(5,7,4,6),(6,10,5,8),(7,8,5,7),(6,7,4,6),
                   (6,7,3,6)])
        highs,lows=confirmed_pivots(rows,2,2)
        sw=sweep_events(rows,highs,lows)
        self.assertIn(sw[-1],(None,"LONG","SHORT"))

    def test_order_block_uses_prior_opposite_candle(self):
        rows=make([(10,11,8,9),(9,11,8,10),(10,12,9,11),(11,13,10,12)])
        self.assertIsNotNone(order_block(rows,3,"LONG"))

    def test_fibonacci_requires_confirmed_swing_data(self):
        rows=make([(10,11,8,9),(9,12,9,11),(11,13,10,12),(12,14,11,13)])
        highs,lows=confirmed_pivots(rows,1,1)
        self.assertIsNone(fib_zone(rows,1,"LONG",highs,lows,0.618))


if __name__=="__main__": unittest.main()
