#!/usr/bin/env python3
"""Combined, mutually exclusive XT backtest of S/R reaction, breakout-retest and independent OB.

Research-only. The three methods share one symbol-level position allocator and one
portfolio cap. All signals use closed bars; entries are at the following 15m open.
"""
import argparse
import bisect
import csv
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import futures_alerts as fa
import backtest_xt as bt
import strategy_experiments as se
from xt_fee_schedule import load_fee_schedule, fee_for_symbol
from xt_funding_history import fetch_funding_universe

IV = bt.IV
HOUR = 3_600_000
DAY = 86_400_000
METHOD_PRIORITY = {
    "SR_REACTION": 0,
    "BREAKOUT_RETEST": 1,
    "ORDER_BLOCK": 2,
}
TARGET_RS = (1.0, 1.5, 2.0)
COSTS = (1.0, 1.5)


def atr_series(rows, period=14):
    out = [None] * len(rows)
    if len(rows) < period + 1:
        return out
    tr = []
    for i in range(1, len(rows)):
        c, p = rows[i], rows[i - 1]
        tr.append(max(c["high"] - c["low"],
                      abs(c["high"] - p["close"]),
                      abs(c["low"] - p["close"])))
    value = sum(tr[:period]) / period
    out[period] = value
    for j in range(period, len(tr)):
        value = (value * (period - 1) + tr[j]) / period
        out[j + 1] = value
    return out


def confirmed_pivots(rows, left=2, right=2):
    """Map each pivot to the bar on which its right-side confirmation closes."""
    highs, lows = {}, {}
    for p in range(left, len(rows) - right):
        window = rows[p-left:p+right+1]
        if rows[p]["high"] == max(x["high"] for x in window):
            highs[p + right] = (p, rows[p]["high"])
        if rows[p]["low"] == min(x["low"] for x in window):
            lows[p + right] = (p, rows[p]["low"])
    return highs, lows


def _make_candidate(symbol, rows, i, side, strategy, stop, atr15, level_time=None, extra=None):
    if i < 0 or i + 1 >= len(rows) or atr15 is None or atr15 <= 0:
        return None
    entry_bar = rows[i + 1]
    entry = float(entry_bar["open"])
    distance = entry - stop if side == "LONG" else stop - entry
    if distance <= 0 or distance / entry > 0.08:
        return None
    trigger_ms = int(rows[i]["time"] + IV)
    candidate = {
        "symbol": symbol, "side": side, "strategy": strategy,
        "strategy_priority": METHOD_PRIORITY[strategy],
        "trigger_ms": trigger_ms, "entry_ms": int(entry_bar["time"]),
        "entry_idx": i + 1, "entry": entry, "sl": float(stop),
        "atr_15m": float(atr15), "level_time_ms": level_time,
    }
    candidate.update(extra or {})
    candidate["signal_id"] = (
        f"{symbol}|{strategy}|{side}|{trigger_ms}|{candidate.get('level_time_ms') or 0}"
        f"|{candidate.get('ob_available_ms') or 0}|{candidate.get('break_ms') or 0}"
    )
    return candidate


