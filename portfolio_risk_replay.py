"""Replay selected OOS SMC trades from immutable run/funding ZIP artifacts.

Read-only mirror of strategy_experiments.simulate_custom for the fixed
A_next_open OOS portfolio. Outputs R-normalized, 15m OHLC bar-based equity.
"""
from __future__ import annotations
import argparse, csv, hashlib, io, json, zipfile
from datetime import datetime
from pathlib import Path
from portfolio_risk_audit import aggregate_portfolio_snapshots

IV_MS = 900_000
MAX_HOLD_MS = 48 * 3_600_000
TOL = 1e-8


def _rows(raw):
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))


def _ms(value):
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000)


def load_funding_archive(path):
    by_symbol = {}
    with zipfile.ZipFile(path) as z:
        pages = [n for n in z.namelist() if n.endswith("_raw.json")]
        if not pages:
            raise ValueError("funding archive has no raw API pages")
        for name in pages:
            payload = json.loads(z.read(name))
            if payload.get("returnCode") != 0:
                raise ValueError(f"non-success XT funding page: {name}")
            for item in payload.get("result", {}).get("items", []):
                symbol, ts = str(item["symbol"]).lower(), int(item["createdTime"])
                record = {"time": ts, "funding_rate": float(item["fundingRate"]),
                          "collection_internal": int(item.get("collectionInternal", 0) or 0)}
                bucket = by_symbol.setdefault(symbol, {})
                if ts in bucket:
                    raise ValueError(f"duplicate funding timestamp: {symbol} {ts}")
                bucket[ts] = record
    return {s: sorted(v.values(), key=lambda x: x["time"]) for s, v in by_symbol.items()}


def _load_trade_candles(archive, setup_id):
    manifests = []
    for name in archive.namelist():
        if name.endswith("_snapshot_manifest.json"):
            manifest = json.loads(archive.read(name))
            if manifest.get("setup_id") == setup_id:
                manifests.append(manifest)
    if len(manifests) != 1:
        raise ValueError(f"expected one snapshot manifest for {setup_id}; found {len(manifests)}")
    manifest = manifests[0]
    meta = manifest.get("timeframes", {}).get("15m", {})
    expected = meta.get("sha256")
    snapshot_id = manifest.get("snapshot_id", "")
    files = [n for n in archive.namelist()
             if n.endswith("_15m_snapshot.csv") and snapshot_id in n]
    if len(files) != 1:
        raise ValueError(f"expected one 15m snapshot for {setup_id}; found {len(files)}")
    raw = archive.read(files[0])
    if expected and hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError(f"15m snapshot SHA-256 mismatch for {setup_id}")
    candles = [{
        "time": _ms(r["open_ts_utc"]), "close_time": _ms(r["close_ts_utc"]),
        "open": float(r["open"]), "high": float(r["high"]),
        "low": float(r["low"]), "close": float(r["close"]),
    } for r in _rows(raw)]
    candles.sort(key=lambda x: x["time"])
    for a, b in zip(candles, candles[1:]):
        if b["time"] - a["time"] != IV_MS:
            raise ValueError(f"15m snapshot gap for {setup_id} at {b['time']}")
    return candles, manifest


def replay_trade_snapshots(trade, candles, funding_records):
    """Emit cumulative position snapshots and reconcile all terminal R/costs."""
    sid, side = str(trade["setup_id"]), str(trade["side"]).upper()
    sign = 1.0 if side == "LONG" else -1.0 if side == "SHORT" else 0.0
    if not sign:
        raise ValueError(f"invalid side for {sid}")
    entry_ms, close_ms = int(trade["entry_ms"]), int(trade["close_ms"])
    entry, stop = float(trade["entry"]), float(trade["initial_stop_price"])
    distance = entry - stop if side == "LONG" else stop - entry
    if distance <= 0:
        raise ValueError(f"invalid stop distance for {sid}")
    reason = str(trade["exit_reason"])
    candles = [c for c in candles if entry_ms <= c["time"] < close_ms] if reason == "TIME_EXIT" else [
        c for c in candles if entry_ms <= c["time"] <= close_ms]
    if not candles or candles[0]["time"] != entry_ms:
        raise ValueError(f"entry/exit candle coverage missing for {sid}")

    targets = [float(trade[k]) for k in ("fib_tp1", "fib_tp2", "fib_tp3")]
    first_fraction = float(trade["tp1_fraction"])
    fractions = [first_fraction, (1-first_fraction)/2, (1-first_fraction)/2]
    fee, slip = float(trade["fee_cost_r"]), float(trade["slippage_cost_r"])
    multiplier, expected_funding = float(trade["cost_multiplier"]), float(trade["funding_cost_r"])
    # simulate_custom's BE stop is entry + sign * fee_rate_total * entry.
    be_offset = (fee + slip) * distance / 2
    remaining, stage, realized, funding_cost = 1.0, 0, 0.0, 0.0
    funding = sorted(funding_records, key=lambda x: int(x["time"]))
    fi, closed, snapshots = 0, False, []

    def emit(ts, mark, opened):
        unreal = remaining * sign * (mark-entry) / distance if opened else 0.0
        risk = remaining * max(0.0, -sign*(stop-entry)/distance) if opened else 0.0
        snapshots.append({
            "timestamp_ms": int(ts), "setup_id": sid, "realized_r": realized,
            "unrealized_r": unreal, "fee_cost_r": fee, "slippage_cost_r": slip,
            "funding_cost_r": funding_cost, "open_risk_r": risk, "is_open": bool(opened),
        })

    emit(entry_ms, entry, True)
    for c in candles:
        while fi < len(funding) and int(funding[fi]["time"]) <= c["time"]:
            event = funding[fi]
            et = int(event["time"])
            if entry_ms < et <= entry_ms + MAX_HOLD_MS:
                funding_cost += sign * float(event["funding_rate"]) * c["open"] * remaining / distance * multiplier
                # +1ms resolves the tie with the preceding candle-close event.
                emit(et + 1, c["open"], not closed)
            fi += 1
        if closed:
            break
        lo, hi = c["low"], c["high"]
        stop_hit = lo <= stop if side == "LONG" else hi >= stop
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
                    realized += remaining * sign * (stop-entry) / distance
                    remaining, closed = 0.0, True
                    break
        emit(c["close_time"], c["close"], not closed)
        if closed:
            break

    if not closed:
        last = candles[-1]
        realized += remaining * sign * (last["close"]-entry) / distance
        remaining, closed = 0.0, True
        snapshots[-1].update({"realized_r": realized, "unrealized_r": 0.0,
                              "open_risk_r": 0.0, "is_open": False})

    checks = {
        "r_gross_abs_diff": abs(realized-float(trade["r_gross"])),
        "funding_cost_abs_diff": abs(funding_cost-expected_funding),
        "fee_cost_abs_diff": abs(fee-float(trade["fee_cost_r"])),
        "slippage_cost_abs_diff": abs(slip-float(trade["slippage_cost_r"])),
        "snapshot_count": len(snapshots),
    }
    if any(checks[k] > TOL for k in (
        "r_gross_abs_diff", "funding_cost_abs_diff", "fee_cost_abs_diff", "slippage_cost_abs_diff"
    )):
        raise ValueError(f"terminal replay mismatch for {sid}: {checks}")
    return snapshots, checks


