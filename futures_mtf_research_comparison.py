#!/usr/bin/env python3
"""30-symbol futures MTF research: 4H flags, 1H zones, 15m breakout/retests.

Consumes completed XT USDT-M 15m candles, resampled to completed 1H/4H bars.
Reports pattern/outcome counts, not strategy PnL or live signal quality.
"""
import json
import os
from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import support_resistance_backtest as market_data
from futures_mtf_research import evaluate_futures_mtf_research

DAYS = int(os.getenv("BACKTEST_DAYS", "30"))
STEP_1H = int(os.getenv("FUTURES_MTF_SNAPSHOT_STEP_1H", "4"))
BREAKOUT_HORIZON_15M = int(os.getenv("FUTURES_MTF_BREAKOUT_HORIZON_15M", "4"))
FLAG_HORIZON_4H = int(os.getenv("FUTURES_MTF_FLAG_HORIZON_4H", "4"))
OUT_JSON = "futures_mtf_research_comparison.json"
OUT_MD = "futures_mtf_research_comparison.md"


def _breakout_outcome(side, zone, future, entry, atr_value):
    favorable = entry + 0.5 * atr_value if side == "LONG" else entry - 0.5 * atr_value
    failed_edge = float(zone["low"]) if side == "LONG" else float(zone["high"])
    for candle in future[:BREAKOUT_HORIZON_15M]:
        high, low, close = (float(candle[k]) for k in ("high", "low", "close"))
        target = high >= favorable if side == "LONG" else low <= favorable
        failed = close < failed_edge if side == "LONG" else close > failed_edge
        if target and failed:
            return "AMBIGUOUS"
        if failed:
            return "FAILED"
        if target:
            return "FOLLOW_THROUGH"
    return "UNRESOLVED"


def _flag_outcome(candidate, future):
    direction = candidate["direction"]
    target = candidate.get("measured_move_target")
    invalidation = candidate.get("invalidation_close")
    if target is None or invalidation is None:
        return "NO_TARGET"
    for candle in future[:FLAG_HORIZON_4H]:
        high, low, close = (float(candle[k]) for k in ("high", "low", "close"))
        target_hit = high >= target if direction == "BULLISH" else low <= target
        invalidated = close < invalidation if direction == "BULLISH" else close > invalidation
        if target_hit and invalidated:
            return "AMBIGUOUS"
        if invalidated:
            return "INVALIDATED"
        if target_hit:
            return "TARGET_REACHED"
    return "UNRESOLVED"


