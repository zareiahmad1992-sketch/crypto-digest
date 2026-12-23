# Activated on main: initial historical replay and hourly post-stop follow-up.
#!/usr/bin/env python3
"""Read-only post-stop price-path audit for archived HTMA simulated positions.

This tool never sends Telegram messages and never changes position/strategy state.
It writes a separate, reproducible JSON review file.
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from htma_markittick import INTERVAL_MS, closed_candles, fetch_candles


HORIZONS_HOURS = (24, 48)
ADVERSE_REVIEW_R = 1.0
EARLY_STOP_ADVERSE_CAP_R = 0.5


def _utc(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat()


def _valid_trade(p: dict) -> bool:
    try:
        return (
            p.get("closed") is True
            and p.get("exit_reason") == "SL"
            and p.get("direction") in {"LONG", "SHORT"}
            and float(p["risk_distance"]) > 0
            and int(p["exit_ts"]) > 0
            and int(p["entry_ts"]) > 0
            and len(p.get("targets", [])) >= 1
        )
    except (KeyError, TypeError, ValueError):
        return False


def _measure(p: dict, candles: list[dict], horizon_hours: int, now_ms: int) -> dict:
    tf = str(p.get("timeframe") or "1h")
    step = INTERVAL_MS.get(tf)
    if not step:
        return {"status": "unsupported_timeframe", "timeframe": tf}
    exit_ts = int(p["exit_ts"])
    horizon_end = exit_ts + step + horizon_hours * 3_600_000
    if now_ms < horizon_end:
        return {"status": "pending", "horizon_hours": horizon_hours,
                "due_at": _utc(horizon_end)}
    # Exclude the stop candle itself. Only fully closed candles strictly after it count.
    rows = [c for c in candles
            if exit_ts < int(c["timestamp_ms"])
            and int(c["timestamp_ms"]) + step <= horizon_end
            and int(c["timestamp_ms"]) + step <= now_ms]
    rows.sort(key=lambda c: int(c["timestamp_ms"]))
    expected = horizon_hours * 3_600_000 // step
    if not rows or int(rows[0]["timestamp_ms"]) != exit_ts + step:
        return {"status": "incomplete_data", "reason": "missing_first_post_exit_candle",
                "expected_candles": expected, "received_candles": len(rows)}
    if len(rows) != expected:
        return {"status": "incomplete_data", "reason": "candle_count_mismatch",
                "expected_candles": expected, "received_candles": len(rows)}
    for prev, cur in zip(rows, rows[1:]):
        if int(cur["timestamp_ms"]) - int(prev["timestamp_ms"]) != step:
            return {"status": "incomplete_data", "reason": "candle_gap",
                    "expected_candles": expected, "received_candles": len(rows)}

    direction = p["direction"]
    sign = 1.0 if direction == "LONG" else -1.0
    exit_price = float(p["exit_price"])
    risk = float(p["risk_distance"])
    tp1 = float(p["targets"][0])
    favorable = []
    adverse = []
    tp1_ts = adverse_half_ts = adverse_one_ts = None
    both_same_candle = False
    for c in rows:
        high, low = float(c["high"]), float(c["low"])
        fav = max(0.0, ((high - exit_price) if direction == "LONG" else (exit_price - low)) / risk)
        adv = max(0.0, (exit_price - (low if direction == "LONG" else high)) * sign / risk)
        favorable.append(fav)
        adverse.append(adv)
        ts = int(c["timestamp_ms"])
        tp_hit = high >= tp1 if direction == "LONG" else low <= tp1
        half_hit = adv >= EARLY_STOP_ADVERSE_CAP_R
        one_hit = adv >= ADVERSE_REVIEW_R
        if tp_hit and tp1_ts is None:
            tp1_ts = ts
        if half_hit and adverse_half_ts is None:
            adverse_half_ts = ts
        if one_hit and adverse_one_ts is None:
            adverse_one_ts = ts
        if tp_hit and one_hit:
            both_same_candle = True

    max_fav, max_adv = max(favorable), max(adverse)
    if tp1_ts is not None and adverse_one_ts is not None:
        if tp1_ts == adverse_one_ts or both_same_candle:
            classification = "mixed_same_candle_ambiguous"
        elif adverse_one_ts < tp1_ts:
            classification = "stop_correct_adverse_continuation_then_tp1_later"
        else:
            classification = "mixed_tp1_then_adverse_continuation"
    elif adverse_one_ts is not None:
        classification = "stop_correct_adverse_continuation"
    elif tp1_ts is not None and max_adv < EARLY_STOP_ADVERSE_CAP_R:
        classification = "possibly_too_tight_tp1_revisited"
    elif tp1_ts is not None and adverse_half_ts is not None:
        classification = "mixed"
    else:
        classification = "inconclusive_no_clear_threshold"

    return {
        "status": "complete",
        "horizon_hours": horizon_hours,
        "classification": classification,
        "candles": len(rows),
        "expected_candles": expected,
        "max_favorable_excursion_r": round(max_fav, 6),
        "max_adverse_excursion_r": round(max_adv, 6),
        "tp1_revisited": tp1_ts is not None,
        "tp1_first_touch_at": _utc(tp1_ts) if tp1_ts else None,
        "adverse_0_5r_first_at": _utc(adverse_half_ts) if adverse_half_ts else None,
        "adverse_1r_reached": adverse_one_ts is not None,
        "adverse_1r_first_at": _utc(adverse_one_ts) if adverse_one_ts else None,
        "same_candle_tp1_and_adverse_1r": both_same_candle,
        "window_start": _utc(exit_ts + step),
        "window_end": _utc(horizon_end),
    }



def _validate_stop_execution(p: dict, candles: list[dict]) -> dict:
    """Independently reconcile the archived stop against its source OHLC candle.

    XT candle timestamps are candle-open timestamps. The lifecycle stores the
    timestamp of the candle that triggered the exit, so require an exact match;
    never infer a stop touch from a neighbouring candle.
    """
    exit_ts = int(p["exit_ts"])
    matches = [c for c in candles if int(c.get("timestamp_ms", -1)) == exit_ts]
    if len(matches) != 1:
        return {"status": "missing_or_duplicate_exit_candle",
                "matching_candles": len(matches), "exit_candle_timestamp_ms": exit_ts}
    c = matches[0]
    try:
        o, h, low = float(c["open"]), float(c["high"]), float(c["low"])
        stop = float(p["active_stop"])
        actual = float(p["exit_price"])
        direction = str(p["direction"])
        touched = low <= stop if direction == "LONG" else h >= stop
        expected_fill = min(stop, o) if direction == "LONG" else max(stop, o)
        risk = float(p["risk_distance"])
        gross_r = ((expected_fill - float(p["entry"])) *
                   (1 if direction == "LONG" else -1) / risk)
        # The lifecycle charges fees/slippage to each exited fraction. SL exits
        # close the remaining fraction, normally 1.0 for an initial stop.
        fraction = float(p.get("remaining_fraction", 0.0))
        if fraction <= 0:
            fraction = 1.0 if not p.get("milestones") else max(0.0, 1.0 - len(p["milestones"]) / 3)
        qty = 200.0 * 0.01 / max(risk, 1e-12)
        cost_usd = (qty * float(p["entry"]) * fraction +
                    qty * expected_fill * fraction) * (0.0005 + 0.0003)
        cost_r = cost_usd / 2.0
        expected_net_r = gross_r * fraction - cost_r
        stored_net_r = float(p.get("realized_r", 0.0))
        return {
            "status": "verified" if touched and abs(actual - expected_fill) <= max(abs(stop) * 1e-8, 1e-12) else "mismatch",
            "exit_candle_timestamp_ms": exit_ts,
            "open": o, "high": h, "low": low,
            "stop_price": stop, "stored_exit_price": actual,
            "expected_fill_price": expected_fill,
            "stop_touched": touched,
            "stored_exit_matches_expected_fill": abs(actual - expected_fill) <= max(abs(stop) * 1e-8, 1e-12),
            "gross_r_from_ohlc": gross_r,
            "estimated_cost_r": cost_r,
            "expected_net_r": expected_net_r,
            "stored_net_r": stored_net_r,
            "net_r_matches": (abs(expected_net_r - stored_net_r) <= 0.03) if not p.get("milestones") else None,
            "note": "Net R comparison is only decisive for initial-stop exits with no prior partial targets; trades with TP milestones require cumulative tranche reconciliation."
        }
    except (KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
        return {"status": "invalid_trade_or_candle_data", "error": str(exc)[:160]}


def build_reviews(state: dict, fetcher=fetch_candles, now_ms: int | None = None) -> dict:
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000) if now_ms is None else int(now_ms)
    trades = []
    for symbol, slot in state.get("symbols", {}).items():
        if not isinstance(slot, dict):
            continue
        for p in slot.get("history", []):
            if isinstance(p, dict) and _valid_trade(p):
                trades.append((str(p.get("symbol") or symbol).lower(), p))
    by_symbol: dict[str, list[dict]] = {}
    for symbol, p in trades:
        by_symbol.setdefault(symbol, []).append(p)

    reviews = []
    for symbol, positions in sorted(by_symbol.items()):
        timeframes = sorted({str(p.get("timeframe") or "1h") for p in positions})
        for tf in timeframes:
            matching = [p for p in positions if str(p.get("timeframe") or "1h") == tf]
            try:
                candles = closed_candles(fetcher(symbol, tf, 1500), tf, now_ms)
                fetch_error = None
            except Exception as exc:
                candles = []
                fetch_error = f"{type(exc).__name__}: {str(exc)[:200]}"
            for p in matching:
                key = str(p.get("trace_id") or p.get("trade_id"))
                if fetch_error:
                    checkpoints = {f"{h}h": {"status": "fetch_error", "error": fetch_error}
                                   for h in HORIZONS_HOURS}
                else:
                    checkpoints = {
                        f"{h}h": _measure(p, candles, h, now_ms)
                        for h in HORIZONS_HOURS
                    }
                execution_validation = (
                    {"status": "fetch_error", "error": fetch_error}
                    if fetch_error else _validate_stop_execution(p, candles)
                )
                reviews.append({
                    "execution_validation": execution_validation,
                    "trade_id": p.get("trade_id"),
                    "trace_id": key,
                    "telegram_message_id": p.get("telegram_message_id"),
                    "symbol": symbol,
                    "timeframe": tf,
                    "direction": p["direction"],
                    "entry": float(p["entry"]),
                    "entry_ts": int(p["entry_ts"]),
                    "exit_ts": int(p["exit_ts"]),
                    "exit_at": _utc(int(p["exit_ts"])),
                    "exit_price": float(p["exit_price"]),
                    "stop_stage": p.get("active_stop_stage", "SL"),
                    "realized_r": float(p.get("realized_r", 0.0)),
                    "risk_distance": float(p["risk_distance"]),
                    "tp1": float(p["targets"][0]),
                    "checkpoints": checkpoints,
                })
    counts = {}
    for review in reviews:
        for checkpoint in review["checkpoints"].values():
            status = checkpoint.get("classification", checkpoint.get("status", "unknown"))
            counts[status] = counts.get(status, 0) + 1
    return {
        "schema_version": 1,
        "generated_at": _utc(now_ms),
        "source": "XT USDT-M public 1h/position-timeframe candles",
        "method": {
            "post_exit_only": True,
            "stop_candle_excluded": True,
            "closed_candles_only": True,
            "horizons_hours": list(HORIZONS_HOURS),
            "adverse_continuation_threshold_r": ADVERSE_REVIEW_R,
            "early_stop_adverse_cap_r": EARLY_STOP_ADVERSE_CAP_R,
            "note": "OHLC cannot reveal intrabar order when TP1 and adverse threshold occur in the same candle; such cases are marked ambiguous/mixed.",
        },
        "trade_count": len(reviews),
        "checkpoint_classification_counts": counts,
        "reviews": reviews,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", default="data/htma_position_state.json")
    parser.add_argument("--output", default="data/htma_post_stop_reviews.json")
    args = parser.parse_args()
    state = json.loads(Path(args.state).read_text(encoding="utf-8"))
    report = build_reviews(state)
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "reviews"},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
