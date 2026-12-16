import unittest
from unittest.mock import patch
from boswaves_historical_outcome_backtest import evaluate_symbol

class OutcomeReplayTests(unittest.TestCase):
    def make_event(self):
        return {"symbol":"abc_usdt","trade_id":"abc:100","direction":"LONG",
                "candle_open_ms":100,"signal_price":100.0,"stop":90.0,
                "targets":[{"index":1,"price":110.0},{"index":2,"price":120.0},
                           {"index":3,"price":130.0},{"index":4,"price":140.0}]}

    @patch("boswaves_historical_outcome_backtest.calculate", return_value={"flips":[]})
    def test_tp1_then_breakeven_stop_is_partial_not_full_success(self, _):
        candles=[{"timestamp_ms":100,"open":100,"high":101,"low":99,"close":100},
                 {"timestamp_ms":101,"open":100,"high":111,"low":99,"close":108},
                 {"timestamp_ms":102,"open":108,"high":109,"low":99,"close":100}]
        row=evaluate_symbol("abc_usdt",candles,[self.make_event()])[0]
        self.assertEqual(row["tp_hits"],[1])
        self.assertEqual(row["outcome"],"SL_after_TP")

    @patch("boswaves_historical_outcome_backtest.calculate", return_value={"flips":[]})
    def test_stop_wins_same_candle_ambiguity(self, _):
        candles=[{"timestamp_ms":100,"open":100,"high":101,"low":99,"close":100},
                 {"timestamp_ms":101,"open":100,"high":111,"low":89,"close":105}]
        row=evaluate_symbol("abc_usdt",candles,[self.make_event()])[0]
        self.assertEqual(row["outcome"],"SL_before_TP")
        self.assertEqual(row["tp_hits"],[])

if __name__ == "__main__":
    unittest.main()
