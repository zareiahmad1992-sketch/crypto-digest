"""Conservative BTC candidate execution replay using Binance mark-price OHLC.

Signals are computed from closed last-trade candles. Entry, stop, target and
time-exit checks use the separate mark-price archive only. Unresolved mark-price
gaps are never bridged or filled.
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
from pathlib import Path

from research.btc_lab.btc_candidate_lab import _load_timeframe, add_features
from research.btc_lab.binance_mark_data import (
    describe_mark_price_gaps,
    load_mark_price_csv,
)

BAR_15M_MS = 15 * 60_000
HOUR_MS = 60 * 60_000
TARGET_R_MULTIPLES = (1.0, 2.0, 3.0)


def confirmed_swings(rows, left=2, right=2):
    """Return confirmed pivot highs/lows only; right-side bars must be closed."""
    highs, lows = [], []
    for i in range(left, len(rows) - right):
        high = float(rows[i]["high"])
        low = float(rows[i]["low"])
        window = rows[i - left:i + right + 1]
        if all(high > float(bar["high"]) for bar in window[:left]) and all(
            high >= float(bar["high"]) for bar in window[left + 1:]
        ):
            highs.append((i, high))
        if all(low < float(bar["low"]) for bar in window[:left]) and all(
            low <= float(bar["low"]) for bar in window[left + 1:]
        ):
            lows.append((i, low))
    return highs, lows


def make_structure_plan(history1, entry, side, atr, atr_buffer=0.25):
    """Set stop beyond nearest confirmed 1h swing; use 1R/2R/3R targets."""
    side = side.upper()
    if side not in ("LONG", "SHORT"):
        raise ValueError("side must be LONG or SHORT")
    if not math.isfinite(float(entry)) or entry <= 0:
        raise ValueError("entry must be finite and positive")
    if not math.isfinite(float(atr)) or atr <= 0:
        raise ValueError("ATR must be finite and positive")
    if not math.isfinite(float(atr_buffer)) or atr_buffer < 0:
        raise ValueError("atr_buffer must be finite and non-negative")

    swing_highs, swing_lows = confirmed_swings(history1)
    if side == "LONG":
        candidates = [value for _, value in swing_lows if value < entry]
        if not candidates:
            return None
        swing = max(candidates)
        stop = swing - atr * atr_buffer
        risk = entry - stop
        sign = 1.0
    else:
        candidates = [value for _, value in swing_highs if value > entry]
        if not candidates:
            return None
        swing = min(candidates)
        stop = swing + atr * atr_buffer
        risk = stop - entry
        sign = -1.0
    if not math.isfinite(risk) or risk <= 0:
        return None
    return {
        "side": side,
        "entry": float(entry),
        "swing_reference": float(swing),
        "stop_loss": float(stop),
        "risk_per_btc": float(risk),
        "risk_pct": 100.0 * float(risk) / float(entry),
        "targets": {
            str(int(multiple)) + "R": float(entry + sign * risk * multiple)
            for multiple in TARGET_R_MULTIPLES
        },
        "atr_buffer": float(atr_buffer),
    }


def resolve_mark_bar(side, bar, stop, target):
    """Resolve one mark OHLC bar with adverse-first ambiguity and gap rules."""
    side = side.upper()
    open_price = float(bar["open"])
    high = float(bar["high"])
    low = float(bar["low"])

    if side == "LONG":
        if open_price <= stop:
            return open_price, "STOP_GAP"
        if open_price >= target:
            return target, "TARGET_GAP"
        hit_stop, hit_target = low <= stop, high >= target
    elif side == "SHORT":
        if open_price >= stop:
            return open_price, "STOP_GAP"
        if open_price <= target:
            return target, "TARGET_GAP"
        hit_stop, hit_target = high >= stop, low <= target
    else:
        raise ValueError("side must be LONG or SHORT")

    if hit_stop and hit_target:
        return stop, "STOP_SAME_BAR_AMBIGUITY"
    if hit_stop:
        return stop, "STOP"
    if hit_target:
        return target, "TARGET"
    return None, None


def simulate_mark_trade(
    mark_bars,
    *,
    entry_index,
    signal_close_time_ms,
    horizon_hours,
    plan,
    target_r,
    fee_bps_per_side=5.0,
    slippage_bps_per_side=2.0,
    mark_opens=None,
):
    """Simulate one entry-to-exit path; unresolved mark gaps make it incomplete."""
    if not mark_bars or not (0 <= entry_index < len(mark_bars)):
        return {"status": "NO_ENTRY_MARK"}
    if not math.isfinite(fee_bps_per_side) or fee_bps_per_side < 0:
        raise ValueError("fee must be finite and non-negative")
    if not math.isfinite(slippage_bps_per_side) or slippage_bps_per_side < 0:
        raise ValueError("slippage must be finite and non-negative")

    entry_bar = mark_bars[entry_index]
    expected_entry_open = int(signal_close_time_ms) + 1
    if int(entry_bar["open_time_ms"]) != expected_entry_open:
        return {
            "status": "MISSING_ENTRY_MARK",
            "expected_open_time_ms": expected_entry_open,
            "observed_open_time_ms": int(entry_bar["open_time_ms"]),
        }

    entry = float(entry_bar["open"])
    side = plan["side"]
    stop = float(plan["stop_loss"])
    risk = abs(entry - stop)
    if risk <= 0:
        return {"status": "INVALID_RISK"}

    # Rebase the R targets to the actual Mark Price entry while retaining the
    # signal-side structural stop. A mark/last basis difference changes risk.
    sign = 1.0 if side == "LONG" else -1.0
    risk = entry - stop if side == "LONG" else stop - entry
    if risk <= 0:
        return {"status": "INVALID_MARK_BASIS_RISK"}
    target = entry + sign * risk * target_r
    horizon_end = int(signal_close_time_ms) + int(horizon_hours) * HOUR_MS
    last_eligible_open = horizon_end - BAR_15M_MS
    available_opens = mark_opens if mark_opens is not None else [
        int(bar["open_time_ms"]) for bar in mark_bars
    ]
    end_index = bisect.bisect_right(available_opens, last_eligible_open) - 1
    if end_index < entry_index:
        return {"status": "NO_HORIZON_MARK"}

    last_index = entry_index
    exit_price = None
    exit_reason = None
    for index in range(entry_index, end_index + 1):
        current = mark_bars[index]
        if index > entry_index:
            previous_open = int(mark_bars[index - 1]["open_time_ms"])
            current_open = int(current["open_time_ms"])
            if current_open - previous_open != BAR_15M_MS:
                return {
                    "status": "INCOMPLETE_DATA_GAP",
                    "gap_previous_open_ms": previous_open,
                    "gap_next_open_ms": current_open,
                }
        last_index = index
        fill, reason = resolve_mark_bar(side, current, stop, target)
        if fill is not None:
            exit_price, exit_reason = fill, reason
            break

    if exit_price is None:
        exit_price = float(mark_bars[last_index]["close"])
        exit_reason = "TIME_EXIT"

    direction = 1.0 if side == "LONG" else -1.0
    gross_pnl = direction * (exit_price - entry)
    gross_r = gross_pnl / risk
    notional_turnover = entry + exit_price
    fee_cost = notional_turnover * fee_bps_per_side / 10_000.0
    slippage_cost = notional_turnover * slippage_bps_per_side / 10_000.0
    net_pnl = gross_pnl - fee_cost - slippage_cost
    net_r = net_pnl / risk
    return {
        "status": "CLOSED",
        "side": side,
        "entry_time_ms": int(entry_bar["open_time_ms"]),
        "exit_time_ms": int(mark_bars[last_index]["close_time_ms"]),
        "entry_mark": entry,
        "exit_mark": float(exit_price),
        "stop_loss": stop,
        "take_profit": target,
        "risk_per_btc": risk,
        "risk_pct": 100.0 * risk / entry,
        "gross_pnl_per_btc": gross_pnl,
        "gross_r": gross_r,
        "fee_cost_per_btc_assumed": fee_cost,
        "slippage_cost_per_btc_assumed": slippage_cost,
        "net_pnl_per_btc_assumed": net_pnl,
        "net_r_assumed": net_r,
        "exit_reason": exit_reason,
        "bars_held": last_index - entry_index + 1,
        "fee_bps_per_side_assumed": fee_bps_per_side,
        "slippage_bps_per_side_assumed": slippage_bps_per_side,
    }


def _candidate_side(name, one, four):
    breakout = one["close"] > one["don_high20"] if one["don_high20"] is not None else False
    breakdown = one["close"] < one["don_low20"] if one["don_low20"] is not None else False
    ema4 = (
        "BULLISH" if four["ema20"] is not None and four["ema50"] is not None
        and four["ema20"] > four["ema50"]
        else "BEARISH" if four["ema20"] is not None and four["ema50"] is not None
        and four["ema20"] < four["ema50"]
        else "NEUTRAL"
    )
    if name == "donchian20":
        return "LONG" if breakout else "SHORT" if breakdown else None
    if name == "momentum_breakout":
        roc = four["roc6"]
        if breakout and roc is not None and roc > 0:
            return "LONG"
        if breakdown and roc is not None and roc < 0:
            return "SHORT"
        return None
    if name == "ema4h_rsi65":
        rsi = one["rsi14"]
        if ema4 == "BULLISH" and rsi is not None and rsi >= 65:
            return "LONG"
        if ema4 == "BEARISH" and rsi is not None and rsi <= 35:
            return "SHORT"
        return None
    raise ValueError(f"unknown candidate: {name}")


def _summary(trades, counters, target_r):
    closed = [row for row in trades if row["status"] == "CLOSED"]
    if not closed:
        return {
            **counters,
            "target_r": target_r,
            "trades_closed": 0,
            "win_rate_net_assumed": None,
            "mean_gross_r": None,
            "mean_net_r_assumed": None,
            "max_drawdown_net_r_assumed": None,
            "trades": [],
        }
    net_values = [row["net_r_assumed"] for row in closed]
    gross_values = [row["gross_r"] for row in closed]
    equity = peak = max_drawdown = 0.0
    for value in net_values:
        equity += value
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, peak - equity)
    reasons = {}
    for row in closed:
        reasons[row["exit_reason"]] = reasons.get(row["exit_reason"], 0) + 1
    return {
        **counters,
        "target_r": target_r,
        "trades_closed": len(closed),
        "win_rate_net_assumed": sum(value > 0 for value in net_values) / len(net_values),
        "mean_gross_r": sum(gross_values) / len(gross_values),
        "mean_net_r_assumed": sum(net_values) / len(net_values),
        "total_net_r_assumed": sum(net_values),
        "max_drawdown_net_r_assumed": max_drawdown,
        "exit_reason_counts": reasons,
        "trades": closed,
    }


def run_execution_replay(
    last_price_dir,
    mark_price_dir,
    *,
    atr_buffer=0.25,
    fee_bps_per_side=5.0,
    slippage_bps_per_side=2.0,
):
    """Simulate fixed candidate entries on validation opportunities in first 80%.

    The first 80% of last-trade forecast opportunities are split chronologically
    75/25; only the latter validation segment is simulated. The last 20% of the
    archive is excluded, but it is not a blind holdout because prior analysis
    already inspected that full history. Mark Price is the only execution source.
    """
    root = Path(last_price_dir)
    mark_root = Path(mark_price_dir)
    candles15 = _load_timeframe(root, "15m")
    candles1 = add_features(_load_timeframe(root, "1h"), "1h")
    candles4 = add_features(_load_timeframe(root, "4h"), "4h")
    mark = load_mark_price_csv(
        mark_root / "binance_btcusdt_mark_15m.csv", "15m", allow_gaps=True
    )
    mark_opens = [int(row["open_time_ms"]) for row in mark]
    closes1 = [int(row["close_time_ms"]) for row in candles1]
    closes4 = [int(row["close_time_ms"]) for row in candles4]
    mark_gaps = describe_mark_price_gaps(mark, "15m")

    data_cutoff_index = int(len(candles15) * 0.80) - 1
    data_cutoff_time = int(candles15[data_cutoff_index]["close_time_ms"])
    opportunities_by_horizon = {}
    for horizon in (1, 4, 12):
        origins = []
        for index15 in range(0, data_cutoff_index + 1, horizon * 4):
            origin_time = int(candles15[index15]["close_time_ms"])
            if origin_time + horizon * HOUR_MS > data_cutoff_time:
                continue
            i1 = bisect.bisect_right(closes1, origin_time) - 1
            i4 = bisect.bisect_right(closes4, origin_time) - 1
            if i1 < 60 or i4 < 60:
                continue
            origins.append((index15, i1, i4, origin_time))
        if len(origins) < 100:
            raise ValueError(f"too few execution opportunities for {horizon}h")
        split = int(len(origins) * 0.75)
        opportunities_by_horizon[horizon] = {
            "train_count": split,
            "validation": origins[split:],
        }

    results = {}
    candidates = ("donchian20", "momentum_breakout", "ema4h_rsi65")
    for horizon, split_data in opportunities_by_horizon.items():
        horizon_report = {
            "opportunity_count_first_80pct": split_data["train_count"] + len(split_data["validation"]),
            "validation_opportunities": len(split_data["validation"]),
            "validation_start_ms": split_data["validation"][0][3],
            "validation_end_ms": split_data["validation"][-1][3],
            "candidate_results": {},
        }
        for candidate in candidates:
            signals = []
            no_swing = missing_entry = data_gap = no_horizon = 0
            for index15, i1, i4, origin_time in split_data["validation"]:
                one, four = candles1[i1], candles4[i4]
                side = _candidate_side(candidate, one, four)
                if side is None:
                    continue
                atr = one["atr14"]
                if atr is None or atr <= 0:
                    no_swing += 1
                    continue
                expected_entry_time = origin_time + 1
                mark_index = bisect.bisect_left(mark_opens, expected_entry_time)
                if mark_index >= len(mark) or mark_opens[mark_index] != expected_entry_time:
                    missing_entry += 1
                    continue
                plan = make_structure_plan(
                    candles1[max(0, i1 - 120 + 1):i1 + 1],
                    float(mark[mark_index]["open"]),
                    side,
                    float(atr),
                    atr_buffer,
                )
                if plan is None:
                    no_swing += 1
                    continue
                signals.append({
                    "origin_time": origin_time,
                    "signal_side": side,
                    "entry_index": mark_index,
                    "plan": plan,
                    "i1": i1,
                    "i4": i4,
                })

            candidate_report = {
                "signal_count": len(signals),
                "opportunities_without_swing_plan": no_swing,
                "missing_entry_mark": missing_entry,
                "validation_signal_rate": (
                    len(signals) / len(split_data["validation"])
                    if split_data["validation"] else None
                ),
                "targets": {},
            }
            for multiple in TARGET_R_MULTIPLES:
                trades = []
                counters = {
                    "signals": len(signals),
                    "no_entry_mark": 0,
                    "incomplete_data_gap": 0,
                    "no_horizon_mark": 0,
                    "invalid_risk": 0,
                }
                for signal in signals:
                    result = simulate_mark_trade(
                        mark,
                        entry_index=signal["entry_index"],
                        signal_close_time_ms=signal["origin_time"],
                        horizon_hours=horizon,
                        plan=signal["plan"],
                        target_r=multiple,
                        fee_bps_per_side=fee_bps_per_side,
                        slippage_bps_per_side=slippage_bps_per_side,
                        mark_opens=mark_opens,
                    )
                    if result["status"] != "CLOSED":
                        if result["status"] == "INCOMPLETE_DATA_GAP":
                            counters["incomplete_data_gap"] += 1
                        elif result["status"] == "NO_HORIZON_MARK":
                            counters["no_horizon_mark"] += 1
                        elif result["status"] == "MISSING_ENTRY_MARK":
                            counters["no_entry_mark"] += 1
                        else:
                            counters["invalid_risk"] += 1
                    trades.append(result)
                candidate_report["targets"][f"{int(multiple)}R"] = _summary(
                    trades, counters, multiple
                )
            horizon_report["candidate_results"][candidate] = candidate_report
        results[f"{horizon}h"] = horizon_report

    return {
        "symbol": "BTCUSDT",
        "signal_source": "binance_usdm_last_trade_ohlc",
        "execution_source": "binance_usdm_mark_price_ohlc",
        "mark_price_bar_count": len(mark),
        "mark_price_gap_windows": mark_gaps,
        "data_cutoff_ms": data_cutoff_time,
        "partition": (
            "First 80% only; 75/25 chronological opportunity split; simulate only validation slice. "
            "Previously inspected overall history means this is not a blind holdout."
        ),
        "stop_rule": "Nearest confirmed 1h swing low/high +/- 0.25 * ATR(1h)",
        "targets": "Independent full-exit 1R / 2R / 3R scenarios",
        "execution_rules": {
            "entry": "First mark-price 15m open exactly one millisecond after signal candle close",
            "intrabar_collision": "If stop and target are both touched in one OHLC bar, assume stop first",
            "stop_gap": "If bar opens through stop, fill at worse opening mark",
            "target_gap": "Favorable target gap fills conservatively at target price",
            "unresolved_mark_gap": "Skip trade and count as incomplete; never bridge a missing bar",
        },
        "cost_scenarios": {
            "fee_bps_per_side_assumed": fee_bps_per_side,
            "slippage_bps_per_side_assumed": slippage_bps_per_side,
            "funding": "NOT INCLUDED; Binance funding history not sourced in this lab",
        },
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--last-price-dir", default="data/btc_usdm_history")
    parser.add_argument("--mark-price-dir", default="data/btc_usdm_mark_price_history")
    parser.add_argument("--atr-buffer", type=float, default=0.25)
    parser.add_argument("--fee-bps-per-side", type=float, default=5.0)
    parser.add_argument("--slippage-bps-per-side", type=float, default=2.0)
    parser.add_argument("--output", default="reports/btc_mark_price_execution_replay.json")
    args = parser.parse_args()
    report = run_execution_replay(
        args.last_price_dir,
        args.mark_price_dir,
        neutral_multiple=args.neutral_multiple,
        atr_buffer=args.atr_buffer,
        fee_bps_per_side=args.fee_bps_per_side,
        slippage_bps_per_side=args.slippage_bps_per_side,
    )
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    for horizon, item in report["results"].items():
        print(f"\n{horizon}: validation opportunities={item['validation_opportunities']}")
        for name, result in item["candidate_results"].items():
            for target, score in result["targets"].items():
                print(
                    f"{name} {target}: n={score['trades_closed']} "
                    f"netR={score['mean_net_r_assumed']} "
                    f"win={score['win_rate_net_assumed']} "
                    f"gaps={score['incomplete_data_gap']}"
                )
    print(f"Report: {output}")


if __name__ == "__main__":
    main()