def replay_artifact(run_zip, funding_zip, cost_scenario="1.0x"):
    funding = load_funding_archive(funding_zip)
    snapshots, checks = [], []
    with zipfile.ZipFile(run_zip) as z:
        reports = [n for n in z.namelist() if n.endswith(".json") and
                   ("htf1h_smc15m_research" in n or "ablation/" in n)]
        csvs = [n for n in z.namelist() if n.endswith(".csv") and
                ("trades" in n or "ablation/" in n)]
        if len(reports) != 1 or len(csvs) != 1:
            raise ValueError("expected one report JSON and one trade CSV")
        report = json.loads(z.read(reports[0]))
        if report.get("split", {}).get("holdout_accessed") is not False:
            raise ValueError("Holdout status is not explicitly false")
        if not report.get("candle_snapshot", {}).get("enabled"):
            raise ValueError("candle snapshots are not enabled")
        selected = {(x["symbol"].lower(), x["side"].upper(), int(x["entry_ms"]))
                    for x in report.get("oos_trade_forensics_1x", [])}
        rows = _rows(z.read(csvs[0]))
        trades = [r for r in rows if r.get("entry_model") == "A_next_open"
                  and r.get("cost_scenario") == cost_scenario
                  and (r["symbol"].lower(), r["side"].upper(), int(r["entry_ms"])) in selected]
        if not selected or len(trades) != len(selected):
            raise ValueError(f"OOS selected trade count mismatch: {len(selected)} vs {len(trades)}")
        for trade in trades:
            candles, manifest = _load_trade_candles(z, trade["setup_id"])
            if not manifest.get("run_id"):
                raise ValueError(f"snapshot manifest missing run_id for {trade['setup_id']}")
            position_rows, result = replay_trade_snapshots(
                trade, candles, funding.get(trade["symbol"].lower(), [])
            )
            snapshots.extend(position_rows)
            checks.append({"setup_id": trade["setup_id"], **result})
    portfolio = aggregate_portfolio_snapshots(snapshots)
    return {
        "schema_version": "issue42_portfolio_risk_replay_v1",
        "cost_scenario": cost_scenario, "unit": "R", "bar_based_equity": True,
        "equity_method": "15m OHLC close marks plus XT funding settlements at the settlement candle open",
        "holdout_accessed": False, "live_trading_enabled": False,
        "trade_count": len(checks), "trade_terminal_checks_passed": True,
        "trade_checks": checks,
        "portfolio": {k: v for k, v in portfolio.items() if k != "curve"},
        "portfolio_curve": portfolio["curve"],
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run-artifact", required=True)
    p.add_argument("--funding-artifact", required=True)
    p.add_argument("--cost-scenario", choices=("1.0x", "1.5x"), default="1.0x")
    p.add_argument("--out", required=True)
    a = p.parse_args()
    result = replay_artifact(a.run_artifact, a.funding_artifact, a.cost_scenario)
    Path(a.out).write_text(json.dumps(result, indent=2, sort_keys=True)+"\n", encoding="utf-8")
    print(json.dumps({"trade_count": result["trade_count"],
                      "terminal_checks_passed": result["trade_terminal_checks_passed"],
                      "portfolio": result["portfolio"]}, indent=2))


if __name__ == "__main__":
    main()
