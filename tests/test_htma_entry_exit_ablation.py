import unittest
import htma_entry_exit_ablation as ablation

class AblationTests(unittest.TestCase):
    def test_confirmation_waits_for_directional_closed_candle(self):
        candles=[
            {"timestamp_ms":0,"open":100,"close":100},
            {"timestamp_ms":1,"open":100,"close":101},
            {"timestamp_ms":2,"open":101,"close":102},
            {"timestamp_ms":3,"open":102,"close":101},
        ]
        signals={0:{"direction":"LONG","atr":1}}
        variants=ablation.make_variants(candles,signals)
        self.assertIn(1,variants["next_candle_confirmation"])
        self.assertNotIn(2,variants["next_candle_confirmation"])

    def test_empty_metrics_are_zero_and_no_division(self):
        result=ablation.summarize([],1.0)
        self.assertEqual(result["trades"],0)
        self.assertEqual(result["profit_factor"],0)

if __name__=="__main__": unittest.main()