def sr_reaction_signals(symbol, rows, hourly):
    """Reaction to latest confirmed 1h support/resistance, one use per pivot."""
    h_high, h_low = confirmed_pivots(hourly, 2, 2)
    h_atr = atr_series(hourly, 14)
    h_ends = [x["time"] + HOUR for x in hourly]
    last_hi = last_lo = None
    used = set()
    out = []
    m_atr = atr_series(rows, 14)
    hi_cursor = -1
    for i in range(60, len(rows) - 1):
        decision_ms = rows[i]["time"] + IV
        while hi_cursor + 1 < len(h_ends) and h_ends[hi_cursor + 1] <= decision_ms:
            hi_cursor += 1
            if hi_cursor in h_high:
                last_hi = (h_high[hi_cursor][1], hourly[h_high[hi_cursor][0]]["time"])
            if hi_cursor in h_low:
                last_lo = (h_low[hi_cursor][1], hourly[h_low[hi_cursor][0]]["time"])
        if hi_cursor < 14 or h_atr[hi_cursor] is None or m_atr[i] is None:
            continue
        a = h_atr[hi_cursor]
        c = rows[i]
        width_floor = max(0.15 * a, c["close"] * 0.0005)
        width = min(width_floor, c["close"] * 0.01)
        if last_lo:
            level, pivot_ms = last_lo
            key = ("LONG", pivot_ms)
            if key not in used:
                zone_lo, zone_hi = level - width, level + width
                touched = c["low"] <= zone_hi and c["high"] >= zone_lo
                confirmed = c["close"] > level + 0.15 * width and c["close"] > c["open"]
                if touched and confirmed:
                    candidate = _make_candidate(
                        symbol, rows, i, "LONG", "SR_REACTION",
                        zone_lo - 0.25 * a, m_atr[i], pivot_ms,
                        {"zone_low": zone_lo, "zone_high": zone_hi, "setup": "confirmed_1h_support_rejection"},
                    )
                    if candidate:
                        out.append(candidate)
                        used.add(key)
        if last_hi:
            level, pivot_ms = last_hi
            key = ("SHORT", pivot_ms)
            if key not in used:
                zone_lo, zone_hi = level - width, level + width
                touched = c["low"] <= zone_hi and c["high"] >= zone_lo
                confirmed = c["close"] < level - 0.15 * width and c["close"] < c["open"]
                if touched and confirmed:
                    candidate = _make_candidate(
                        symbol, rows, i, "SHORT", "SR_REACTION",
                        zone_hi + 0.25 * a, m_atr[i], pivot_ms,
                        {"zone_low": zone_lo, "zone_high": zone_hi, "setup": "confirmed_1h_resistance_rejection"},
                    )
                    if candidate:
                        out.append(candidate)
                        used.add(key)
    return out


def breakout_retest_signals(symbol, rows, hourly):
    """15m close breaks a confirmed 1h level, then a later retest/continuation."""
    h_high, h_low = confirmed_pivots(hourly, 2, 2)
    h_atr = atr_series(hourly, 14)
    h_ends = [x["time"] + HOUR for x in hourly]
    last_hi = last_lo = None
    hi_cursor = -1
    pending = None
    out = []
    for i in range(60, len(rows) - 1):
        decision_ms = rows[i]["time"] + IV
        while hi_cursor + 1 < len(h_ends) and h_ends[hi_cursor + 1] <= decision_ms:
            hi_cursor += 1
            if hi_cursor in h_high:
                last_hi = (h_high[hi_cursor][1], hourly[h_high[hi_cursor][0]]["time"])
            if hi_cursor in h_low:
                last_lo = (h_low[hi_cursor][1], hourly[h_low[hi_cursor][0]]["time"])
        if hi_cursor < 14 or h_atr[hi_cursor] is None:
            continue
        c, prev = rows[i], rows[i - 1]
        a = h_atr[hi_cursor]
        width = min(max(0.15 * a, c["close"] * 0.0005), c["close"] * 0.01)
        if pending and i > pending["break_i"]:
            if i > pending["expiry_i"]:
                pending = None
            else:
                zlo, zhi = pending["zone_low"], pending["zone_high"]
                if pending["side"] == "LONG":
                    retest = c["low"] <= zhi and c["high"] >= zlo
                    continuation = c["close"] > zhi and c["close"] > c["open"]
                    stop = zlo - 0.25 * a
                else:
                    retest = c["high"] >= zlo and c["low"] <= zhi
                    continuation = c["close"] < zlo and c["close"] < c["open"]
                    stop = zhi + 0.25 * a
                if retest and continuation:
                    candidate = _make_candidate(
                        symbol, rows, i, pending["side"], "BREAKOUT_RETEST",
                        stop, se.atr(rows[max(0, i - 60):i + 1]),
                        pending["level_time_ms"],
                        {"zone_low": zlo, "zone_high": zhi, "setup": "15m_break_close_then_retest",
                         "break_ms": pending["break_ms"]},
                    )
                    if candidate:
                        out.append(candidate)
                    pending = None
                    continue
        if pending is None:
            if last_hi and prev["close"] <= last_hi[0] + width and c["close"] > last_hi[0] + width:
                level, pivot_ms = last_hi
                pending = {"side": "LONG", "zone_low": level - width, "zone_high": level + width,
                           "break_i": i, "expiry_i": i + 96, "level_time_ms": pivot_ms,
                           "break_ms": decision_ms}
            elif last_lo and prev["close"] >= last_lo[0] - width and c["close"] < last_lo[0] - width:
                level, pivot_ms = last_lo
                pending = {"side": "SHORT", "zone_low": level - width, "zone_high": level + width,
                           "break_i": i, "expiry_i": i + 96, "level_time_ms": pivot_ms,
                           "break_ms": decision_ms}
    return out