def evaluate_symbol(symbol, rows):
    min_rows = 16 * 78 + 4 * (80 + STEP_1H + 4 * FLAG_HORIZON_4H)
    if len(rows) < min_rows:
        return {"symbol": symbol, "status": "insufficient_history",
                "candles_15m": len(rows)}, []
    bars_1h = market_data.resample(rows, 4)
    bars_4h = market_data.resample(rows, 16)
    close_15m = [int(row["time"]) + 15 * 60_000 for row in rows]
    close_1h = [int(row["time"]) + 60 * 60_000 for row in bars_1h]
    close_4h = [int(row["time"]) + 4 * 60 * 60_000 for row in bars_4h]
    events = []
    close_4h_set = set(close_4h)
    # The first fetched 15m candle is not necessarily UTC-aligned. Find the
    # first 1H close that is also a completed 4H close; never assume a fixed
    # index such as 80 or 83 will land on that boundary.
    first_snapshot_index = next(
        (i for i in range(80, len(close_1h)) if close_1h[i] in close_4h_set),
        None,
    )
    diagnostics = {
        "first_snapshot_index": first_snapshot_index,
        "loop_iterations": 0,
        "aligned_snapshots": 0,
        "skipped_future_window": 0,
        "evaluate_calls": 0,
        "context_ok": 0,
        "context_not_ok": 0,
        "exceptions": {},
        "breakout_candidates": 0,
        "flag_candidates": 0,
        "events_created": 0,
    }
    if first_snapshot_index is None:
        return {"symbol": symbol, "status": "no_aligned_snapshot",
                "candles_15m": len(rows), "bars_1h": len(bars_1h),
                "bars_4h": len(bars_4h), "diagnostics": diagnostics}, []

    for index in range(first_snapshot_index, len(bars_1h) - 4 * FLAG_HORIZON_4H, STEP_1H):
        diagnostics["loop_iterations"] += 1
        current_1h = bars_1h[index]
        snapshot_close = int(current_1h["time"]) + 60 * 60_000
        # Resampling is anchored to the first fetched 15m candle, which may
        # not start on a UTC 4H boundary. Align to actual completed 4H bars.
        if snapshot_close not in close_4h_set:
            continue
        diagnostics["aligned_snapshots"] += 1
        h1_end = index + 1
        h4_end = bisect_right(close_4h, snapshot_close)
        m15_end = bisect_right(close_15m, snapshot_close)
        history_1h = bars_1h[max(0, h1_end - 180):h1_end]
        history_4h = bars_4h[:h4_end]
        history_15m = rows[:m15_end]
        future_15m = rows[m15_end:m15_end + BREAKOUT_HORIZON_15M]
        future_4h = bars_4h[h4_end:h4_end + FLAG_HORIZON_4H]
        if len(future_15m) < BREAKOUT_HORIZON_15M or len(future_4h) < FLAG_HORIZON_4H:
            diagnostics["skipped_future_window"] += 1
            continue
        diagnostics["evaluate_calls"] += 1
        try:
            context = evaluate_futures_mtf_research(
                history_4h, history_1h, history_15m[-160:]
            )
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            key = type(exc).__name__ + ": " + str(exc)[:160]
            diagnostics["exceptions"][key] = diagnostics["exceptions"].get(key, 0) + 1
            continue
        if context.get("status") != "OK":
            diagnostics["context_not_ok"] += 1
            continue
        diagnostics["context_ok"] += 1
        diagnostics["breakout_candidates"] += len(context.get("breakout_retest_15m", []))
        diagnostics["flag_candidates"] += len(context.get("flag_candidates_4h", []))

        for breakout in context.get("breakout_retest_15m", []):
            status = breakout.get("status", "UNKNOWN")
            events.append({
                "symbol": symbol, "snapshot_time": snapshot_close,
                "group": "breakout_" + status.lower(),
                "side": breakout["side"], "timeframe": "15m",
                "outcome": (
                    _breakout_outcome(
                        breakout["side"], breakout["zone"], future_15m,
                        float(history_15m[-1]["close"]),
                        float(breakout.get("atr", 0)),
                    )
                    if status in ("CONFIRMED_RETESTED", "CONFIRMED_UNRETESTED")
                    and breakout.get("buffer") else "NOT_APPLICABLE"
                ),
            })

        for candidate in context.get("flag_candidates_4h", []):
            if candidate.get("status") not in ("FORMING", "BREAKOUT_CONFIRMED"):
                continue
            # Count only the best-ranked candidate per direction at each snapshot.
            events.append({
                "symbol": symbol, "snapshot_time": snapshot_close,
                "group": "flag_" + candidate["status"].lower(),
                "side": candidate["direction"], "timeframe": "4h",
                "outcome": (
                    _flag_outcome(candidate, future_4h)
                    if candidate["status"] == "BREAKOUT_CONFIRMED"
                    else "NOT_APPLICABLE"
                ),
                "measured_move_target": candidate.get("measured_move_target"),
                "pole_height": candidate.get("pole_height"),
            })
    diagnostics["events_created"] = len(events)
    return {"symbol": symbol, "status": "ok",
            "candles_15m": len(rows), "bars_1h": len(bars_1h),
            "bars_4h": len(bars_4h), "diagnostics": diagnostics}, events


