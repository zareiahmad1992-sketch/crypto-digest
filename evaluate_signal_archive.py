#!/usr/bin/env python3
"""Replay archived XT signal candidates against subsequent 15m candles.

This writes hypothetical outcomes into signal_archive.jsonl only. It never
writes trade_history.json and never places orders.
"""
import argparse
import json
import os
import time

import futures_alerts as fa

INTERVAL_MS = fa.INTERVAL_MS["15m"]


def _parse_rows(payload):
    if not isinstance(payload, dict) or payload.get("returnCode") != 0:
        return []
    rows = []
    for item in payload.get("result") or []:
        try:
            ts = int(item.get("t", 0))
            if ts < 10 ** 11:
                ts *= 1000
            rows.append({
                "time": ts,
                "open": float(item["o"]), "high": float(item["h"]),
                "low": float(item["l"]), "close": float(item["c"]),
                "volume": float(item.get("v", 0) or 0),
            })
        except (TypeError, ValueError, KeyError):
            continue
    return sorted({row["time"]: row for row in rows}.values(), key=lambda x: x["time"])


def fetch_range(symbol, start_ms, end_ms):
    cursor, rows = int(start_ms), {}
    # Stay within XT's documented 1,500-row maximum per request.
    for _ in range(100):
        if cursor >= end_ms:
            break
        window_end = min(end_ms, cursor + 1500 * INTERVAL_MS)
        payload = fa.http_get_json(
            f"{fa.XT_API_BASE}/future/market/v1/public/q/kline",
            {"symbol": symbol, "interval": "15m", "startTime": cursor,
             "endTime": window_end, "limit": 1500},
            retries=2, timeout=20,
        )
        batch = _parse_rows(payload)
        for row in batch:
            if cursor <= row["time"] < window_end:
                rows[row["time"]] = row
        cursor = window_end
    return [rows[k] for k in sorted(rows) if rows[k]["time"] + INTERVAL_MS <= end_ms]