def order_blocks(hourly):
    """Create 1h OBs only after a confirmed swing break and >=2-bar displacement."""
    highs, lows = confirmed_pivots(hourly, 2, 2)
    a = atr_series(hourly, 14)
    last_hi = last_lo = None
    blocks = []
    for i in range(15, len(hourly)):
        if i in highs:
            last_hi = highs[i][1]
        if i in lows:
            last_lo = lows[i][1]
        if a[i] is None or a[i] <= 0:
            continue
        c, prev = hourly[i], hourly[i - 1]
        side = None
        if last_hi is not None and prev["close"] <= last_hi and c["close"] > last_hi:
            side = "LONG"
        elif last_lo is not None and prev["close"] >= last_lo and c["close"] < last_lo:
            side = "SHORT"
        if side is None:
            continue
        direction = 1 if side == "LONG" else -1
        start = i
        while start > 0:
            x = hourly[start]
            bullish = x["close"] > x["open"]
            bearish = x["close"] < x["open"]
            if (direction == 1 and bullish) or (direction == -1 and bearish):
                start -= 1
            else:
                break
        run_start = start + 1
        if i - run_start + 1 < 2 or run_start <= 0:
            continue
        displacement = sum(abs(hourly[j]["close"] - hourly[j]["open"]) for j in range(run_start, i + 1))
        if displacement <= 1.8 * a[i]:
            continue
        origin = hourly[run_start - 1]
        origin_is_opposite = (origin["close"] < origin["open"]) if side == "LONG" else (origin["close"] > origin["open"])
        if not origin_is_opposite:
            continue
        buffer = 0.25 * a[i]
        blocks.append({
            "side": side, "zone_low": float(origin["low"]), "zone_high": float(origin["high"]),
            "stop": float(origin["low"] - buffer if side == "LONG" else origin["high"] + buffer),
            "available_ms": int(c["time"] + HOUR), "origin_ms": int(origin["time"]),
            "break_ms": int(c["time"] + HOUR), "touched_i": None, "used": False,
        })
    return blocks


def order_block_signals(symbol, rows, hourly):
    """Retest of the strict 1h OB, followed by a later confirmed 15m BOS."""
    blocks = order_blocks(hourly)
    blocks.sort(key=lambda x: x["available_ms"])
    m_high, m_low = confirmed_pivots(rows, 2, 2)
    m_atr = atr_series(rows, 14)
    last_hi = last_lo = None
    next_block = 0
    active = []
    out = []
    for i in range(60, len(rows) - 1):
        decision_ms = rows[i]["time"] + IV
        while next_block < len(blocks) and blocks[next_block]["available_ms"] <= decision_ms:
            active.append(blocks[next_block])
            next_block += 1
        if m_atr[i] is None:
            continue
        if i in m_high:
            last_hi = m_high[i][1]
        if i in m_low:
            last_lo = m_low[i][1]
        c, prev = rows[i], rows[i - 1]
        still_active = []
        for block in active:
            if block["used"] or decision_ms > block["available_ms"] + 48 * HOUR:
                continue
            zlo, zhi = block["zone_low"], block["zone_high"]
            if block["touched_i"] is None:
                if c["low"] <= zhi and c["high"] >= zlo:
                    block["touched_i"] = i
                still_active.append(block)
                continue
            bos = False
            if i > block["touched_i"]:
                if block["side"] == "LONG" and last_hi is not None:
                    bos = prev["close"] <= last_hi and c["close"] > last_hi and c["close"] > c["open"]
                elif block["side"] == "SHORT" and last_lo is not None:
                    bos = prev["close"] >= last_lo and c["close"] < last_lo and c["close"] < c["open"]
            if bos:
                candidate = _make_candidate(
                    symbol, rows, i, block["side"], "ORDER_BLOCK", block["stop"],
                    m_atr[i], block["origin_ms"],
                    {"zone_low": zlo, "zone_high": zhi, "setup": "strict_1h_displacement_ob_retest_then_15m_bos",
                     "ob_available_ms": block["available_ms"], "ob_break_ms": block["break_ms"]},
                )
                if candidate:
                    out.append(candidate)
                block["used"] = True
                continue
            still_active.append(block)
        active = still_active
    return out


