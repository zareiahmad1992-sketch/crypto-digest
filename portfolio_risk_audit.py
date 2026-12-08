"""Read-only event-driven portfolio risk aggregation in normalized R units.

Input rows are per-position snapshots emitted by an independent candle replay.
Each row contains cumulative position values at a timestamp; this module never
fetches market data, infers account sizing, or submits orders.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Iterable, Mapping

_REQUIRED = (
    "timestamp_ms", "setup_id", "realized_r", "unrealized_r",
    "fee_cost_r", "slippage_cost_r", "funding_cost_r",
    "open_risk_r", "is_open",
)
_NUMERIC = (
    "realized_r", "unrealized_r", "fee_cost_r",
    "slippage_cost_r", "funding_cost_r", "open_risk_r",
)


def _number(row: Mapping, key: str) -> float:
    try:
        value = float(row[key])
    except (TypeError, ValueError, KeyError) as exc:
        raise ValueError(f"{key} must be a finite number") from exc
    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError(f"{key} must be a finite number")
    return value


def aggregate_portfolio_snapshots(rows: Iterable[Mapping]) -> dict:
    """Aggregate cumulative per-position snapshots into a portfolio R curve.

    One row per setup_id/timestamp_ms is required. Costs are positive debits;
    funding_cost_r may be negative for a net funding receipt. realized_r is
    cumulative gross realized PnL, and unrealized_r marks only the remaining
    open quantity. A terminal is_open=False row must have zero unrealized and
    zero open risk. Positions remain in the portfolio ledger after closure.
    """
    by_time = defaultdict(list)
    seen = set()
    for raw in rows:
        row = dict(raw)
        missing = [key for key in _REQUIRED if key not in row]
        if missing:
            raise ValueError(f"snapshot missing fields: {', '.join(missing)}")
        setup_id = str(row["setup_id"]).strip()
        if not setup_id:
            raise ValueError("setup_id must be non-empty")
        timestamp = int(row["timestamp_ms"])
        identity = (setup_id, timestamp)
        if identity in seen:
            raise ValueError(f"duplicate snapshot for {setup_id} at {timestamp}")
        seen.add(identity)
        row["setup_id"] = setup_id
        row["timestamp_ms"] = timestamp
        for key in _NUMERIC:
            row[key] = _number(row, key)
        if row["open_risk_r"] < 0:
            raise ValueError("open_risk_r cannot be negative")
        if not isinstance(row["is_open"], bool):
            raise ValueError("is_open must be a boolean")
        if not row["is_open"] and (abs(row["unrealized_r"]) > 1e-12 or row["open_risk_r"] > 1e-12):
            raise ValueError("closed position must have zero unrealized_r and open_risk_r")
        by_time[timestamp].append(row)

    latest = {}
    curve = []
    peak_equity = 0.0
    max_drawdown = 0.0
    max_concurrent = 0
    peak_open_risk = 0.0

    for timestamp in sorted(by_time):
        for row in by_time[timestamp]:
            latest[row["setup_id"]] = row
        positions = list(latest.values())
        open_positions = [p for p in positions if p["is_open"]]
        realized_net = sum(
            p["realized_r"] - p["fee_cost_r"] - p["slippage_cost_r"] - p["funding_cost_r"]
            for p in positions
        )
        unrealized = sum(p["unrealized_r"] for p in open_positions)
        equity = realized_net + unrealized
        open_risk = sum(p["open_risk_r"] for p in open_positions)
        peak_equity = max(peak_equity, equity)
        drawdown = peak_equity - equity
        max_drawdown = max(max_drawdown, drawdown)
        max_concurrent = max(max_concurrent, len(open_positions))
        peak_open_risk = max(peak_open_risk, open_risk)
        curve.append({
            "timestamp_ms": timestamp,
            "open_positions": len(open_positions),
            "realized_net_r": realized_net,
            "unrealized_r": unrealized,
            "portfolio_equity_r": equity,
            "open_risk_r": open_risk,
            "peak_equity_r": peak_equity,
            "drawdown_r": drawdown,
        })

    return {
        "unit": "R",
        "sizing_assumption": "Each position is expressed in its own initial-risk R unit; this is not a dollar-equity curve.",
        "snapshot_count": sum(len(items) for items in by_time.values()),
        "setup_count": len(latest),
        "max_concurrent_positions": max_concurrent,
        "peak_open_risk_r": peak_open_risk,
        "max_floating_drawdown_r": max_drawdown,
        "final_equity_r": curve[-1]["portfolio_equity_r"] if curve else 0.0,
        "curve": curve,
    }
