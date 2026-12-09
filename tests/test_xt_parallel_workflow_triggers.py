import re
import unittest
from pathlib import Path


class XTParallelResearchWorkflowTriggerTests(unittest.TestCase):
    def test_every_matrix_lane_script_and_test_triggers_main_push_workflow(self):
        workflow_path = (
            Path(__file__).resolve().parents[1]
            / ".github"
            / "workflows"
            / "xt-parallel-research.yml"
        )
        workflow = workflow_path.read_text(encoding="utf-8")
        push_match = re.search(
            r"(?ms)^  push:\n(?P<body>.*?)(?=^permissions:)",
            workflow,
        )
        self.assertIsNotNone(push_match, "workflow must retain its push trigger")
        push_section = push_match.group("body")

        required_paths = (
            ".github/workflows/xt-parallel-research.yml",
            "backtest_xt.py",
            "tests/test_xt_backtest.py",
            "strategy_experiments.py",
            "tests/test_strategy_experiments.py",
            "staged_signal_research.py",
            "tests/test_staged_signal_research.py",
            "smc_structure_research.py",
            "tests/test_smc_structure_research.py",
            "momentum_volume_timeframe_research.py",
            "tests/test_momentum_volume_timeframe_research.py",
            "tradingview_idea_research.py",
            "tests/test_tradingview_idea_research.py",
        )
        for path in required_paths:
            with self.subTest(path=path):
                self.assertIn(f'"{path}"', push_section)

    def test_shared_fee_and_funding_dependencies_retrigger_research_lanes(self):
        workflow_path = (
            Path(__file__).resolve().parents[1]
            / ".github"
            / "workflows"
            / "xt-parallel-research.yml"
        )
        workflow = workflow_path.read_text(encoding="utf-8")
        push_section = re.search(
            r"(?ms)^  push:\n(?P<body>.*?)(?=^permissions:)",
            workflow,
        ).group("body")
        for path in (
            "xt_fee_schedule.py",
            "tests/test_xt_fee_schedule.py",
            "xt_funding_history.py",
            "tests/test_xt_funding_history.py",
        ):
            with self.subTest(path=path):
                self.assertIn(f'"{path}"', push_section)


if __name__ == "__main__":
    unittest.main()
