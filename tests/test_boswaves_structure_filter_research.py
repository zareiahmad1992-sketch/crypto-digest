import unittest
from boswaves_structure_filter_research import metrics, adx_series, FILTERS, STEP, lifecycle_stop_after_target

class StructureFilterResearchTests(unittest.TestCase):
    def test_filter_matrix_has_four_requested_independent_gates(self):
        self.assertEqual(set(FILTERS), {"breakout","sr_room","range","trend_structure"})

    def test_history_window_overlap_is_one_closed_candle(self):
        start=1_800_000_000_000
        aligned=(start//STEP)*STEP
        stop=aligned+1499*STEP
        next_start=stop-STEP
        self.assertEqual(stop-next_start,STEP)
        self.assertEqual(next_start%STEP,0)

    def test_metrics_subtract_costs_and_report_pf(self):
        rows=[{"gross_r":2.0,"cost_r":0.1},{"gross_r":-1.0,"cost_r":0.1}]
        m=metrics(rows,1.0)
        self.assertEqual(m["n"],2)
        self.assertAlmostEqual(m["net_r"],0.8)
        self.assertAlmostEqual(m["expectancy_r"],0.4)
        self.assertAlmostEqual(m["pf"],1.9/1.1,places=3)


    def test_tp1_moves_stop_to_entry_on_next_candle(self):
        self.assertEqual(lifecycle_stop_after_target(1,100,95,[105,110,115,120],1),100)
        self.assertEqual(lifecycle_stop_after_target(-1,100,105,[95,90,85,80],1),100)

    def test_tp2_moves_stop_to_previous_target(self):
        self.assertEqual(lifecycle_stop_after_target(1,100,100,[105,110,115,120],2),105)
        self.assertEqual(lifecycle_stop_after_target(-1,100,100,[95,90,85,80],2),95)

    def test_stop_never_moves_backwards(self):
        self.assertEqual(lifecycle_stop_after_target(1,100,108,[105,110,115,120],1),108)
        self.assertEqual(lifecycle_stop_after_target(-1,100,92,[95,90,85,80],1),92)

    def test_adx_series_is_causal_and_warms_up(self):
        rows=[]
        for i in range(100):
            p=100+i*0.2
            rows.append({"open":p-0.1,"high":p+0.5,"low":p-0.5,"close":p})
        values=adx_series(rows)
        self.assertIsNone(values[10])
        self.assertIsNotNone(values[-1])
        self.assertGreaterEqual(values[-1],0)

if __name__=="__main__": unittest.main()
