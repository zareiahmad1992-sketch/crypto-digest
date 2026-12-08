"""Hypothetical OOS portfolio stress tests from immutable research artifacts.

Scenarios multiply observed fee/slippage/funding debits and optionally cap
concurrent positions. This is a read-only R-unit sensitivity analysis, not
strategy optimization or a claim about executable account sizing.
"""
from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path

from portfolio_risk_audit import aggregate_portfolio_snapshots
from portfolio_risk_replay import (
    _load_trade_candles,
    _rows,
    load_funding_archive,
    replay_trade_snapshots,
)


def apply_stress(rows, cost_multiplier=1.0, max_concurrent_positions=None):
    """Scale observed costs and optionally reject entries above a concurrency cap.

    Admission is chronological. Positions closing at timestamp T release their
    slot before entries at T. Ties are resolved by setup_id for reproducibility.
    """
    multiplier = float(cost_multiplier)
    if not multiplier > 0 or not multiplier < float("inf"):
        raise ValueError("cost_multiplier must be finite and positive")
    if max_concurrent_positions is not None:
        if isinstance(max_concurrent_positions, bool) or not isinstance(max_concurrent_positions, int):
            raise ValueError("max_concurrent_positions must be an integer")
        if max_concurrent_positions < 1:
            raise ValueError("max_concurrent_positions must be positive")

    grouped = {}
    for raw in rows:
        row = dict(raw)
        grouped.setdefault(str(row["setup_id"]), []).append(row)
    intervals = []
    for setup_id, items in grouped.items():
        items.sort(key=lambda x: int(x["timestamp_ms"]))
        intervals.append((int(items[0]["timestamp_ms"]),
                          int(items[-1]["timestamp_ms"]), setup_id))
    intervals.sort(key=lambda x: (x[0], x[2]))

    accepted, skipped, active = set(), [], []
    for start, end, setup_id in intervals:
        active = [(finish, sid) for finish, sid in active if finish > start]
        if max_concurrent_positions is None or len(active) < max_concurrent_positions:
            accepted.add(setup_id)
            active.append((end, setup_id))
        else:
            skipped.append(setup_id)

    stressed = []
    for raw in rows:
        if str(raw["setup_id"]) not in accepted:
            continue
        row = dict(raw)
        for key in ("fee_cost_r", "slippage_cost_r", "funding_cost_r"):
            row[key] = float(row[key]) * multiplier
        stressed.append(row)

    result = aggregate_portfolio_snapshots(stressed)
    return {
        "cost_multiplier": multiplier,
        "max_concurrent_positions_cap": max_concurrent_positions,
        "accepted_setups": sorted(accepted),
        "skipped_setups": sorted(skipped),
        "accepted_trade_count": len(accepted),
        "portfolio": {k: v for k, v in result.items() if k != "curve"},
        "portfolio_curve": result["curve"],
    }


def load_artifact_snapshots(run_zip, funding_zip):
    funding = load_funding_archive(funding_zip)
    snapshots, checks = [], []
    with zipfile.ZipFile(run_zip) as archive:
        reports = [n for n in archive.namelist() if n.endswith(".json") and
                   ("htf1h_smc15m_research" in n or "ablation/" in n)]
        csvs = [n for n in archive.namelist() if n.endswith(".csv") and
                ("trades" in n or "ablation/" in n)]
        if len(reports) != 1 or len(csvs) != 1:
            raise ValueError("expected one report JSON and one trade CSV")
        report = json.loads(archive.read(reports[0]))
        if report.get("split", {}).get("holdout_accessed") is not False:
            raise ValueError("Holdout status is not explicitly false")
        if not report.get("candle_snapshot", {}).get("enabled"):
            raise ValueError("candle snapshots are not enabled")
        selected = {(x["symbol"].lower(), x["side"].upper(), int(x["entry_ms"]))
                    for x in report.get("oos_trade_forensics_1x", [])}
        trades = [r for r in _rows(archive.read(csvs[0]))
                  if r.get("entry_model") == "A_next_open"
                  and r.get("cost_scenario") == "1.0x"
                  and (r["symbol"].lower(), r["side"].upper(), int(r["entry_ms"])) in selected]
        if not selected or len(trades) != len(selected):
            raise ValueError(f"OOS selected trade count mismatch: {len(trades)} vs {len(selected)}")
        for trade in trades:
            candles, manifest = _load_trade_candles(archive, trade["setup_id"])
            if not manifest.get("run_id"):
                raise ValueError(f"snapshot manifest missing run_id for {trade['setup_id']}")
            rows, check = replay_trade_snapshots(
                trade, candles, funding.get(trade["symbol"].lower(), [])
            )
            snapshots.extend(rows)
            checks.append({"setup_id": trade["setup_id"], **check})
    return snapshots, checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-artifact", required=True)
    parser.add_argument("--funding-artifact", required=True)
    parser.add_argument("--cost-multiplier", type=float, required=True)
    parser.add_argument("--max-concurrent", type=int, choices=(1, 2), default=None)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    rows, checks = load_artifact_snapshots(args.run_artifact, args.funding_artifact)
    result = apply_stress(rows, args.cost_multiplier, args.max_concurrent)
    result.update({
        "schema_version": "issue42_portfolio_stress_v1",
        "unit": "R",
        "bar_based_equity": True,
        "holdout_accessed": False,
        "live_trading_enabled": False,
        "source_trade_terminal_checks_passed": True,
        "source_trade_checks": checks,
        "method": "Observed immutable OOS trades; scale recorded costs; chronological entry admission; 15m OHLC close marks",
    })
    Path(args.out).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({k: result[k] for k in (
        "cost_multiplier", "max_concurrent_positions_cap", "accepted_trade_count",
        "skipped_setups", "portfolio"
    )}, indent=2))


if __name__ == "__main__":
    main()
