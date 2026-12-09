#!/usr/bin/env python3
"""Research-only XT strategy experiments. No orders and no live-engine changes."""
import argparse
import csv
import json
import os
from bisect import bisect_left
from datetime import datetime, timezone

import futures_alerts as fa
from xt_fee_schedule import load_fee_schedule, fee_for_symbol
from xt_funding_history import fetch_funding_universe
import backtest_xt as bt


def adx(candles, period=14):
    if len(candles) < period * 2 + 1:
        return None
    tr, plus_dm, minus_dm = [], [], []
    for prev, cur in zip(candles, candles[1:]):
        up = cur["high"] - prev["high"]
        down = prev["low"] - cur["low"]
        plus_dm.append(up if up > down and up > 0 else 0.0)
        minus_dm.append(down if down > up and down > 0 else 0.0)
        tr.append(max(cur["high"] - cur["low"],
                      abs(cur["high"] - prev["close"]),
                      abs(cur["low"] - prev["close"])))
    def wilder(values):
        result = sum(values[:period])
        out = [result]
        for value in values[period:]:
            result = result - result / period + value
            out.append(result)
        return out
    trs, pds, mds = wilder(tr), wilder(plus_dm), wilder(minus_dm)
    dx = []
    for t, p, m in zip(trs, pds, mds):
        if t <= 0:
            dx.append(0.0)
        else:
            pdi, mdi = 100 * p / t, 100 * m / t
            dx.append(100 * abs(pdi - mdi) / (pdi + mdi) if pdi + mdi else 0.0)
    if len(dx) < period:
        return None
    value = sum(dx[:period]) / period
    for item in dx[period:]:
        value = (value * (period - 1) + item) / period
    return value


def atr(candles, period=14):
    if len(candles) < period + 1:
        return None
    trs = [max(c["high"] - c["low"],
               abs(c["high"] - candles[i - 1]["close"]),
               abs(c["low"] - candles[i - 1]["close"]))
           for i, c in enumerate(candles) if i > 0]
    value = sum(trs[:period]) / period
    for item in trs[period:]:
        value = (value * (period - 1) + item) / period
    return value


def ema(values, period=20):
    return fa.calc_ema(values, period) if values else 0.0


def add_context(candidate, rows):
    trigger_ms = candidate["trigger_ms"]
    history = [r for r in rows if r["time"] <= trigger_ms]
    hourly = bt.resample_1h(rows)
    closed_hourly = [r for r in hourly if r["time"] + 3_600_000 <= trigger_ms + bt.IV]
    candidate = dict(candidate)
    candidate["adx_1h"] = adx(closed_hourly[-80:])
    candidate["atr_15m"] = atr(history[-60:])
    candidate["ema20_15m"] = ema([r["close"] for r in history[-60:]], 20)
    candidate["trigger_close"] = history[-1]["close"] if history else candidate["entry"]
    return candidate


def pullback_entry(candidate, rows, max_wait=4, tolerance_atr=0.25):
    """Touch EMA20 then close back with trend; enter next bar open (no look-ahead)."""
    start = next((i for i, r in enumerate(rows) if r["time"] == candidate["entry_ms"]), None)
    if start is None:
        return None
    side = candidate["side"]
    e20, a = candidate.get("ema20_15m"), candidate.get("atr_15m")
    if not e20 or not a or a <= 0:
        return None
    for i in range(start, min(len(rows) - 1, start + max_wait)):
        c = rows[i]
        if side == "LONG":
            touched = c["low"] <= e20 + tolerance_atr * a
            reclaimed = c["close"] > e20 and c["close"] > c["open"]
        else:
            touched = c["high"] >= e20 - tolerance_atr * a
            reclaimed = c["close"] < e20 and c["close"] < c["open"]
        if touched and reclaimed:
            entry_bar = rows[i + 1]
            return {**candidate, "entry_ms": entry_bar["time"],
                    "entry": entry_bar["open"], "entry_type": "EMA20_PULLBACK",
                    "entry_signal_ms": c["time"]}
    return None



