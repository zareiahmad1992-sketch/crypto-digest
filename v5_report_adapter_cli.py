"""Build a normalized V5 audit artifact from a completed V4 JSON/CSV export.

This command is offline and read-only: it does not fetch market data, rerun a
strategy, access Holdout, or submit exchange orders.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from v5_report_adapter import adapt_v4_report


def build_artifact(
    report_path: str | Path,
    trades_path: str | Path,
    output_path: str | Path,
    *,
    start_ms: int | None = None,
    end_ms: int | None = None,
    commit_sha: str | None = None,
) -> dict:
    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    with Path(trades_path).open("r", newline="", encoding="utf-8") as handle:
        trades = list(csv.DictReader(handle))

    resolved_start = start_ms if start_ms is not None else report.get("study_start_ms")
    resolved_end = end_ms if end_ms is not None else report.get("study_end_ms")
    resolved_commit = commit_sha or report.get("source_commit_sha")
    if resolved_start is None or resolved_end is None:
        raise ValueError("exact study_start_ms/study_end_ms are required in report or CLI")
    if not resolved_commit or str(resolved_commit).strip().lower() in {"unknown", "none"}:
        raise ValueError("source commit SHA is required; refusing to invent provenance")

    run_id = str(report.get("run_id") or report.get("generated_at_utc") or "").strip()
    if not run_id:
        raise ValueError("report is missing run_id/generated_at_utc")
    config = report.get("experiment_configuration", {})
    variant = str(report.get("diagnostic_version") or "unspecified")
    artifact = adapt_v4_report(
        report,
        trades,
        experiment_id=f"v4-{run_id}-{variant}",
        experiment_type="v4_controlled_research",
        variant=variant,
        commit_sha=str(resolved_commit),
        start_ms=int(resolved_start),
        end_ms=int(resolved_end),
    )
    artifact["source_files"] = {
        "report": str(report_path),
        "trades": str(trades_path),
    }
    artifact["source_run_id"] = run_id
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(
        json.dumps(artifact, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return artifact


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True, help="V4 research JSON report")
    parser.add_argument("--trades", required=True, help="matching V4 trade CSV")
    parser.add_argument("--out", default="reports/v5_research_artifact.json")
    parser.add_argument("--start-ms", type=int, help="exact start timestamp override")
    parser.add_argument("--end-ms", type=int, help="exact end timestamp override")
    parser.add_argument("--commit-sha", help="exact source commit override")
    args = parser.parse_args()
    artifact = build_artifact(
        args.report, args.trades, args.out,
        start_ms=args.start_ms, end_ms=args.end_ms, commit_sha=args.commit_sha,
    )
    print(json.dumps({
        "output": args.out,
        "source_run_id": artifact["source_run_id"],
        "trade_count": artifact["trade_count"],
        "acceptance_gate_passed": artifact["acceptance_gate"]["passed"],
        "selection_eligible": artifact["run_metadata"]["status"]["selection_eligible"],
        "selection_blockers": artifact["selection_blockers"],
        "acceptance_gate_by_cost": artifact["acceptance_gate"]["by_cost"],
        "funding_coverage": artifact["run_metadata"]["funding"],
        "strategy_approved": artifact["run_metadata"]["status"]["strategy_approved"],
        "live_trading_enabled": artifact["run_metadata"]["status"]["live_trading_enabled"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
