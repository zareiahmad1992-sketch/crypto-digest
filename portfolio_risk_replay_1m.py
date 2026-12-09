"""Read-only portfolio equity sensitivity using XT traded-price 1m OHLC.

This is a bar-close sensitivity, not historical XT Mark Price or tick-level proof.
Missing minute candles are preserved as gaps and never imputed.
"""
from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path

from portfolio_risk_audit import aggregate_portfolio_snapshots
from portfolio_risk_replay import load_funding_archive, MAX_HOLD_MS, TOL
from xt_1m_trade_path_audit import load_source, load_probe, replay_1m, MINUTE_MS, FIFTEEN_MS


def replay_trade_snapshots_1m(trade, candles, funding_records):
    sid, side = str(trade["setup_id"]), str(trade["side"]).upper()
    sign = 1.0 if side == "LONG" else -1.0 if side == "SHORT" else 0.0
    if not sign:
        raise ValueError(f"invalid side for {sid}")
    entry_ms, close_ms = int(trade["entry_ms"]), int(trade["close_ms"])
    entry, stop = float(trade["entry"]), float(trade["initial_stop_price"])
    distance = entry - stop if side == "LONG" else stop - entry
    if distance <= 0:
        raise ValueError(f"invalid initial stop distance for {sid}")
    reason = str(trade["exit_reason"]).upper()
    end_exclusive = close_ms if reason == "TIME_EXIT" else close_ms + FIFTEEN_MS
    bars = [c for c in candles if entry_ms <= c["time"] < end_exclusive]
    if not bars or bars[0]["time"] != entry_ms:
        raise ValueError(f"missing entry minute for {sid}")

    targets = [float(trade[k]) for k in ("fib_tp1", "fib_tp2", "fib_tp3")]
    first_fraction = float(trade.get("tp1_fraction") or 0.5)
    fractions = [first_fraction, (1-first_fraction)/2, (1-first_fraction)/2]
    fee, slip = float(trade["fee_cost_r"]), float(trade["slippage_cost_r"])
    multiplier = float(trade.get("cost_multiplier") or 1.0)
    expected_funding = float(trade["funding_cost_r"])
    be_offset = (fee + slip) * distance / 2
    remaining, stage, realized, funding_cost = 1.0, 0, 0.0, 0.0
    funding = sorted(funding_records, key=lambda x: int(x["time"]))
    fi, closed, snapshots = 0, False, []
    exit_minute_ms = None
    conflicts = []

    def emit(ts, mark, opened):
        unreal = remaining * sign * (mark-entry) / distance if opened else 0.0
        open_risk = remaining * max(0.0, -sign*(stop-entry)/distance) if opened else 0.0
        snapshots.append({
            "timestamp_ms": int(ts), "setup_id": sid, "realized_r": realized,
            "unrealized_r": unreal, "fee_cost_r": fee, "slippage_cost_r": slip,
            "funding_cost_r": funding_cost, "open_risk_r": open_risk,
            "is_open": bool(opened),
        })

    emit(entry_ms, entry, True)
    for c in bars:
        # A settlement is priced only from the exact XT 1m candle opening at
        # that timestamp. If that minute is absent, fail rather than forward-fill.
        while fi < len(funding) and int(funding[fi]["time"]) <= c["time"]:
            event = funding[fi]
            et = int(event["time"])
            if entry_ms < et <= entry_ms + MAX_HOLD_MS and not closed:
                if et != c["time"]:
                    raise ValueError(f"missing exact 1m funding settlement candle for {sid} at {et}")
                funding_cost += sign * float(event["funding_rate"]) * c["open"] * remaining / distance * multiplier
                emit(et + 1, c["open"], True)
            fi += 1
        if closed:
            break

        lo, hi = c["low"], c["high"]
        stop_hit = lo <= stop if side == "LONG" else hi >= stop
        target_hits = [i for i in range(stage, 3) if
                       (hi >= targets[i] if side == "LONG" else lo <= targets[i])]
        if stop_hit and target_hits:
            conflicts.append({"timestamp_ms": c["time"], "event": "stop_and_target_same_minute",
                              "target_stages": target_hits})
        if stop_hit:
            fill = min(stop, c["open"]) if side == "LONG" else max(stop, c["open"])
            realized += remaining * sign * (fill-entry) / distance
            remaining, closed = 0.0, True
        else:
            while stage < 3:
                target = targets[stage]
                hit = hi >= target if side == "LONG" else lo <= target
                if not hit:
                    break
                fraction = min(fractions[stage], remaining)
                realized += fraction * sign * (target-entry) / distance
                remaining -= fraction
                stage += 1
                if stage == 1:
                    stop = entry + sign * be_offset
                if stage == 3 or remaining <= 1e-9:
                    remaining, closed = 0.0, True
                    break
                tightened_hit = lo <= stop if side == "LONG" else hi >= stop
                if tightened_hit and stage > 0:
                    if target_hits:
                        conflicts.append({"timestamp_ms": c["time"],
                                          "event": "target_and_post_tp1_stop_same_minute",
                                          "target_stages": target_hits})
                    realized += remaining * sign * (stop-entry) / distance
                    remaining, closed = 0.0, True
                    break
        emit(c["time"] + MINUTE_MS, c["close"], not closed)
        if closed:
            exit_minute_ms = c["time"]
            break

    if not closed:
        if reason != "TIME_EXIT":
            raise ValueError(f"source exit reason {reason} not reproduced for {sid}")
        last = bars[-1]
        realized += remaining * sign * (last["close"]-entry) / distance
        remaining, closed = 0.0, True
        exit_minute_ms = last["time"]
        snapshots[-1].update({"realized_r": realized, "unrealized_r": 0.0,
                              "open_risk_r": 0.0, "is_open": False})

    checks = {
        "gross_r_abs_diff": abs(realized-float(trade["r_gross"])),
        "funding_cost_abs_diff": abs(funding_cost-expected_funding),
        "fee_cost_abs_diff": abs(fee-float(trade["fee_cost_r"])),
        "slippage_cost_abs_diff": abs(slip-float(trade["slippage_cost_r"])),
        "snapshot_count": len(snapshots),
        "conflicts": conflicts,
        "missing_minutes": sorted(int(t) for t in trade.get("_missing_timestamps_ms", [])),
        "exit_minute_ms": exit_minute_ms,
    }
    if any(checks[k] > TOL for k in (
        "gross_r_abs_diff", "funding_cost_abs_diff", "fee_cost_abs_diff", "slippage_cost_abs_diff"
    )) or conflicts:
        raise ValueError(f"1m terminal reconciliation failed for {sid}: {checks}")
    return snapshots, checks


