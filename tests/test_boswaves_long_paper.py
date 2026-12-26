import tempfile
import unittest
from pathlib import Path

import boswaves_long_paper as paper


class LongPaperTests(unittest.TestCase):
    def test_costs_reduce_net_r_and_stress_costs_more(self):
        trade = {"entry": 100.0, "exit": 110.0, "risk": 5.0}
        self.assertGreater(paper.net_r(trade, 1.0), paper.net_r(trade, 2.0))

    def test_metrics_empty_and_profit_factor(self):
        self.assertEqual(paper.metrics([], 2.0)["n"], 0)
        rows = [
            {"entry": 100, "exit": 110, "risk": 5},
            {"entry": 100, "exit": 95, "risk": 5},
        ]
        result = paper.metrics(rows, 1.0)
        self.assertEqual(result["n"], 2)
        self.assertIsNotNone(result["pf"])

    def test_state_schema_rejects_corruption(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "state.json"
            path.write_text('{"schema_version":99}', encoding="utf-8")
            with self.assertRaises(RuntimeError):
                paper.read_state(path)

    def test_first_state_is_empty_and_has_no_historical_entries(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "state.json"
            state = paper.read_state(path)
            self.assertEqual(state["open_trades"], {})
            self.assertEqual(state["closed_trades"], [])


if __name__ == "__main__":
    unittest.main()
