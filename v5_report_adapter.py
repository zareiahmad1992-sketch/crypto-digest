"""Pure adapter from the frozen V4 research report into auditable V5 artifacts.

This module does not fetch data, run strategies, access Holdout, or place orders.
It normalizes stable setup identities and applies the V5 fail-closed OOS gate.
"""
from __future__ import annotations

from typing import Iterable, Mapping

from htf1h_ob_ichimoku_fib import COHORT_15
from v5_audit import build_run_metadata, evaluate_acceptance_gate, make_setup_id

COST_LABELS = ("1.0x", "1.5x")


def adapt_v4_report(
    report: Mapping,
    trades: Iterable[Mapping],
    *,
    experiment_id: str,
    experiment_type: str,
    variant: str,
    commit_sha: str,
    start_ms: int,
    end_ms: int,
) -> dict:
    """Validate and normalize one completed V4 run as a V5 audit artifact.

    The V4 report must be supplied with its matching trade rows. The caller
    supplies the exact UTC start/end used for the run; no dates are inferred.
    """
    if not isinstance(report, Mapping):
        raise TypeError("report must be a mapping")
    if list(report.get("frozen_cohort", ())) != list(COHORT_15):
        raise ValueError("report does not match the frozen 15-symbol cohort")
    split = report.get("split")
    if not isinstance(split, Mapping) or split.get("holdout_accessed") is not False:
        raise ValueError("report must explicitly confirm Holdout was not accessed")
    split_ms = split.get("split_timestamp_ms")
    if split_ms is None:
        raise ValueError("report is missing split_timestamp_ms")

    portfolio = report.get("portfolio_summary")
    if not isinstance(portfolio, Mapping):
        raise ValueError("report is missing portfolio_summary")
    metrics_by_cost = {}
    for cost in COST_LABELS:
        scenario = portfolio.get(cost)
        metrics = scenario.get("oos_corr_capped") if isinstance(scenario, Mapping) else None
        if not isinstance(metrics, Mapping):
            metrics_by_cost[cost] = None
        else:
            metrics_by_cost[cost] = {
                "n": metrics.get("n"),
                "expectancy_r": metrics.get("expectancy_r"),
                "profit_factor": metrics.get("profit_factor"),
            }
    gate = evaluate_acceptance_gate(metrics_by_cost)

    funding_section = report.get("funding_coverage_summary")
    funding = funding_section.get("per_symbol", {}) if isinstance(funding_section, Mapping) else {}
    funding_by_symbol = {
        symbol: {"coverage_complete": (
            isinstance(funding.get(symbol), Mapping)
            and funding[symbol].get("coverage_complete") is True
        )}
        for symbol in COHORT_15
    }
    complete_funding = all(
        item["coverage_complete"] for item in funding_by_symbol.values()
    )
    metadata = build_run_metadata(
        experiment_id=experiment_id,
        experiment_type=experiment_type,
        variant=variant,
        commit_sha=commit_sha,
        effective_config=report.get("experiment_configuration", {}),
        symbols=COHORT_15,
        start_ms=start_ms,
        end_ms=end_ms,
        split_ms=int(split_ms),
        funding_by_symbol=funding_by_symbol,
        holdout_accessed=False,
    )
    selection_blockers = []
    if not gate["passed"]:
        selection_blockers.append("oos_acceptance_gate_failed")
    if not complete_funding:
        selection_blockers.append("historical_funding_coverage_incomplete")
    metadata["status"].update({
        "backtest_completed": True,
        "artifact_validated": True,
        "selection_eligible": not selection_blockers,
        # Passing research thresholds is not strategy approval.
        "strategy_approved": False,
        "live_trading_enabled": False,
        "automation_enabled": False,
    })

    normalized_trades = []
    seen = set()
    for index, source in enumerate(trades):
        if not isinstance(source, Mapping):
            raise TypeError(f"trade row {index} must be a mapping")
        required = ("symbol", "side", "ob_available_ms", "trigger_ms", "entry_ms")
        missing = [key for key in required if source.get(key) in (None, "")]
        if missing:
            raise ValueError(f"trade row {index} missing identity fields: {', '.join(missing)}")
        identity = {
            "symbol": source["symbol"],
            "side": source["side"],
            "h1_ob_confirmation_time": source["ob_available_ms"],
            "m15_bos_confirmation_time": source["trigger_ms"],
            "entry_time": source["entry_ms"],
        }
        row = dict(source)
        row["v5_setup_id"] = make_setup_id(identity)
        # Cost copies and execution models are distinct audit rows; exact
        # duplicates within the same scenario/model are rejected.
        duplicate_key = (
            str(row.get("cost_scenario", "")),
            str(row.get("entry_model", "")),
            row["v5_setup_id"],
        )
        if duplicate_key in seen:
            raise ValueError(f"duplicate trade identity in same scenario/model: {duplicate_key}")
        seen.add(duplicate_key)
        normalized_trades.append(row)

    return {
        "schema_version": "v5.1-adapter",
        "run_metadata": metadata,
        "acceptance_gate": gate,
        "selection_blockers": selection_blockers,
        "metrics_by_cost": metrics_by_cost,
        "trade_count": len(normalized_trades),
        "trades": normalized_trades,
        "limitations": [
            "This adapter validates supplied report/trade data; it does not rerun the strategy.",
            "V4 OHLC-based results do not certify historical XT Mark Price or intrabar tick ordering.",
            "Incomplete historical funding remains explicitly flagged; reserve fallback is not complete funding history.",
            "A passing acceptance gate does not approve a strategy or enable live trading.",
        ],
    }