def replay_window(rows, start_ms, end_ms):
    """Slice sorted candles to the exact trade lifetime without scanning all future bars."""
    start = bisect_left(rows, int(start_ms), key=lambda row: row["time"])
    end = bisect_left(rows, int(end_ms), key=lambda row: row["time"])
    return rows[start:end]


def simulate_custom(candidate, rows, fee_rate, stop_atr_mult=1.5,
                    tp1_r=1.0, tp2_r=2.0, tp3_r=3.0,
                    tp1_fraction=0.5, move_be=True, trailing_after_tp2=False,
                    max_hold_hours=None, cost_multiplier=1.0,
                    funding_records=None, funding_coverage_complete=False,
                    tp_count=3, min_stop_pct=0.0, exit_policy=None,
                    structural_stop_price=None, target_prices=None):
    entry, side = float(candidate["entry"]), candidate["side"]
    a = candidate.get("atr_15m") or atr([r for r in rows if r["time"] <= candidate["trigger_ms"]][-60:])
    if not a or a <= 0:
        return None
    sign = 1 if side == "LONG" else -1
    if structural_stop_price is not None:
        sl = float(structural_stop_price)
        distance = (entry - sl) if side == "LONG" else (sl - entry)
        if distance <= 0:
            return None
    else:
        distance = stop_atr_mult * a
        sl = entry - sign * distance
    stop_pct = distance / entry
    if stop_pct >= 0.5 or stop_pct + 1e-12 < float(min_stop_pct):
        return None
    if tp_count not in (2, 3):
        raise ValueError("tp_count must be 2 or 3")
    if exit_policy is None:
        exit_policy = "be_after_tp1" if move_be else "no_be"
    if exit_policy not in ("be_after_tp1", "be_after_tp2", "no_be"):
        raise ValueError("invalid exit_policy")
    if exit_policy == "be_after_tp2" and tp_count != 3:
        raise ValueError("be_after_tp2 requires three targets so runner remains after TP2")
    target_rs = (tp1_r, tp2_r) if tp_count == 2 else (tp1_r, tp2_r, tp3_r)
    if target_prices is not None:
        targets = [float(x) for x in target_prices]
        if len(targets) != tp_count or any(sign * (x-entry) <= 0 for x in targets):
            return None
        if any(sign * (targets[i+1]-targets[i]) <= 0 for i in range(len(targets)-1)):
            return None
        target_rs = tuple(abs(x-entry)/distance for x in targets)
    else:
        targets = [entry + sign * distance * x for x in target_rs]
    fractions = (tp1_fraction, 1.0 - tp1_fraction) if tp_count == 2 else (
        tp1_fraction, (1.0 - tp1_fraction) / 2, (1.0 - tp1_fraction) / 2)
    remaining, realized, stage = 1.0, 0.0, 0
    cost_multiplier = float(cost_multiplier)
    if cost_multiplier <= 0:
        raise ValueError("cost_multiplier must be positive")
    fee_rate_total = (2.0 * fee_rate + fa.SLIPPAGE_RESERVE * 2) * cost_multiplier
    fee_rate_roundtrip = 2.0 * fee_rate * cost_multiplier
    slippage_rate_roundtrip = 2.0 * fa.SLIPPAGE_RESERVE * cost_multiplier
    funding_rate_reserve = fa.FUNDING_RESERVE * cost_multiplier
    funding_events = sorted(funding_records or [], key=lambda x: x.get("time", 0))
    use_historical_funding = bool(funding_coverage_complete and funding_records is not None)
    funding_cost_r = 0.0
    funding_index = 0
    close_ms = None
    reason = "TIME_EXIT"
    exit_value = None
    hold_hours = fa.MAX_HOLD_HOURS if max_hold_hours is None else float(max_hold_hours)
    end_ms = candidate["entry_ms"] + hold_hours * 3_600_000
    future = replay_window(rows, candidate["entry_ms"], end_ms)
    for c in future:
        if c["time"] >= end_ms:
            break
        if use_historical_funding:
            while funding_index < len(funding_events) and funding_events[funding_index]["time"] <= c["time"]:
                event = funding_events[funding_index]
                if candidate["entry_ms"] < event["time"] and event["time"] <= end_ms:
                    # XT historical funding is an observed cash flow, not an execution-cost assumption.
                    # Stress multipliers apply to fees/slippage and configured reserve fallback only.
                    funding_cost_r += sign * float(event["funding_rate"]) * float(c["open"]) * remaining / distance
                funding_index += 1
        hi, lo = c["high"], c["low"]
        stop_hit = lo <= sl if side == "LONG" else hi >= sl
        if stop_hit:
            px = min(sl, c["open"]) if side == "LONG" else max(sl, c["open"])
            realized += remaining * (sign * (px - entry) / distance)
            remaining = 0.0
            if stage == 0:
                reason = "SL"
            elif exit_policy == "be_after_tp1":
                reason = "BE_STOP"
            elif exit_policy == "be_after_tp2" and stage >= 2:
                reason = "TP1_LOCK_STOP"
            else:
                reason = "POST_TP1_FULL_SL"
            close_ms, exit_value = c["time"], px
            break
        while stage < len(targets):
            target = targets[stage]
            hit = hi >= target if side == "LONG" else lo <= target
            if not hit:
                break
            fraction = min(fractions[stage], remaining)
            realized += fraction * (sign * (target - entry) / distance)
            remaining -= fraction
            stage += 1
            if stage == 1 and exit_policy == "be_after_tp1":
                sl = entry + sign * (fee_rate_total * entry)
            elif stage == 2 and exit_policy == "be_after_tp2":
                sl = targets[0]
            elif stage == 2 and trailing_after_tp2:
                sl = targets[0]
            if stage == len(targets) or remaining <= 1e-9:
                remaining = 0.0
                close_ms, reason, exit_value = c["time"], f"TP{stage}", target
                break
            # Conservative OHLC handling: if a stop activated by this TP is
            # also touched in this candle, close the remainder at that stop.
            tightened_stop_hit = lo <= sl if side == "LONG" else hi >= sl
            if tightened_stop_hit and stage > 0:
                realized += remaining * (sign * (sl - entry) / distance)
                remaining = 0.0
                reason = ("BE_STOP" if exit_policy == "be_after_tp1" and stage >= 1
                          else "TP1_LOCK_STOP" if exit_policy == "be_after_tp2" and stage >= 2
                          else "POST_TP1_FULL_SL")
                close_ms, exit_value = c["time"], sl
                break
        if close_ms is not None:
            break
    if close_ms is None:
        if not future or future[-1]["time"] + bt.IV < end_ms:
            return None
        last = future[-1]
        realized += remaining * (sign * (last["close"] - entry) / distance)
        close_ms, exit_value = last["time"] + bt.IV, last["close"]
    fee_cost_r = fee_rate_roundtrip * entry / distance
    slippage_cost_r = slippage_rate_roundtrip * entry / distance
    if use_historical_funding:
        funding_applied_r = funding_cost_r
        funding_reserve_r = 0.0
    else:
        funding_applied_r = funding_rate_reserve * entry / distance
        funding_reserve_r = funding_applied_r
    fee_r = fee_cost_r + slippage_cost_r + funding_applied_r
    net = realized - fee_r
    return {
        "symbol": candidate["symbol"], "side": side, "entry_type": candidate.get("entry_type", "NEXT_OPEN"),
        "trigger_ms": candidate["trigger_ms"], "entry_ms": candidate["entry_ms"],
        "close_ms": close_ms, "entry": entry, "exit": exit_value, "exit_reason": reason,
        "r_gross": realized, "fee_r": fee_r, "r_net": net,
        "fee_cost_r": fee_cost_r, "slippage_cost_r": slippage_cost_r,
        "funding_reserve_r": funding_reserve_r, "funding_cost_r": funding_applied_r,
        "funding_source": "historical_xt" if use_historical_funding else "configured_reserve",
        "cost_multiplier": cost_multiplier,
        "adx_1h": candidate.get("adx_1h"), "atr_pct": 100 * a / entry,
        "stop_atr_mult": stop_atr_mult, "stop_pct": stop_pct,
        "min_stop_pct": float(min_stop_pct), "tp_count": tp_count,
        "tp1_r": target_rs[0], "tp2_r": target_rs[1], "tp3_r": target_rs[2] if len(target_rs)>2 else None,
        "tp1_fraction": tp1_fraction, "move_be": exit_policy == "be_after_tp1",
        "exit_policy": exit_policy, "trailing_after_tp2": trailing_after_tp2,
    }