def select_nonoverlap(trades):
    """One position per symbol across all three methods; deterministic tie priority."""
    selected, rejected, next_free = [], [], {}
    ordered = sorted(trades, key=lambda t: (
        t["entry_ms"], t["strategy_priority"], t["symbol"], t["trigger_ms"], t["signal_id"]
    ))
    for trade in ordered:
        free_at = next_free.get(trade["symbol"], 0)
        if trade["entry_ms"] < free_at:
            rejected.append(trade)
            continue
        selected.append(trade)
        next_free[trade["symbol"]] = trade["close_ms"]
    return selected, rejected


def stats_bundle(rows, split_ms, portfolio_rows=None):
    train = [t for t in rows if t["entry_ms"] < split_ms]
    oos = [t for t in rows if t["entry_ms"] >= split_ms]
    result = {"all": bt.metrics(rows), "train": bt.metrics(train), "oos": bt.metrics(oos)}
    if portfolio_rows is None:
        gate_metrics = bt.metrics(oos)
        result.update({
            "portfolio_capped_all": None, "portfolio_capped_train": None,
            "portfolio_capped_oos": None, "portfolio_cap_applied": False,
        })
    else:
        p_train = [t for t in portfolio_rows if t["entry_ms"] < split_ms]
        p_oos = [t for t in portfolio_rows if t["entry_ms"] >= split_ms]
        gate_metrics = bt.metrics(p_oos)
        result.update({
            "portfolio_capped_all": bt.metrics(portfolio_rows),
            "portfolio_capped_train": bt.metrics(p_train),
            "portfolio_capped_oos": gate_metrics, "portfolio_cap_applied": True,
        })
    result["oos_gate"] = bool(
        gate_metrics["n"] >= 30 and gate_metrics["expectancy_r"] > 0
        and gate_metrics["profit_factor"] >= 1.20
    )
    return result