def summarize(events):
    groups = defaultdict(lambda: defaultdict(int))
    for event in events:
        groups[event["group"]][event["outcome"]] += 1
    result = {}
    success_pairs = {
        "breakout_confirmed_retested": ("FOLLOW_THROUGH", "FAILED"),
        "breakout_confirmed_unretested": ("FOLLOW_THROUGH", "FAILED"),
        "flag_breakout_confirmed": ("TARGET_REACHED", "INVALIDATED"),
    }
    for group, counts in sorted(groups.items()):
        row = {"observations": sum(counts.values()), **dict(counts)}
        if group in success_pairs:
            success_key, failure_key = success_pairs[group]
            resolved = counts[success_key] + counts[failure_key]
            row["resolved"] = resolved
            row["success_rate_of_resolved_pct"] = (
                round(100 * counts[success_key] / resolved, 2) if resolved else None
            )
        result[group] = row
    return result


def summarize_by_symbol_period(events):
    result = {}
    for symbol in sorted({event["symbol"] for event in events}):
        result[symbol] = {}
        for period in ("development_60d", "out_of_sample_30d"):
            subset = [
                event for event in events
                if event["symbol"] == symbol and event.get("period") == period
            ]
            result[symbol][period] = summarize(subset)
    return result


def main():
    end_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    start_ms = end_ms - DAYS * 24 * 60 * 60 * 1000
    fetched, failures = {}, []
    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs = {pool.submit(market_data.fetch_15m, symbol, start_ms, end_ms): symbol
                for symbol in market_data.SYMBOLS}
        for job in as_completed(jobs):
            symbol = jobs[job]
            try:
                fetched[symbol] = job.result()
                print(f"[DATA] {symbol}: {len(fetched[symbol])} completed 15m candles")
            except Exception as exc:
                failures.append({"symbol": symbol, "error": type(exc).__name__})
                print(f"[DATA-ERROR] {symbol}: {type(exc).__name__}")

    coverage, events = [], []
    for symbol in market_data.SYMBOLS:
        status, rows = evaluate_symbol(symbol, fetched.get(symbol, []))
        coverage.append(status)
        events.extend(rows)
        print(f"[EVAL] {symbol}: {len(rows)} MTF research observations")

    split_ms = start_ms + 60 * 24 * 60 * 60 * 1000
    max_outcome_horizon_ms = max(
        BREAKOUT_HORIZON_15M * 15 * 60_000,
        FLAG_HORIZON_4H * 4 * 60 * 60_000,
    )
    retained_events, purged_boundary_events = [], 0
    for event in events:
        if event["snapshot_time"] < split_ms:
            if event["snapshot_time"] + max_outcome_horizon_ms > split_ms:
                purged_boundary_events += 1
                continue
            event["period"] = "development_60d"
        else:
            event["period"] = "out_of_sample_30d"
        retained_events.append(event)

    events = retained_events
    metrics = summarize(events)
    metrics_by_period = {
        period: summarize([event for event in events if event["period"] == period])
        for period in ("development_60d", "out_of_sample_30d")
    }
    metrics_by_symbol_period = summarize_by_symbol_period(events)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "lookback_days": DAYS,
        "split": {
            "development_days": 60,
            "out_of_sample_days": 30,
            "split_time_utc": datetime.fromtimestamp(split_ms / 1000, timezone.utc).isoformat(),
            "purged_boundary_events": purged_boundary_events,
            "purge_horizon_hours": max_outcome_horizon_ms / 3_600_000,
        },
        "snapshot_step_1h_bars": STEP_1H,
        "breakout_outcome_horizon_15m_bars": BREAKOUT_HORIZON_15M,
        "flag_outcome_horizon_4h_bars": FLAG_HORIZON_4H,
        "symbols_requested": len(market_data.SYMBOLS),
        "symbols_fetched": len(fetched),
        "symbols_with_sufficient_history": sum(row["status"] == "ok" for row in coverage),
        "fetch_failures": failures, "coverage": coverage, "metrics": metrics,
        "diagnostics": {
            key: sum(row.get("diagnostics", {}).get(key, 0) for row in coverage)
            for key in ("loop_iterations", "aligned_snapshots", "skipped_future_window",
                        "evaluate_calls", "context_ok", "context_not_ok",
                        "breakout_candidates", "flag_candidates", "events_created")
        },
        "exception_counts": {
            error: sum(row.get("diagnostics", {}).get("exceptions", {}).get(error, 0)
                       for row in coverage)
            for error in sorted({
                error for row in coverage
                for error in row.get("diagnostics", {}).get("exceptions", {})
            })
        },
        "metrics_by_period": metrics_by_period,
        "metrics_by_symbol_period": metrics_by_symbol_period,
        "methodology": {
            "4h": "per-symbol EMA20/EMA50 plus confirmed swing structure; flag geometry and measured-move target",
            "1h": "causal adaptive support/resistance and Stochastic reversal context",
            "15m": "two completed closes beyond ATR buffer; separately classify retest",
            "breakout_outcome": "next four completed 15m bars; +0.5 ATR follow-through versus zone re-entry failure",
            "flag_outcome": "next four completed 4h bars; measured-move target versus close beyond invalidation",
            "limitations": "overlapping observations, OHLC path ambiguity, candidate-pattern selection, not trade PnL or win rate",
        },
    }
    with open(OUT_JSON, "w", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
    lines = [
        "# Futures Multi-Timeframe Research",
        "",
        f"- Window: {DAYS} days; fetched: {len(fetched)}/{len(market_data.SYMBOLS)} symbols",
        "- Split: first 60 days development; final 30 days out-of-sample",
        f"- Boundary events purged to prevent horizon leakage: {purged_boundary_events}",
        f"- Sufficient history: {report['symbols_with_sufficient_history']}",
        f"- Aligned snapshots: {report['diagnostics']['aligned_snapshots']}",
        f"- Research context OK: {report['diagnostics']['context_ok']}",
        f"- Breakout candidates: {report['diagnostics']['breakout_candidates']}",
        f"- Flag candidates: {report['diagnostics']['flag_candidates']}",
        f"- Events created: {report['diagnostics']['events_created']}",
        f"- Snapshot step: {STEP_1H} completed 1H bars",
        f"- 15m breakout outcome horizon: {BREAKOUT_HORIZON_15M} bars",
        f"- 4h flag outcome horizon: {FLAG_HORIZON_4H} bars",
        "",
        "| Group | Observations | Outcomes |",
        "|---|---:|---|",
    ]
    for period, period_metrics in metrics_by_period.items():
        lines += ["", f"## {period.replace('_', ' ').title()}"]
        for group, values in period_metrics.items():
            outcomes = ", ".join(
                f"{key}={value}" for key, value in sorted(values.items())
                if key != "observations"
            )
            lines.append(f"- {group}: n={values['observations']}; {outcomes}")

    lines += ["", "## Per-symbol out-of-sample results"]
    for symbol, periods in metrics_by_symbol_period.items():
        groups = periods["out_of_sample_30d"]
        if not groups:
            lines.append(f"- {symbol}: no resolved OOS observations")
            continue
        summary = "; ".join(
            f"{group}: {values.get('success_rate_of_resolved_pct', 'n/a')}% "
            f"(resolved={values.get('resolved', 0)}, n={values['observations']})"
            for group, values in groups.items()
            if group in (
                "breakout_confirmed_retested",
                "breakout_confirmed_unretested",
                "flag_breakout_confirmed",
            )
        )
        lines.append(f"- {symbol}: {summary or 'no confirmed candidate outcomes'}")

    lines += [
        "", "## Interpretation",
        "This is a candidate-quality and pattern-follow-through audit, not a trading strategy, "
        "profitability estimate, or live signal test. The existing live 4H/1H/30m/15m engine "
        "was not modified. Candidate events may overlap and OHLC bars cannot reveal intrabar path.",
        "", "## Coverage",
    ]
    lines.extend(f"- {row['symbol']}: {row['status']}, 15m candles={row['candles_15m']}"
                 for row in coverage)
    with open(OUT_MD, "w", encoding="utf-8") as file:
        file.write("\n".join(lines) + "\n")
    print(json.dumps({
        "metrics_by_period": metrics_by_period,
        "symbols_fetched": len(fetched),
        "sufficient": report["symbols_with_sufficient_history"],
        "purged_boundary_events": purged_boundary_events,
        "diagnostics": report["diagnostics"],
        "exception_counts": report["exception_counts"],
    }, indent=2))


if __name__ == "__main__":
    main()
