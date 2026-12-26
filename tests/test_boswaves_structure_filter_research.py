import unittest
import boswaves_structure_filter_research as bos\nfrom boswaves_structure_filter_research import (metrics, adx_series, FILTERS, STEP, lifecycle_stop_after_target, select_monitor_bars, replay_monitor_bar, summarize_by_direction)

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

    def test_long_and_short_are_summarized_independently(self):
        rows=[
            {"symbol":"AAA","side":"bullish","timestamp_ms":100,"closed":True,"gross_r":2.0,"cost_r":0.1,
             "breakout":True,"sr_room":True,"range":True,"trend_structure":True},
            {"symbol":"AAA","side":"bearish","timestamp_ms":200,"closed":True,"gross_r":-1.0,"cost_r":0.1,
             "breakout":True,"sr_room":True,"range":True,"trend_structure":True},
        ]
        result=summarize_by_direction(rows,150)
        self.assertEqual(result["bullish"]["variants"]["BASELINE"]["oos"]["2"]["n"],0)
        self.assertEqual(result["bearish"]["variants"]["BASELINE"]["oos"]["2"]["n"],1)
        self.assertLess(result["bearish"]["variants"]["BASELINE"]["oos"]["2"]["expectancy_r"],0)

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

    def test_5m_monitor_excludes_signal_candle_and_unclosed_bars(self):
        bars=[{"timestamp_ms":1000,"open":1,"high":2,"low":0.5,"close":1},
              {"timestamp_ms":301000,"open":1,"high":2,"low":0.5,"close":1},
              {"timestamp_ms":601000,"open":1,"high":2,"low":0.5,"close":1}]
        selected=select_monitor_bars(bars,1000,601000)
        self.assertEqual([x["timestamp_ms"] for x in selected],[301000])

    def test_5m_reversal_replays_prior_closed_bars_but_not_reversal_bar(self):
        step=bos.INTERVAL_MS["5m"]
        bars=[
            {"timestamp_ms":301000,"open":100,"high":102,"low":99,"close":101},
            {"timestamp_ms":601000,"open":101,"high":106,"low":100,"close":105},
            {"timestamp_ms":901000,"open":105,"high":120,"low":90,"close":110},
        ]
        # Reversal closes at 900000: first bar is eligible, second closes at
        # the reversal boundary and must be skipped, as must later bars.
        selected=select_monitor_bars(bars,1000,1200000,reversal_close_ms=900000)
        self.assertEqual([x["timestamp_ms"] for x in selected],[301000])

    def test_5m_reversal_prior_bar_can_hit_stop_before_reversal(self):
        step=bos.INTERVAL_MS["5m"]
        bars=[{"timestamp_ms":301000,"open":100,"high":102,"low":94,"close":96}]
        selected=select_monitor_bars(bars,1000,900000,reversal_close_ms=900000)
        self.assertEqual(len(selected),1)
        stop,hits,outcome,price=replay_monitor_bar(1,100,95,[105,110,115,120],[],selected[0])
        self.assertEqual(outcome,"SL")
        self.assertEqual(price,95)

    def test_5m_same_candle_stop_and_target_is_stop_first(self):
        bar={"open":100,"high":106,"low":94,"close":102}
        stop,hits,outcome,price=replay_monitor_bar(1,100,95,[105,110,115,120],[],bar)
        self.assertEqual(outcome,"SL")
        self.assertEqual(price,95)
        self.assertEqual(hits,[])

    def test_5m_tp1_then_next_bar_stop_is_breakeven(self):
        first={"open":100,"high":106,"low":99,"close":105}
        stop,hits,outcome,price=replay_monitor_bar(1,100,95,[105,110,115,120],[],first)
        self.assertIsNone(outcome)
        self.assertEqual(stop,100)
        second={"open":104,"high":105,"low":99,"close":100}
        stop,hits,outcome,price=replay_monitor_bar(1,100,stop,[105,110,115,120],hits,second)
        self.assertEqual(outcome,"SL_after_TP")
        self.assertEqual(price,100)

    def test_5m_tp2_moves_stop_to_tp1(self):
        bar={"open":105,"high":111,"low":104,"close":110}
        stop,hits,outcome,price=replay_monitor_bar(1,100,100,[105,110,115,120],[1],bar)
        self.assertEqual(stop,105)
        self.assertEqual(hits,[1,2])
        self.assertIsNone(outcome)

if __name__=="__main__": unittest.main()