def read_archive(path):
    records = []
    if not os.path.exists(path):
        return records
    with open(path, "r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            try:
                row = json.loads(line)
                if isinstance(row, dict) and row.get("archive_key"):
                    records.append(row)
            except json.JSONDecodeError:
                print(f"[WARN] malformed archive line {line_no}; skipped")
    return records


def replay(row, end_ms, fee_rate=None):
    if fee_rate is not None:
        fa.ROUNDTRIP_FEE = 2.0 * max(fa.TAKER_FEE, float(fee_rate))
    symbol = str(row.get("symbol") or "").lower()
    trigger = int(row.get("trigger_time") or 0)
    entry_ms = trigger + INTERVAL_MS
    if not symbol or trigger <= 0:
        return None
    candles = fetch_range(symbol, entry_ms, end_ms)
    if not candles:
        return None
    entry = float(row["entry"])
    sl = float(row["sl"])
    sizing = row.get("sizing") or {}
    pos = fa.normalize_position(symbol, {
        "id": "RESEARCH-" + str(row["archive_key"]),
        "side": str(row["side"]).upper(),
        "entry": entry, "sl": sl, "initial_sl": sl,
        "tp1": float(row["tp1"]), "tp2": float(row["tp2"]), "tp3": float(row["tp3"]),
        "risk_usd": float(sizing.get("risk_usd") or 1.0),
        "margin": float(sizing.get("required_margin") or 0),
        "leverage": int(sizing.get("safe_leverage") or 1),
        "open_ms": entry_ms, "last_check_ms": entry_ms,
        "open_time": fa.tehran_str(entry_ms), "last_price": entry,
        "remaining": 1.0, "realized_r": 0.0, "legs": [],
        "features": row.get("features") or {},
    })
    for candle in candles:
        if candle["time"] < entry_ms:
            continue
        fa.advance_position(pos, [candle])
        if pos.get("closed"):
            break
        if candle["time"] + INTERVAL_MS - entry_ms >= fa.MAX_HOLD_HOURS * 3600_000:
            fa.force_close(pos, candle["close"], "TIME_EXIT", candle["time"] + INTERVAL_MS)
            break
    if not pos.get("closed"):
        last = candles[-1]
        fa.force_close(pos, last["close"], "DATA_END", last["time"] + INTERVAL_MS)
        return {
            "status": "pending_data_end",
            "last_candle_ms": last["time"],
            "outcome": None,
        }
    return {
        "status": "replayed",
        "evaluated_at_ms": int(time.time() * 1000),
        "outcome": {
            "exit_reason": pos["exit_reason"],
            "exit_price": round(pos["exit_price"], 10),
            "close_ms": int(pos["close_ms"]),
            "r_gross": round(pos["realized_r"], 4),
            "fee_r": round(pos["fee_r"], 4),
            "r_net": round(pos["r_net"], 4),
            "pnl_usd_at_recorded_risk": round(pos["pnl_usd"], 4),
            "mfe_r": round(pos["mfe_r"], 4),
            "mae_r": round(pos["mae_r"], 4),
        },
    }


def outcome_metrics(rows):
    ordered = sorted(rows, key=lambda x: int(x["replay"]["outcome"]["close_ms"]))
    rs = [float(x["replay"]["outcome"]["r_net"]) for x in ordered]
    gains = sum(x for x in rs if x > 0)
    losses = -sum(x for x in rs if x < 0)
    equity = peak = drawdown = 0.0
    for value in rs:
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    return {
        "trades": len(rs),
        "wins": sum(x > 0 for x in rs),
        "losses": sum(x < 0 for x in rs),
        "win_rate_pct": round(100 * sum(x > 0 for x in rs) / len(rs), 2) if rs else 0.0,
        "expectancy_r": round(sum(rs) / len(rs), 4) if rs else 0.0,
        "total_r": round(sum(rs), 4),
        "profit_factor": round(gains / losses, 4) if losses else (999.0 if gains else 0.0),
        "max_drawdown_r": round(drawdown, 4),
    }


def grouped_metrics(rows, key):
    groups = {}
    for row in rows:
        groups.setdefault(str(row.get(key) or "unknown"), []).append(row)
    return {name: outcome_metrics(items) for name, items in sorted(groups.items())}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", default=fa.SIGNAL_ARCHIVE_FILE)
    parser.add_argument("--lookback-days", type=int, default=180)
    parser.add_argument("--report", default="reports/signal_archive_performance.json")
    parser.add_argument("--force", action="store_true", help="replay records already marked complete")
    args = parser.parse_args()
    end_ms = fa.now_ms()
    start_cutoff = end_ms - max(1, args.lookback_days) * 86_400_000
    rows = read_archive(args.archive)
    configs = fa.http_get_json(f"{fa.XT_API_BASE}/future/market/v3/public/symbol/list", retries=1)
    fee_rates = {}
    config_rows = configs.get("result", []) if isinstance(configs, dict) else []
    for config in config_rows if isinstance(config_rows, list) else []:
        if isinstance(config, dict):
            try:
                fee_rates[str(config.get("symbol") or "").lower()] = float(config.get("takerFee") or fa.TAKER_FEE)
            except (TypeError, ValueError):
                pass
    changed, completed, pending, skipped = [], 0, 0, 0
    for row in rows:
        if int(row.get("trigger_time") or 0) < start_cutoff:
            skipped += 1
            continue
        if row.get("replay", {}).get("status") == "replayed" and not args.force:
            continue
        result = replay(row, end_ms, fee_rates.get(str(row.get('symbol') or '').lower(), fa.TAKER_FEE))
        if result is None:
            pending += 1
            continue
        row["replay"] = result
        if result["status"] == "replayed":
            completed += 1
        else:
            pending += 1
        changed.append(row)
    # Update in place by archive_key; do not append duplicate signal rows.
    if changed:
        updates = {row["archive_key"]: row for row in changed}
        os.makedirs(os.path.dirname(args.archive) or ".", exist_ok=True)
        tmp = args.archive + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            for row in rows:
                row = updates.get(row.get("archive_key"), row)
                handle.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
        os.replace(tmp, args.archive)
    closed_rows = [row for row in rows
                   if row.get("replay", {}).get("status") == "replayed"
                   and isinstance(row.get("replay", {}).get("outcome"), dict)]
    report = {
        "generated_at_ms": int(time.time() * 1000),
        "source": "XT USDT-M public 15m candles; hypothetical candidate replay",
        "archive_records": len(rows),
        "closed_replayed_candidates": len(closed_rows),
        "pending_or_insufficient_data": pending,
        "outside_lookback": skipped,
        "overall": outcome_metrics(closed_rows),
        "by_grade": grouped_metrics(closed_rows, "grade"),
        "by_symbol": grouped_metrics(closed_rows, "symbol"),
        "by_side": grouped_metrics(closed_rows, "side"),
        "limitations": "Only archived candidates with a complete forward outcome are included. Same-candle SL/TP is resolved SL-first. These are hypothetical signals, not executed orders; no guarantee of future performance.",
    }
    os.makedirs(os.path.dirname(args.report) or ".", exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, ensure_ascii=False)
    print(json.dumps({
        "archive_records": len(rows), "replayed_closed": completed,
        "pending_or_insufficient_data": pending, "outside_lookback": skipped,
        "updated": len(changed), "performance_report": args.report,
        "overall": report["overall"],
        "note": "Hypothetical replay only; no live trades or trade_history mutation."
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
