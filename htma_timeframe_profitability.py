#!/usr/bin/env python3
"""Research-only HTMA 15m vs 1h profitability comparison.

Uses one XT 15m history per symbol and derives 1h candles from complete 4-bar
groups. Signals are evaluated only after close; entries occur at next bar open.
No Telegram, state, exchange order, or production configuration access.
"""
from __future__ import annotations

import argparse
import json
import math
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from htma_lifecycle import UNIVERSE
from htma_markittick import KLINE, INTERVAL_MS, _get_json, calculate, parse_candles

TF_MS = {"15m": INTERVAL_MS["15m"], "1h": INTERVAL_MS["1h"]}
ATR_STOP = 2.0
TARGET_R = (1.0, 2.0, 3.0)
TARGET_FRACTION = 1.0 / 3.0
FEE_RATE = 0.0005
SLIPPAGE_RATE = 0.0003
MAX_HOLD_HOURS = 72
TRAIN_FRACTION = 0.70


def fetch_15m_history(symbol: str, start_ms: int, end_ms: int, page_size: int = 1500) -> list[dict]:
    step = TF_MS["15m"]
    cursor = ((int(start_ms) + step - 1) // step) * step
    found = {}
    while cursor < end_ms:
        payload = _get_json(KLINE, {
            "symbol": symbol, "interval": "15m", "startTime": cursor,
            "endTime": int(end_ms), "limit": min(1500, int(page_size)),
        }, timeout=25)
        page = [c for c in parse_candles(payload, symbol)
                if cursor <= int(c["timestamp_ms"]) < end_ms]
        if not page:
            break
        page.sort(key=lambda c: int(c["timestamp_ms"]))
        for candle in page:
            found[int(candle["timestamp_ms"])] = candle
        last_ts = int(page[-1]["timestamp_ms"])
        if len(page) < min(1500, int(page_size)) or last_ts + step >= end_ms:
            break
        next_cursor = last_ts + step
        if next_cursor <= cursor:
            raise RuntimeError("XT pagination cursor failed to advance")
        cursor = next_cursor
        time.sleep(0.12)
    return [found[t] for t in sorted(found) if found[t]["timestamp_ms"] + step <= end_ms]


def validate_series(candles: list[dict], timeframe: str, expected_start_ms: int,
                    expected_end_ms: int) -> tuple[bool, str]:
    step = TF_MS[timeframe]
    expected = max(0, (expected_end_ms - expected_start_ms) // step)
    if len(candles) < int(expected * 0.95):
        return False, f"insufficient_history:{len(candles)}/{expected}"
    stamps = [int(c["timestamp_ms"]) for c in candles]
    if stamps != sorted(set(stamps)):
        return False, "duplicate_or_unordered_timestamps"
    for candle in candles:
        values = [float(candle[k]) for k in ("open", "high", "low", "close", "volume")]
        if not all(math.isfinite(x) for x in values):
            return False, "non_finite_ohlcv"
        o, h, l, c, v = values
        if v < 0 or l <= 0 or h < max(o, c) or l > min(o, c):
            return False, "invalid_ohlcv_geometry"
    if any(b - a != step for a, b in zip(stamps, stamps[1:])):
        return False, "missing_or_duplicate_interval"
    return True, "ok"


def resample_1h(candles_15m: list[dict]) -> list[dict]:
    groups = defaultdict(list)
    step = TF_MS["15m"]
    for candle in candles_15m:
        hour = (int(candle["timestamp_ms"]) // TF_MS["1h"]) * TF_MS["1h"]
        groups[hour].append(candle)
    result = []
    for hour, group in sorted(groups.items()):
        group.sort(key=lambda x: int(x["timestamp_ms"]))
        if len(group) != 4:
            continue
        if [int(x["timestamp_ms"]) for x in group] != [hour + i * step for i in range(4)]:
            continue
        result.append({
            "timestamp_ms": hour, "open": float(group[0]["open"]),
            "high": max(float(x["high"]) for x in group),
            "low": min(float(x["low"]) for x in group),
            "close": float(group[-1]["close"]),
            "volume": sum(float(x["volume"]) for x in group),
        })
    return result


def build_signal_map(candles: list[dict]) -> dict[int, dict]:
    signals = calculate(candles).get("signals", [])
    return {int(s["timestamp_ms"]): s for s in signals}


def _trade_one(candles: list[dict], signal_index: int, signal: dict,
               timeframe: str, max_hold_hours: int = MAX_HOLD_HOURS) -> dict | None:
    entry_index = signal_index + 1
    if entry_index >= len(candles):
        return None
    entry_bar = candles[entry_index]
    entry = float(entry_bar["open"])
    atr = float(signal["atr"])
    risk = atr * ATR_STOP
    if not math.isfinite(risk) or risk <= 0 or not math.isfinite(entry) or entry <= 0:
        return None
    direction = 1.0 if signal["direction"] == "LONG" else -1.0
    stop = entry - direction * risk
    targets = [entry + direction * risk * r for r in TARGET_R]
    remaining = 1.0
    gross_r = 0.0
    weighted_exit_price = 0.0
    exit_reason = "TIME"
    exit_index = None
    deadline = int(entry_bar["timestamp_ms"]) + max_hold_hours * 3_600_000
    for j in range(entry_index, len(candles)):
        bar = candles[j]
        bar_ts = int(bar["timestamp_ms"])
        if bar_ts >= deadline:
            break
        op, hi, lo, cl = (float(bar[k]) for k in ("open", "high", "low", "close"))
        # Conservative OHLC rule: if stop and any target are both touched,
        # assume the stop happened first.
        stop_hit = (lo <= stop) if direction > 0 else (hi >= stop)
        if stop_hit:
            fill = min(op, stop) if direction > 0 else max(op, stop)
            gross_r += remaining * direction * (fill - entry) / risk
            weighted_exit_price += remaining * fill
            remaining = 0.0
            exit_reason, exit_index = "SL", j
            break
        for target_i, target in enumerate(targets):
            fraction = TARGET_FRACTION
            if remaining <= 1e-9:
                break
            hit = (hi >= target) if direction > 0 else (lo <= target)
            if hit:
                fill = max(op, target) if direction > 0 else min(op, target)
                # Never exit more than the original position remaining.
                fraction = min(fraction, remaining)
                gross_r += fraction * direction * (fill - entry) / risk
                weighted_exit_price += fraction * fill
                remaining -= fraction
                exit_reason = f"TP{target_i + 1}"
                exit_index = j
        if remaining <= 1e-9:
            remaining = 0.0
            break
    if remaining > 1e-9:
        # A TIME exit is valid only when the full 72h management horizon exists.
        eligible = [j for j in range(entry_index, len(candles))
                    if int(candles[j]["timestamp_ms"]) < deadline]
        if not eligible or int(candles[eligible[-1]]["timestamp_ms"]) + TF_MS[timeframe] < deadline:
            return {"censored": True, "exit_index": len(candles) - 1}
        j = eligible[-1]
        fill = float(candles[j]["close"])
        gross_r += remaining * direction * (fill - entry) / risk
        weighted_exit_price += remaining * fill
        remaining = 0.0
        exit_reason, exit_index = "TIME", j
    if exit_index is None:
        return None
    # Entry cost is charged on the full position; exit cost is weighted by
    # each partial fill. Both fee and slippage are charged on both sides.
    fee_base_r = FEE_RATE * (entry + weighted_exit_price) / risk
    slippage_base_r = SLIPPAGE_RATE * (entry + weighted_exit_price) / risk
    return {
        "direction": signal["direction"], "signal_ms": int(signal["timestamp_ms"]),
        "entry_ms": int(entry_bar["timestamp_ms"]), "exit_ms": int(candles[exit_index]["timestamp_ms"]),
        "entry": entry, "risk_distance": risk, "gross_r": gross_r,
        "fee_base_r": fee_base_r, "slippage_base_r": slippage_base_r,
        "exit_reason": exit_reason, "bars_held": exit_index - entry_index + 1,
    }


def simulate_period(candles: list[dict], signal_map: dict[int, dict], timeframe: str,
                    period_start_ms: int, period_end_ms: int) -> dict:
    index_by_ts = {int(c["timestamp_ms"]): i for i, c in enumerate(candles)}
    candidates = sorted((index_by_ts[ts], signal) for ts, signal in signal_map.items()
                       if ts in index_by_ts and period_start_ms <= ts < period_end_ms)
    trades, overlap_skipped, censored = [], 0, 0
    busy_until = -1
    for i, signal in candidates:
        if i <= busy_until:
            overlap_skipped += 1
            continue
        trade = _trade_one(candles, i, signal, timeframe)
        if trade is None:
            censored += 1
            continue
        if trade.get("censored"):
            censored += 1
            busy_until = len(candles) - 1
            continue
        trades.append(trade)
        busy_until = int(next((j for j, c in enumerate(candles)
                               if int(c["timestamp_ms"]) == trade["exit_ms"]), i))
    return {"trades": trades, "signals_seen": len(candidates),
            "overlap_skipped": overlap_skipped, "censored": censored}


def metrics(trades: list[dict], cost_multiplier: float = 1.0) -> dict:
    rows = sorted(trades, key=lambda t: t["entry_ms"])
    rs = [float(t["gross_r"]) - cost_multiplier *
          (float(t["fee_base_r"]) + float(t["slippage_base_r"])) for t in rows]
    wins = sum(x for x in rs if x > 0)
    losses = -sum(x for x in rs if x < 0)
    equity = peak = drawdown = 0.0
    for value in rs:
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    gross = [float(t["gross_r"]) for t in rows]
    return {
        "trades": len(rows),
        "win_rate_pct": round(100 * sum(x > 0 for x in rs) / len(rs), 2) if rs else 0.0,
        "gross_expectancy_r": round(sum(gross) / len(gross), 4) if gross else 0.0,
        "net_expectancy_r": round(sum(rs) / len(rs), 4) if rs else 0.0,
        "profit_factor": round(wins / losses, 4) if losses else (999.0 if wins else 0.0),
        "total_net_r": round(sum(rs), 4),
        "max_drawdown_r": round(drawdown, 4),
        "avg_fee_and_slippage_r": round(sum(
            cost_multiplier * (t["fee_base_r"] + t["slippage_base_r"]) for t in rows
        ) / len(rows), 4) if rows else 0.0,
    }


def aggregate(trades: list[dict]) -> dict:
    return {
        "all": {f"{m:g}x": metrics(trades, m) for m in (1.0, 1.5, 2.0)},
        "LONG": {f"{m:g}x": metrics([t for t in trades if t["direction"] == "LONG"], m)
                 for m in (1.0, 1.5, 2.0)},
        "SHORT": {f"{m:g}x": metrics([t for t in trades if t["direction"] == "SHORT"], m)
                  for m in (1.0, 1.5, 2.0)},
    }


def run(days: int = 90, symbols: list[str] | None = None, now_ms: int | None = None) -> dict:
    if not 30 <= int(days) <= 365:
        raise ValueError("days must be between 30 and 365")
    selected = [str(s).lower() for s in (symbols or UNIVERSE)]
    end_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    step = TF_MS["15m"]
    start_ms = ((end_ms - int(days) * 86_400_000 + step - 1) // step) * step
    split_ms = start_ms + int((end_ms - start_ms) * TRAIN_FRACTION)
    per_symbol = []
    pooled = {tf: {"development": [], "oos": []} for tf in TF_MS}
    errors = []
    for symbol in selected:
        try:
            raw = fetch_15m_history(symbol, start_ms, end_ms)
            closed_15m = [c for c in raw if int(c["timestamp_ms"]) + step <= end_ms]
            ok, reason = validate_series(closed_15m, "15m", start_ms, end_ms)
            if not ok:
                raise ValueError(f"15m_{reason}")
            series = {"15m": closed_15m, "1h": resample_1h(closed_15m)}
            symbol_report = {"symbol": symbol, "candles": {}}
            for tf, candles in series.items():
                ok, reason = validate_series(candles, tf, start_ms, end_ms)
                if not ok:
                    raise ValueError(f"{tf}_{reason}")
                signals = build_signal_map(candles)
                period_start = int(candles[0]["timestamp_ms"])
                period_end = int(candles[-1]["timestamp_ms"]) + TF_MS[tf]
                dev = simulate_period(candles, signals, tf, period_start, min(split_ms, period_end))
                oos = simulate_period(candles, signals, tf, max(split_ms, period_start), period_end)
                pooled[tf]["development"].extend(dev["trades"])
                pooled[tf]["oos"].extend(oos["trades"])
                symbol_report["candles"][tf] = {
                    "bars": len(candles), "signals_total": len(signals),
                    "development": {"signals_seen": dev["signals_seen"],
                                    "overlap_skipped": dev["overlap_skipped"],
                                    "censored": dev["censored"],
                                    "metrics": aggregate(dev["trades"])},
                    "oos": {"signals_seen": oos["signals_seen"],
                            "overlap_skipped": oos["overlap_skipped"],
                            "censored": oos["censored"],
                            "metrics": aggregate(oos["trades"])},
                }
            per_symbol.append(symbol_report)
        except Exception as exc:
            errors.append({"symbol": symbol, "error": f"{type(exc).__name__}:{str(exc)[:220]}"})
        time.sleep(0.15)
    summary = {}
    for tf in TF_MS:
        summary[tf] = {
            "development": aggregate(pooled[tf]["development"]),
            "oos": aggregate(pooled[tf]["oos"]),
        }
    return {
        "mode": "RESEARCH_ONLY_HTMA_TIMEFRAME_PROFITABILITY",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "history_days_requested": int(days), "symbols_requested": len(selected),
        "symbols_successful": len(per_symbol), "symbols_failed": len(errors),
        "window_start_utc": datetime.fromtimestamp(start_ms / 1000, timezone.utc).isoformat(),
        "window_end_utc": datetime.fromtimestamp(end_ms / 1000, timezone.utc).isoformat(),
        "development_oos_split_utc": datetime.fromtimestamp(split_ms / 1000, timezone.utc).isoformat(),
        "train_fraction": TRAIN_FRACTION, "max_hold_hours": MAX_HOLD_HOURS,
        "settings": {
            "indicator": "HTMA MarkitTick defaults from htma_markittick.calculate",
            "entry": "next candle open after confirmed signal candle close",
            "stop": "2 x ATR(14), ATR measured on signal candle",
            "targets": "1R, 2R, 3R; one-third position each",
            "same_candle_stop_target": "stop-first conservative assumption",
            "overlap": "one active position per symbol and timeframe; new signals skipped while active",
            "fees": FEE_RATE, "slippage": SLIPPAGE_RATE,
            "cost_stress": [1.0, 1.5, 2.0],
            "time_exit": f"{MAX_HOLD_HOURS}h; incomplete horizon is censored, not scored",
            "timeframe_alignment": "1h candles aggregated only from four complete 15m candles",
            "universe": "htma_lifecycle.UNIVERSE",
        },
        "acceptance_guide": {
            "minimum_oos_trades": 30, "preferred_oos_trades": 100,
            "profit_factor_target": 1.20, "expectancy_target_r": ">0",
            "robustness": "review 1.5x and 2x cost results; do not promote on signal count alone",
        },
        "summary": summary, "per_symbol": per_symbol, "errors": errors,
        "safety": {"telegram_called": False, "state_read_or_written": False,
                   "positions_created": False, "exchange_orders": False,
                   "production_settings_changed": False},
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--output", default="htma_timeframe_profitability_report.json")
    args = parser.parse_args()
    report = run(args.days)
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "symbols_requested": report["symbols_requested"],
        "symbols_successful": report["symbols_successful"],
        "symbols_failed": report["symbols_failed"],
        "summary": report["summary"], "errors": report["errors"],
        "report": args.output,
    }, ensure_ascii=False, indent=2))
    if report["symbols_successful"] == 0:
        raise SystemExit("No symbols passed data validation; refusing empty backtest.")
    if report["symbols_failed"]:
        raise SystemExit("Some symbols failed strict data validation; inspect report before interpreting aggregate.")


if __name__ == "__main__":
    main()
