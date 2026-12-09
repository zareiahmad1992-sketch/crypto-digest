"""Auditable v5 research metadata, stable setup identity and portfolio-risk primitives.
Side-effect free: no market-data fetches, orders, or changes to the frozen v4 engine.
"""
from __future__ import annotations
import hashlib
import json
import math
from typing import Iterable, Mapping

SETUP_ID_FIELDS = ("symbol", "side", "h1_ob_confirmation_time", "m15_bos_confirmation_time", "entry_time")

def _canonical(value):
    if isinstance(value, dict):
        return {str(k): _canonical(value[k]) for k in sorted(value)}
    if isinstance(value, (list, tuple)):
        return [_canonical(v) for v in value]
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError("non-finite config values are not hashable")
        return float(format(value, ".15g"))
    if value is None or isinstance(value, (str, int, bool)):
        return value
    raise TypeError(f"unsupported config value: {type(value).__name__}")

def config_hash(config: Mapping) -> str:
    payload = json.dumps(_canonical(dict(config)), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()

def make_setup_id(setup: Mapping) -> str:
    missing = [key for key in SETUP_ID_FIELDS if key not in setup]
    if missing:
        raise ValueError(f"setup identity missing fields: {', '.join(missing)}")
    identity = {
        "symbol": str(setup["symbol"]).strip().lower(),
        "side": str(setup["side"]).strip().upper(),
        "h1_ob_confirmation_time": int(setup["h1_ob_confirmation_time"]),
        "m15_bos_confirmation_time": int(setup["m15_bos_confirmation_time"]),
        "entry_time": int(setup["entry_time"]),
    }
    if identity["side"] not in {"LONG", "SHORT"}:
        raise ValueError("side must be LONG or SHORT")
    raw = json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()

def compare_stop_acceptance(sr_rows: Iterable[Mapping], ob_rows: Iterable[Mapping]) -> dict:
    def index(rows, label):
        result = {}
        for row in rows:
            setup_id = str(row.get("setup_id") or "")
            if not setup_id:
                raise ValueError(f"{label} row missing setup_id")
            if setup_id in result:
                raise ValueError(f"duplicate {label} setup_id: {setup_id}")
            result[setup_id] = dict(row)
        return result
    sr, ob = index(sr_rows, "SR"), index(ob_rows, "OB")
    for label, indexed in (("SR", sr), ("OB", ob)):
        for setup_id, row in indexed.items():
            if "accepted" in row and not isinstance(row["accepted"], bool):
                raise ValueError(f"{label} accepted flag must be boolean: {setup_id}")
    sr_ids = {key for key, row in sr.items() if row.get("accepted", False) is True}
    ob_ids = {key for key, row in ob.items() if row.get("accepted", False) is True}
    common, sr_only, ob_only = sorted(sr_ids & ob_ids), sorted(sr_ids - ob_ids), sorted(ob_ids - sr_ids)
    return {
        "definition": "intersection of setups accepted by all version-specific entry, stop-distance and 1.5x net TP1 RR gates",
        "sr_accepted_count": len(sr_ids), "ob_accepted_count": len(ob_ids),
        "common_setup_ids": common, "sr_only_setup_ids": sr_only, "ob_only_setup_ids": ob_only,
        "common_count": len(common), "sr_only_count": len(sr_only), "ob_only_count": len(ob_only),
        "common_pairs": [{"setup_id": key, "sr": sr[key], "ob": ob[key]} for key in common],
    }

def _pnl(entry, price, side, quantity, multiplier=1.0, contract_type="linear"):
    sign = 1.0 if str(side).upper() == "LONG" else -1.0
    qty, mult, entry, price = float(quantity), float(multiplier), float(entry), float(price)
    if entry <= 0 or price <= 0 or qty < 0 or mult <= 0:
        raise ValueError("prices/multiplier must be positive and quantity non-negative")
    kind = str(contract_type).lower()
    if kind == "linear":
        return sign * qty * mult * (price - entry)
    if kind == "inverse":
        return sign * qty * mult * (1.0 / entry - 1.0 / price)
    raise ValueError("contract_type must be linear or inverse")

def portfolio_snapshot(timestamp_ms: int, positions: Iterable[Mapping], realized_pnl: float = 0.0,
                       fees_paid: float = 0.0, funding_net_cost: float = 0.0,
                       initial_capital: float | None = None) -> dict:
    unrealized = risk_to_stop = gross_exposure = long_exposure = short_exposure = 0.0
    normalized = []
    for pos in positions:
        required = ("entry", "mark_price", "stop_price", "side", "quantity")
        missing = [key for key in required if key not in pos]
        if missing:
            raise ValueError(f"position missing fields: {', '.join(missing)}")
        side = str(pos["side"]).upper()
        if side not in {"LONG", "SHORT"}:
            raise ValueError("side must be LONG or SHORT")
        multiplier, contract_type = float(pos.get("contract_multiplier", 1.0)), pos.get("contract_type", "linear")
        mark_pnl = _pnl(pos["entry"], pos["mark_price"], side, pos["quantity"], multiplier, contract_type)
        stop_pnl = _pnl(pos["entry"], pos["stop_price"], side, pos["quantity"], multiplier, contract_type)
        exit_cost = max(0.0, float(pos.get("estimated_exit_cost", 0.0)))
        # Inverse contracts use fixed quote-currency face value per contract;
        # linear contracts use mark-price notional.
        if str(contract_type).lower() == "inverse":
            mark_notional = abs(float(pos["quantity"]) * multiplier)
        else:
            mark_notional = abs(float(pos["mark_price"]) * float(pos["quantity"]) * multiplier)
        unrealized += mark_pnl
        stop_risk = max(0.0, -stop_pnl) + exit_cost
        risk_to_stop += stop_risk
        gross_exposure += mark_notional
        if side == "LONG": long_exposure += mark_notional
        else: short_exposure += mark_notional
        normalized.append({"symbol": pos.get("symbol"), "side": side, "unrealized_pnl": mark_pnl,
                           "stop_pnl": stop_pnl, "risk_to_stop": stop_risk, "mark_notional": mark_notional})
    equity, risk_pct = None, None
    if initial_capital is not None:
        equity = float(initial_capital) + float(realized_pnl) + unrealized - float(fees_paid) - float(funding_net_cost)
        if equity > 0: risk_pct = 100.0 * risk_to_stop / equity
    return {
        "timestamp_ms": int(timestamp_ms), "open_positions": len(normalized),
        "realized_pnl": float(realized_pnl), "unrealized_pnl": unrealized,
        "fees_paid": float(fees_paid), "funding_net_cost": float(funding_net_cost),
        "equity": equity, "risk_to_stop": risk_to_stop, "risk_to_stop_pct_equity": risk_pct,
        "gross_exposure": gross_exposure, "long_exposure": long_exposure, "short_exposure": short_exposure,
        "net_directional_exposure": long_exposure - short_exposure, "positions": normalized,
    }

def add_equity_drawdown(snapshots: Iterable[Mapping]) -> list[dict]:
    rows = [dict(row) for row in snapshots]
    rows.sort(key=lambda row: int(row["timestamp_ms"]))
    peak = None
    for row in rows:
        equity = row.get("equity")
        if equity is None:
            row.update({"peak_equity": None, "drawdown": None, "drawdown_pct": None})
            continue
        equity = float(equity)
        peak = equity if peak is None else max(peak, equity)
        dd = peak - equity
        row["peak_equity"], row["drawdown"] = peak, dd
        row["drawdown_pct"] = 100.0 * dd / peak if peak > 0 else None
    return rows

def evaluate_acceptance_gate(results_by_cost: Mapping, *, costs=("1.0x", "1.5x"),
                            min_trades: int = 30, min_expectancy_r: float = 0.0,
                            min_profit_factor: float = 1.2) -> dict:
    """Fail-closed OOS gate; every required cost scenario must independently pass."""
    if not isinstance(min_trades, int) or isinstance(min_trades, bool) or min_trades < 1:
        raise ValueError("min_trades must be a positive integer")
    if not costs or len(set(costs)) != len(costs):
        raise ValueError("cost scenarios must be non-empty and unique")
    checks = {}
    for cost in costs:
        metrics = results_by_cost.get(cost) if isinstance(results_by_cost, Mapping) else None
        reasons = []
        if not isinstance(metrics, Mapping):
            reasons.append("missing_cost_scenario")
            metrics = {}
        n = metrics.get("n")
        expectancy_value = metrics.get("expectancy_r")
        pf_value = metrics.get("profit_factor")
        parsed_expectancy = parsed_pf = None
        if not isinstance(n, int) or isinstance(n, bool) or n < min_trades:
            reasons.append("insufficient_oos_trades")
        try:
            parsed_expectancy = float(expectancy_value)
            if not math.isfinite(parsed_expectancy) or parsed_expectancy <= min_expectancy_r:
                reasons.append("non_positive_or_below_threshold_expectancy")
        except (TypeError, ValueError):
            reasons.append("invalid_expectancy")
        try:
            parsed_pf = float(pf_value)
            if not math.isfinite(parsed_pf) or parsed_pf < min_profit_factor:
                reasons.append("profit_factor_below_threshold")
        except (TypeError, ValueError):
            reasons.append("invalid_profit_factor")
        checks[str(cost)] = {"passed": not reasons, "reasons": reasons,
                             "n": n, "expectancy_r": parsed_expectancy,
                             "profit_factor": parsed_pf}
    return {"passed": all(item["passed"] for item in checks.values()),
            "thresholds": {"min_oos_trades": min_trades,
                           "min_expectancy_r_exclusive": min_expectancy_r,
                           "min_profit_factor": min_profit_factor},
            "required_cost_scenarios": list(costs), "by_cost": checks}


def build_run_metadata(*, experiment_id: str, experiment_type: str, variant: str, commit_sha: str,
                       effective_config: Mapping, symbols: Iterable[str], start_ms: int, end_ms: int,
                       split_ms: int, funding_by_symbol: Mapping | None = None,
                       holdout_accessed: bool = False) -> dict:
    symbols = sorted({str(s).strip().lower() for s in symbols})
    if not experiment_id or not experiment_type or not variant or not commit_sha:
        raise ValueError("experiment identity and source commit must be non-empty")
    if not symbols or any(not symbol for symbol in symbols):
        raise ValueError("at least one non-empty symbol is required")
    start_ms, end_ms, split_ms = int(start_ms), int(end_ms), int(split_ms)
    if end_ms <= start_ms or not start_ms <= split_ms <= end_ms:
        raise ValueError("period must satisfy start_ms <= split_ms <= end_ms and end_ms > start_ms")
    funding_by_symbol = dict(funding_by_symbol or {})
    complete = sorted(s for s in symbols if funding_by_symbol.get(s, {}).get("coverage_complete") is True)
    return {
        "schema_version": "v5.1",
        "experiment": {"suite": "v5", "experiment_id": experiment_id, "experiment_type": experiment_type,
                       "variant": variant, "baseline_run_id": "47907842149",
                       "baseline_commit": "498ac840693eb047f636928df2b58139e53937ae"},
        "source": {"commit_sha": commit_sha, "config_hash": config_hash(effective_config),
                   "effective_config": _canonical(dict(effective_config))},
        "universe": {"symbols": symbols, "symbol_count": len(symbols), "selection_frozen": True},
        "period": {"start_utc_ms": int(start_ms), "end_utc_ms": int(end_ms), "split_timestamp_ms": int(split_ms),
                   "train_ratio": 0.60, "oos_ratio": 0.40, "holdout_accessed": bool(holdout_accessed)},
        "funding": {"coverage_by_symbol": {s: funding_by_symbol.get(s, {}).get("coverage_complete") is True for s in symbols},
                    "complete_symbol_count": len(complete), "incomplete_symbol_count": len(symbols)-len(complete),
                    "complete_symbols": complete, "reserve_fallback_enabled": True},
        "status": {"backtest_completed": False, "artifact_validated": False, "strategy_approved": False,
                   "selection_eligible": False, "live_trading_enabled": False, "automation_enabled": False},
    }