def summarize(trades, start_ms, end_ms):
    def stats(rows):
        result = bt.metrics(rows)
        if not rows:
            return {**result, "avg_taker_fee_r": 0.0, "avg_slippage_r": 0.0,
                    "avg_funding_r": 0.0, "cost_to_gross_win": None,
                    "early_stop_out_rate_pct": 0.0, "be_exit_rate_pct": 0.0}
        n = len(rows)
        costs = sum(float(t.get("fee_r", 0.0)) for t in rows)
        gross_wins = sum(max(0.0, float(t.get("r_gross", 0.0))) for t in rows)
        return {**result,
            "avg_taker_fee_r": round(sum(float(t.get("fee_cost_r", 0.0)) for t in rows) / n, 4),
            "avg_slippage_r": round(sum(float(t.get("slippage_cost_r", 0.0)) for t in rows) / n, 4),
            "avg_funding_r": round(sum(float(t.get("funding_cost_r", 0.0)) for t in rows) / n, 4),
            "cost_to_gross_win": round(costs / gross_wins, 4) if gross_wins > 0 else None,
            "early_stop_out_rate_pct": round(100 * sum(
                t.get("exit_reason") == "SL" and
                0 <= t.get("close_ms", 0) - t.get("entry_ms", 0) <= 3 * bt.IV
                for t in rows) / n, 2),
            "be_exit_rate_pct": round(100 * sum(t.get("exit_reason") == "BE_STOP" for t in rows) / n, 2),
            "post_tp1_be_count": sum(t.get("exit_reason") == "BE_STOP" for t in rows),
            "post_tp1_full_sl_count": sum(t.get("exit_reason") == "POST_TP1_FULL_SL" for t in rows)}
    split = start_ms + int((end_ms - start_ms) * 0.6)
    selected = bt.non_overlapping(trades)
    oos = [t for t in selected if t["entry_ms"] >= split]
    capped = bt.portfolio_filter(oos, CANDLES, max_positions=fa.MAX_FULL_RISK_POSITIONS)
    return {"all": stats(selected), "train": stats([t for t in selected if t["entry_ms"] < split]),
            "out_of_sample": stats(oos), "oos_corr_capped": stats(capped)}