def replay_artifact_1m(run_zip, probe_zip, funding_zip, cost_scenario="1.0x"):
    funding = load_funding_archive(funding_zip)
    snapshots, checks = [], []
    with zipfile.ZipFile(run_zip) as source, zipfile.ZipFile(probe_zip) as probe:
        trades = load_source(source, cost_scenario=cost_scenario)
        windows = load_probe(probe)
        for trade in trades:
            sid = trade["setup_id"]
            if sid not in windows:
                raise ValueError(f"missing immutable XT 1m window for {sid}")
            item = windows[sid]
            trade["_missing_timestamps_ms"] = item["manifest"].get("missing_timestamps_ms", [])
            path_result = replay_1m(trade, item["candles"])
            if not path_result["passed"]:
                raise ValueError(f"1m trade-path replay failed for {sid}: {path_result}")
            rows, result = replay_trade_snapshots_1m(
                trade, item["candles"], funding.get(trade["symbol"].lower(), [])
            )
            result.update({"setup_id": sid, "path_replay_gross_r_abs_diff": path_result["gross_r_abs_diff"],
                           "path_replay_conflicts": path_result["same_minute_stop_target_conflicts"]})
            snapshots.extend(rows)
            checks.append(result)

    portfolio = aggregate_portfolio_snapshots(snapshots)
    missing = {x["setup_id"]: x["missing_minutes"] for x in checks if x["missing_minutes"]}
    return {
        "schema_version": "issue42_portfolio_risk_replay_1m_v1",
        "cost_scenario": cost_scenario,
        "unit": "R",
        "price_basis": "XT public traded-price 1m OHLC close marks; NOT historical XT Mark Price",
        "equity_method": "Observed 1m OHLC close marks; exact-minute XT funding settlement opens; no interpolation or missing-minute imputation",
        "tick_ordering_proven": False,
        "holdout_accessed": False,
        "live_trading_enabled": False,
        "trade_count": len(checks),
        "trade_terminal_checks_passed": True,
        "trade_checks": checks,
        "missing_minute_timestamps_by_setup": missing,
        "portfolio": {k: v for k, v in portfolio.items() if k != "curve"},
        "portfolio_curve": portfolio["curve"],
        "limitations": [
            "1m OHLC is traded-price data, not historical XT Mark Price.",
            "OHLC cannot establish tick ordering inside a one-minute candle.",
            "Missing minutes are not imputed; the last observed portfolio state is carried until the next event.",
            "Costs and funding are reconciled to the immutable source trade records.",
            "The small OOS sample cannot support risk-of-ruin inference.",
        ],
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run-artifact", required=True)
    p.add_argument("--probe-artifact", required=True)
    p.add_argument("--funding-artifact", required=True)
    p.add_argument("--cost-scenario", choices=("1.0x", "1.5x"), default="1.0x")
    p.add_argument("--out", required=True)
    a = p.parse_args()
    result = replay_artifact_1m(a.run_artifact, a.probe_artifact, a.funding_artifact, a.cost_scenario)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(result, indent=2, sort_keys=True)+"\n", encoding="utf-8")
    print(json.dumps({"trade_count": result["trade_count"],
                      "terminal_checks_passed": result["trade_terminal_checks_passed"],
                      "missing_minute_setups": len(result["missing_minute_timestamps_by_setup"]),
                      "portfolio": result["portfolio"]}, indent=2))


if __name__ == "__main__":
    main()
