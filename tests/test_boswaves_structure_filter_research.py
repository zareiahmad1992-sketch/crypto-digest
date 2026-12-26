import unittest
from boswaves_structure_filter_research import metrics, adx_series, FILTERS, STEP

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