CANDLES = {}


def run(days=90, symbols_count=50, out="reports/strategy_experiments.json",
        csv_path="reports/strategy_experiments.csv"):
    global CANDLES
    fa.COINGLASS_MARKET_MAP, fa.TABDEAL_MARKET_MAP = {}, {}
    end_ms = fa.now_ms()
    start_ms = end_ms - max(60, days) * 86_400_000
    symbols = fa.get_liquid_symbols(symbols_count)
    if "btc_usdt" not in symbols:
        symbols = ["btc_usdt"] + symbols[:-1]
    def download(sym):
        return sym, bt.fetch_klines_range(sym, start_ms - 120 * bt.IV, end_ms)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=4) as pool:
        CANDLES = dict(pool.map(download, symbols))
    btc = CANDLES.get("btc_usdt", [])
    if len(btc) < 300:
        raise SystemExit("Insufficient XT BTC history")
    raw_candidates = []
    candidates = []
    candidate_generation_diagnostics = {"totals": {}, "by_symbol": {}}
    for sym, rows in CANDLES.items():
        if len(rows) < 500:
            continue
        symbol_diagnostics = {}
        symbol_candidates = bt.candidate_signals(sym, rows, btc, diagnostics=symbol_diagnostics)
        candidate_generation_diagnostics["by_symbol"][sym] = symbol_diagnostics
        bt.merge_candidate_diagnostics(candidate_generation_diagnostics["totals"], symbol_diagnostics)
        candidate_generation_diagnostics["totals"]["symbols_scanned"] = int(
            candidate_generation_diagnostics["totals"].get("symbols_scanned", 0)
        ) + 1
        if symbol_candidates:
            candidate_generation_diagnostics["totals"]["symbols_with_candidates"] = int(
                candidate_generation_diagnostics["totals"].get("symbols_with_candidates", 0)
            ) + 1
        raw_candidates.extend(symbol_candidates)
        for raw in symbol_candidates:
            if not raw["soft_rejects"] and raw["trigger_ms"] >= start_ms:
                candidates.append(add_context(raw, rows))
    fees, fee_diagnostics = load_fee_schedule(fa, CANDLES.keys())
    funding_records, funding_diagnostics = fetch_funding_universe(fa, CANDLES.keys(), start_ms, end_ms)

    variants = {}
    cost_multipliers = (1.0, 1.5, 2.0)

    def add(name, candidate, rows, fee, **kwargs):
        symbol = candidate["symbol"]
        funding_diag = funding_diagnostics["per_symbol"].get(symbol, {})
        for multiplier in cost_multipliers:
            trade = simulate_custom(
                candidate, rows, fee, cost_multiplier=multiplier,
                funding_records=funding_records.get(symbol, []),
                funding_coverage_complete=funding_diag.get("coverage_complete", False),
                **kwargs,
            )
            variant_name = name if multiplier == 1.0 else f"{name}__COST_{multiplier:.1f}x"
            if trade:
                variants.setdefault(variant_name, []).append(trade)

    for c in candidates:
        rows, fee = CANDLES[c["symbol"]], fee_for_symbol(c["symbol"], fees, fa.TAKER_FEE)
        # Controlled A/B matrix: same accepted signal stream and ATR stop.
        add("A0_baseline", c, rows, fee, stop_atr_mult=1.5,
            tp1_r=1.2, tp2_r=2.5, tp3_r=4.0, tp_count=3)
        add("B1_min_stop_0.8pct", c, rows, fee, stop_atr_mult=1.5,
            tp1_r=1.2, tp2_r=2.5, tp3_r=4.0, tp_count=3, min_stop_pct=0.008)
        add("B1_min_stop_0.6pct_sensitivity", c, rows, fee, stop_atr_mult=1.5,
            tp1_r=1.2, tp2_r=2.5, tp3_r=4.0, tp_count=3, min_stop_pct=0.006)
        # Factorial test: fixed 1.2/2.5/4R ladder (50/25/25), crossing
        # MIN_STOP_PCT OFF/0.8% with all three independent exit policies.
        for stop_label, min_stop in (("OFF", 0.0), ("ON_0.8pct", 0.008)):
            for policy in ("be_after_tp1", "be_after_tp2", "no_be"):
                add(f"BE_FACTORIAL_{stop_label}_{policy}", c, rows, fee,
                    stop_atr_mult=1.5, tp1_r=1.2, tp2_r=2.5, tp3_r=4.0,
                    tp_count=3, tp1_fraction=0.5, min_stop_pct=min_stop,
                    exit_policy=policy)
        add("baseline_ATR1.5_TP1.2_2.5_4_BE", c, rows, fee,
            stop_atr_mult=1.5, tp1_r=1.2, tp2_r=2.5, tp3_r=4.0)
        if c.get("adx_1h") is not None and c["adx_1h"] >= 20:
            add("ADX20_ATR1.5_TP1_BE", c, rows, fee, stop_atr_mult=1.5)
        if c.get("adx_1h") is not None and c["adx_1h"] >= 25:
            add("ADX25_ATR1.5_TP1_BE", c, rows, fee, stop_atr_mult=1.5)
        add("ATR1.0_TP1_BE", c, rows, fee, stop_atr_mult=1.0)
        add("ATR1.5_TP1_BE", c, rows, fee, stop_atr_mult=1.5)
        add("ATR2.0_TP1_BE", c, rows, fee, stop_atr_mult=2.0)
        pb = pullback_entry(c, rows)
        if pb:
            pb = dict(pb)
            pb["atr_15m"] = atr([r for r in rows if r["time"] <= pb["entry_signal_ms"]][-60:])
            add("EMA20_PULLBACK_ATR1.5_TP1_BE", pb, rows, fee, stop_atr_mult=1.5)
            if pb.get("adx_1h") is not None and pb["adx_1h"] >= 20:
                add("ADX20_EMA20_PULLBACK_ATR1.5_TP1_BE", pb, rows, fee, stop_atr_mult=1.5)
            if pb.get("adx_1h") is not None and pb["adx_1h"] >= 25:
                add("ADX25_EMA20_PULLBACK_ATR2_TP1_BE", pb, rows, fee, stop_atr_mult=2.0)

    results = {name: summarize(trades, start_ms, end_ms) for name, trades in variants.items()}
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "exchange": "XT USDT-M public futures",
        "period_days": days, "fee_schedule": fee_diagnostics,
        "funding_history": funding_diagnostics, "symbols_requested": symbols_count,
        "cost_sensitivity_multipliers": list(cost_multipliers),
        "symbols_downloaded": len(CANDLES),
        "raw_structural_candidates": len(raw_candidates),
        "base_gate_candidates": len(candidates),
        "candidate_count": len(candidates),
        "candidate_generation_diagnostics": candidate_generation_diagnostics,
        "variants": results,
        "derivatives_data": {
            "open_interest": "not included: XT endpoint documentation indicates signed request headers; no private credentials used",
            "funding_history": "public XT funding records are cursor-paginated and applied at event timestamps when symbol coverage is complete; configured reserve is used otherwise",
            "spread_depth": "not included historically: XT depth endpoint is a current order-book snapshot, not historical L2",
            "next_step": "start timestamped snapshot collection; do not backfill current values into historical candles",
        },
        "limitations": [
            "Research only; no live engine thresholds or order execution changed.",
            "ADX is calculated from closed 1h bars only.",
            "Pullback waits up to four 15m candles for an EMA20 touch and directional reclaim; entry is next candle open.",
            "ATR stops and TP/BE/trailing variants are simulated with conservative stop-first intrabar ordering.",
            "Costs use XT contract taker fees on both sides, two-sided slippage reserve, and timestamped historical funding where coverage is complete; reserve fallback is used otherwise. Historical fill/L2 slippage remains unavailable.",
            "Current XT symbol universe can create survivorship bias.",
        ],
    }
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    os.makedirs(os.path.dirname(csv_path) or ".", exist_ok=True)
    fields = sorted({k for rows in variants.values() for row in rows for k in row})
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["variant"] + fields)
        writer.writeheader()
        for name, rows in variants.items():
            for row in rows:
                writer.writerow({"variant": name, **row})
    print(json.dumps({"candidate_count": len(candidates), "variants": results,
                      "report": out, "csv": csv_path}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--symbols", type=int, default=50)
    parser.add_argument("--out", default="reports/strategy_experiments.json")
    parser.add_argument("--csv", default="reports/strategy_experiments.csv")
    args = parser.parse_args()
    run(args.days, args.symbols, args.out, args.csv)