def run(days=360, symbols_count=50, out="reports/three_method_nonoverlap.json",
        csv_path="reports/three_method_nonoverlap_trades.csv"):
    fa.CAPITAL_USD = float(os.getenv("ACCOUNT_EQUITY_USD", "200"))
    fa.DEFAULT_RISK_USD = fa.CAPITAL_USD * fa.RISK_PERCENT
    fa.COINGLASS_MARKET_MAP, fa.TABDEAL_MARKET_MAP = {}, {}
    end_ms = fa.now_ms()
    start_ms = end_ms - max(90, int(days)) * DAY
    download_start = start_ms - 60 * DAY
    symbols = fa.get_liquid_symbols(int(symbols_count))
    if "btc_usdt" not in symbols:
        symbols = ["btc_usdt"] + symbols[:-1]
    symbols = list(dict.fromkeys(symbols))[:int(symbols_count)]
    print(f"[INFO] integrated 3-method test: symbols={len(symbols)} days={days}")
    def download(sym):
        return sym, bt.fetch_klines_range(sym, download_start, end_ms)
    with ThreadPoolExecutor(max_workers=4) as pool:
        downloaded = dict(pool.map(download, symbols))
    downloaded = {s: r for s, r in downloaded.items() if len(r) >= 500}
    if not downloaded:
        raise SystemExit("No valid XT 15m histories were downloaded")
    hourly = {s: bt.resample_1h(r) for s, r in downloaded.items()}
    fee_rates, fee_diagnostics = load_fee_schedule(fa, downloaded.keys())
    funding_records, funding_diagnostics = fetch_funding_universe(fa, downloaded.keys(), start_ms, end_ms)

    candidates = []
    per_symbol_counts = {}
    for sym, rows in downloaded.items():
        hrows = hourly.get(sym, [])
        generated = (
            sr_reaction_signals(sym, rows, hrows)
            + breakout_retest_signals(sym, rows, hrows)
            + order_block_signals(sym, rows, hrows)
        )
        generated = [c for c in generated if start_ms <= c["trigger_ms"] < end_ms]
        candidates.extend(generated)
        per_symbol_counts[sym] = {
            "candles_15m_in_window": sum(start_ms <= x["time"] < end_ms for x in rows),
            "sr_reaction": sum(x["strategy"] == "SR_REACTION" for x in generated),
            "breakout_retest": sum(x["strategy"] == "BREAKOUT_RETEST" for x in generated),
            "order_block": sum(x["strategy"] == "ORDER_BLOCK" for x in generated),
        }
        print(f"[SCAN] {sym}: " + ", ".join(f"{k}={v}" for k,v in per_symbol_counts[sym].items() if k != "candles_15m_in_window"))

    # Simulate each setup once under each fixed-R target and both transaction-cost cases.
    by_variant = {}
    for target_r in TARGET_RS:
        by_variant[target_r] = {cost: [] for cost in COSTS}
    for n, candidate in enumerate(candidates, 1):
        sym = candidate["symbol"]
        rows = downloaded[sym]
        entry_idx = candidate["entry_idx"]
        future_rows = rows[entry_idx:entry_idx + 193]
        fee = fee_for_symbol(sym, fee_rates, fa.TAKER_FEE)
        funding_diag = funding_diagnostics.get("per_symbol", {}).get(sym, {})
        sim_candidate = dict(candidate)
        for target_r in TARGET_RS:
            for cost in COSTS:
                trade = se.simulate_custom(
                    sim_candidate, future_rows, fee,
                    tp1_r=target_r, tp2_r=target_r + 1.0, tp1_fraction=1.0,
                    move_be=False, max_hold_hours=48, cost_multiplier=cost,
                    funding_records=funding_records.get(sym, []),
                    funding_coverage_complete=funding_diag.get("coverage_complete", False),
                    tp_count=2, exit_policy="no_be",
                    structural_stop_price=candidate["sl"],
                )
                if trade:
                    trade.update({
                        "signal_id": candidate["signal_id"], "strategy": candidate["strategy"],
                        "strategy_priority": candidate["strategy_priority"],
                        "target_r": target_r, "cost_multiplier": cost,
                        "trigger_ms": candidate["trigger_ms"], "level_time_ms": candidate.get("level_time_ms"),
                        "zone_low": candidate.get("zone_low"), "zone_high": candidate.get("zone_high"),
                        "setup": candidate.get("setup"),
                    })
                    by_variant[target_r][cost].append(trade)
        if n % 500 == 0:
            print(f"[SIM] {n}/{len(candidates)} setups")

    split_ms = start_ms + int((end_ms - start_ms) * 0.60)
    all_results, csv_rows = {}, []
    for target_r in TARGET_RS:
        base_trades = by_variant[target_r][1.0]
        combined, overlap_rejected = select_nonoverlap(base_trades)
        selected_ids = {t["signal_id"] for t in combined}
        # Portfolio max-position and correlation selection is computed once at 1x.
        # Exit timestamps are cost-invariant because this experiment has no BE/trailing rule.
        # The shared engine returns only accepted trades (not an (accepted, rejected) tuple).
        combined_portfolio = bt.portfolio_filter(
            combined, downloaded, max_positions=fa.MAX_FULL_RISK_POSITIONS
        )
        portfolio_ids = {t["signal_id"] for t in combined_portfolio}
        portfolio_rejected = [t for t in combined if t["signal_id"] not in portfolio_ids]
        for cost in COSTS:
            cost_trades = by_variant[target_r][cost]
            selected = [t for t in cost_trades if t["signal_id"] in selected_ids]
            portfolio_selected = [t for t in selected if t["signal_id"] in portfolio_ids]
            standalone = {}
            for method in METHOD_PRIORITY:
                method_rows = [t for t in cost_trades if t["strategy"] == method]
                method_selected, _ = select_nonoverlap(method_rows)
                standalone[method] = stats_bundle(method_selected, split_ms)
            combined_by_method = {
                method: stats_bundle(
                    [t for t in selected if t["strategy"] == method], split_ms,
                    [t for t in portfolio_selected if t["strategy"] == method]
                )
                for method in METHOD_PRIORITY
            }
            overlap_counts = {
                method: sum(t["strategy"] == method for t in overlap_rejected)
                for method in METHOD_PRIORITY
            }
            portfolio_rejected_counts = {
                method: sum(t["strategy"] == method for t in portfolio_rejected)
                for method in METHOD_PRIORITY
            }
            all_results[f"TP{target_r:g}R_{cost:g}x"] = {
                "standalone_by_method": standalone,
                "combined_symbol_exclusive": stats_bundle(selected, split_ms, portfolio_selected),
                "combined_by_method_after_exclusivity": combined_by_method,
                "combined_exclusive_trade_count": len(selected),
                "overlap_rejected_count": len(overlap_rejected),
                "overlap_rejected_by_method": overlap_counts,
                "portfolio_rejected_count": len(portfolio_rejected),
                "portfolio_rejected_by_method": portfolio_rejected_counts,
                "portfolio_max_positions": fa.MAX_FULL_RISK_POSITIONS,
                "correlation_threshold": fa.CORRELATION_THRESHOLD,
            }
            for t in cost_trades:
                csv_rows.append({
                    **t, "combined_symbol_exclusive": t["signal_id"] in selected_ids,
                    "overlap_rejected": t["signal_id"] not in selected_ids,
                    "combined_portfolio_selected": t["signal_id"] in portfolio_ids,
                })

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "exchange": "XT USDT-M public perpetuals",
        "period_days_requested": int(days),
        "period_start_utc_ms": start_ms, "period_end_utc_ms": end_ms,
        "train_oos_split": "chronological 60% Train / 40% OOS; no Holdout used",
        "symbols_requested": int(symbols_count), "symbols_downloaded": len(downloaded),
        "symbols": sorted(downloaded), "per_symbol_signal_counts": per_symbol_counts,
        "candidate_signal_counts": {
            method: sum(c["strategy"] == method for c in candidates) for method in METHOD_PRIORITY
        },
        "candidate_set_size": len(candidates),
        "allocation": {
            "rule": "one active trade per symbol across all three methods; earliest entry wins",
            "same_entry_tie_priority": ["SR_REACTION", "BREAKOUT_RETEST", "ORDER_BLOCK"],
            "portfolio_cap": fa.MAX_FULL_RISK_POSITIONS,
            "correlation_threshold": fa.CORRELATION_THRESHOLD,
            "no_cross_method_position_overlap": True,
            "note": "Standalone stats are diagnostic. Combined symbol-exclusive stats are the requested shared-book result; portfolio-capped stats apply the global position and correlation limits.",
        },
        "method_definitions": {
            "SR_REACTION": "1h pivots with 2-left/2-right confirmation; zone radius 0.15*ATR14_1h (min 0.05% price, max 1% price); first confirmed 15m rejection; next 15m open; stop beyond zone plus 0.25*ATR1h.",
            "BREAKOUT_RETEST": "15m close beyond latest confirmed 1h pivot zone; later retest within 24h and close back in breakout direction; next 15m open; stop beyond zone plus 0.25*ATR1h.",
            "ORDER_BLOCK": "1h last opposite candle before at least 2 same-direction impulse candles; summed real bodies >1.8*ATR14_1h; final impulse closes through confirmed 1h swing; full opposite-candle range; retest then later 15m confirmed swing BOS; next 15m open; stop beyond distal OB edge plus 0.25*ATR1h.",
        },
        "exit_protocol": {
            "fixed_full_exit_targets_R": list(TARGET_RS), "cost_multipliers": list(COSTS),
            "stop_first_same_candle": True, "max_hold_hours": 48,
            "fee": "XT taker schedule by symbol with configured floor",
            "slippage": "configured conservative reserve",
            "funding": "historical XT funding only when coverage_complete; otherwise configured reserve",
            "no_indicators_or_filters_shared_from_live": True,
        },
        "fee_schedule": fee_diagnostics, "funding_history": funding_diagnostics,
        "results": all_results,
        "limitations": [
            "Research-only; no live signals, live orders or baseline strategy changes.",
            "Current liquid universe can have survivorship bias; point-in-time delisted contracts are not included.",
            "Historical L2 depth and exact fills are unavailable; slippage is reserved, not reconstructed.",
            "The three mechanical definitions are explicit proxies for discretionary chart concepts.",
            "Multiple target/method comparisons are exploratory; OOS sample gates and a later untouched validation window are still required.",
        ],
    }
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    os.makedirs(os.path.dirname(csv_path) or ".", exist_ok=True)
    fields = sorted({k for r in csv_rows for k in r})
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(csv_rows)
    print(json.dumps({
        "symbols_downloaded": len(downloaded), "candidate_signal_counts": report["candidate_signal_counts"],
        "candidate_set_size": len(candidates), "results": all_results,
        "report": out, "trades_csv": csv_path,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--days", type=int, default=360)
    p.add_argument("--symbols", type=int, default=50)
    p.add_argument("--out", default="reports/three_method_nonoverlap.json")
    p.add_argument("--csv", default="reports/three_method_nonoverlap_trades.csv")
    a = p.parse_args()
    run(a.days, a.symbols, a.out, a.csv)
