import csv
import json
import tempfile
import unittest
from pathlib import Path

from htf1h_ob_ichimoku_fib import COHORT_15
from v5_report_adapter_cli import build_artifact


class V5ReportAdapterCliTests(unittest.TestCase):
    def test_builds_artifact_with_exact_provenance_and_safety_defaults(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            report_path = root / "report.json"
            trades_path = root / "trades.csv"
            output_path = root / "v5.json"
            report = {
                "run_id": "run-123",
                "generated_at_utc": "2026-12-09T00:00:00+00:00",
                "source_commit_sha": "a" * 40,
                "study_start_ms": 1,
                "study_end_ms": 100,
                "diagnostic_version": "baseline",
                "experiment_configuration": {"trendline_filter_enabled": True, "stop_mode": "sr"},
                "frozen_cohort": list(COHORT_15),
                "split": {"split_timestamp_ms": 60, "holdout_accessed": False},
                "portfolio_summary": {
                    cost: {"oos_corr_capped": {
                        "n": 30, "expectancy_r": 0.01, "profit_factor": 1.2}}
                    for cost in ("1.0x", "1.5x")
                },
                "funding_coverage_summary": {
                    "per_symbol": {
                        symbol: {"coverage_complete": True} for symbol in COHORT_15
                    }
                },
            }
            report_path.write_text(json.dumps(report), encoding="utf-8")
            fields = [
                "symbol", "side", "ob_available_ms", "trigger_ms", "entry_ms",
                "entry_model", "cost_scenario", "r_net",
            ]
            with trades_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=fields)
                writer.writeheader()
                writer.writerow({
                    "symbol": "btc_usdt", "side": "LONG", "ob_available_ms": 10,
                    "trigger_ms": 20, "entry_ms": 30, "entry_model": "A_next_open",
                    "cost_scenario": "1.0x", "r_net": 0.2,
                })

            result = build_artifact(report_path, trades_path, output_path)
            saved = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(result["source_run_id"], "run-123")
            self.assertEqual(saved["run_metadata"]["period"]["start_utc_ms"], 1)
            self.assertEqual(saved["run_metadata"]["period"]["end_utc_ms"], 100)
            self.assertTrue(saved["run_metadata"]["status"]["selection_eligible"])
            self.assertFalse(saved["run_metadata"]["status"]["strategy_approved"])
            self.assertFalse(saved["run_metadata"]["status"]["live_trading_enabled"])
            self.assertEqual(saved["trade_count"], 1)

    def test_refuses_unknown_source_commit(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            report_path = root / "report.json"
            trades_path = root / "trades.csv"
            report_path.write_text(json.dumps({
                "run_id": "run-123", "source_commit_sha": "unknown",
                "study_start_ms": 1, "study_end_ms": 100,
            }), encoding="utf-8")
            trades_path.write_text("symbol,side,ob_available_ms,trigger_ms,entry_ms\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "source commit SHA"):
                build_artifact(report_path, trades_path, root / "out.json")

    def test_research_workflows_pass_all_v5_cli_arguments_on_one_shell_line(self):
        root = Path(__file__).resolve().parents[1]
        workflows = (
            root / ".github/workflows/xt-htf1h-smc15m.yml",
            root / ".github/workflows/xt-smc-ablation-matrix.yml",
        )
        for workflow in workflows:
            lines = workflow.read_text(encoding="utf-8").splitlines()
            commands = [line.strip() for line in lines if "python v5_report_adapter_cli.py" in line]
            self.assertEqual(len(commands), 1, str(workflow))
            command = commands[0]
            for argument in ("--report", "--trades", "--out"):
                self.assertIn(argument, command, str(workflow))
            self.assertNotIn("\\\\", command, str(workflow))


if __name__ == "__main__":
    unittest.main()
