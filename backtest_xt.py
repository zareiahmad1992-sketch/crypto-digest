#!/usr/bin/env python3
"""XT USDT-M 15m-entry / 1h-regime walk-forward research backtest.

Uses only public XT historical klines. No orders are placed. A candidate is
evaluated after its trigger candle closes and entered at the next candle open.
If TP and SL are both touched in one OHLC candle, the existing engine's
conservative SL-first rule is retained.
"""
import argparse
import bisect
import csv
import json
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import futures_alerts as fa
from xt_fee_schedule import load_fee_schedule, fee_for_symbol
from xt_funding_history import fetch_funding_universe

IV = fa.INTERVAL_MS["15m"]
PROFILES = {
    "B_watch": {"score": 65, "ratio": 0.65},
    "A": {"score": 75, "ratio": 0.75},
    "A_plus": {"score": 85, "ratio": 0.85},
}


def parse_klines(payload):
    if not isinstance(payload, dict) or payload.get("returnCode") != 0:
        return []
    out = []
    for item in payload.get("result") or []:
        try:
            ts = int(item.get("t", 0))
            if ts < 10 ** 11:
                ts *= 1000
            out.append({
                "time": ts, "open": float(item["o"]), "high": float(item["h"]),
                "low": float(item["l"]), "close": float(item["c"]),
                "volume": float(item.get("v", 0) or 0),
            })
        except (KeyError, TypeError, ValueError):
            continue
    return sorted({x["time"]: x for x in out}.values(), key=lambda x: x["time"])


def fetch_klines_range(symbol, start_ms, end_ms):
    cursor, found = int(start_ms), {}
    # XT caps one kline response at 1,500 rows. Query non-overlapping windows
    # so the exchange cannot silently return only the newest part of a long range.
    for _ in range(100):
        if cursor >= end_ms:
            break
        window_end = min(end_ms, cursor + 1500 * IV)
        payload = fa.http_get_json(
            f"{fa.XT_API_BASE}/future/market/v1/public/q/kline",
            {"symbol": symbol, "interval": "15m", "startTime": cursor,
             "endTime": window_end, "limit": 1500},
            retries=2, timeout=25,
        )
        batch = parse_klines(payload)
        for row in batch:
            if cursor <= row["time"] < window_end:
                found[row["time"]] = row
        cursor = window_end
    return [found[k] for k in sorted(found) if found[k]["time"] + IV <= end_ms]


def resample_1h(rows):
    buckets = {}
    for row in rows:
        hour = (row["time"] // 3_600_000) * 3_600_000
        buckets.setdefault(hour, []).append(row)
    out = []
    for hour, group in sorted(buckets.items()):
        group.sort(key=lambda x: x["time"])
        if len(group) != 4 or [x["time"] for x in group] != [hour + j * IV for j in range(4)]:
            continue
        out.append({
            "time": hour, "open": group[0]["open"], "high": max(x["high"] for x in group),
            "low": min(x["low"] for x in group), "close": group[-1]["close"],
            "volume": sum(x["volume"] for x in group),
        })
    return out


def trend_at(hourly, hour_ends, cutoff_ms):
    idx = bisect.bisect_right(hour_ends, cutoff_ms)
    return fa.trend_from_closed_1h(hourly[max(0, idx - 80):idx]) if idx >= 55 else "UNKNOWN"


def merge_candidate_diagnostics(total: dict, addition: dict) -> dict:
    """Merge integer counters and nested reason buckets without mutating source."""
    for key, value in (addition or {}).items():
        if isinstance(value, dict):
            bucket = total.setdefault(key, {})
            for subkey, count in value.items():
                bucket[subkey] = int(bucket.get(subkey, 0)) + int(count)
        else:
            total[key] = int(total.get(key, 0)) + int(value)
    return total


def candidate_signals(symbol, rows, btc_rows, diagnostics=None):
    """Generate the unchanged candidate stream and optionally expose each funnel stage."""
    diag = diagnostics if diagnostics is not None else {}
    diag.setdefault("bars_evaluated", 0)
    diag.setdefault("btc_directional_bars", 0)
    diag.setdefault("btc_non_directional_bars", 0)
    diag.setdefault("matching_1h_regime_bars", 0)
    diag.setdefault("regime_mismatch_bars", 0)
    diag.setdefault("setup_rejected", 0)
    diag.setdefault("setups_returned", 0)
    diag.setdefault("returned_with_soft_gates", 0)
    diag.setdefault("returned_base_gate", 0)
    diag.setdefault("btc_trend_counts", {})
    diag.setdefault("asset_trend_counts", {})
    diag.setdefault("evaluate_setup_reason_counts", {})

    def inc(bucket, key):
        bucket[key] = int(bucket.get(key, 0)) + 1

    hourly = resample_1h(rows)
    btc_hourly = resample_1h(btc_rows)
    hour_ends = [x["time"] + 3_600_000 for x in hourly]
    btc_hour_ends = [x["time"] + 3_600_000 for x in btc_hourly]
    candidates = []
    for i in range(59, len(rows) - 1):
        trigger = rows[i]
        decision_ms = trigger["time"] + IV
        diag["bars_evaluated"] += 1
        btc_trend = trend_at(btc_hourly, btc_hour_ends, decision_ms)
        inc(diag["btc_trend_counts"], btc_trend)
        if btc_trend not in ("BULLISH", "BEARISH"):
            diag["btc_non_directional_bars"] += 1
            continue
        diag["btc_directional_bars"] += 1
        sym_trend = trend_at(hourly, hour_ends, decision_ms)
        inc(diag["asset_trend_counts"], sym_trend)
        if sym_trend != btc_trend:
            diag["regime_mismatch_bars"] += 1
            continue
        diag["matching_1h_regime_bars"] += 1
        history = rows[max(0, i - 99):i + 1]
        next_open = rows[i + 1]["open"]
        setup, reason = fa.evaluate_setup(
            symbol, history, btc_trend, lambda: next_open,
            lambda: sym_trend, now=decision_ms, research_mode=True,
        )
        if reason:
            inc(diag["evaluate_setup_reason_counts"], reason)
        if not setup:
            diag["setup_rejected"] += 1
            continue
        diag["setups_returned"] += 1
        features = setup["features"]
        soft_rejects = list(features.get("gate_reasons") or [])
        if soft_rejects:
            diag["returned_with_soft_gates"] += 1
        else:
            diag["returned_base_gate"] += 1
        # Preserve the existing candidate structure and every entry/exit rule.
        candidates.append({
            "symbol": symbol, "side": setup["side"],
            "trigger_ms": int(setup["trigger_time"]),
            "entry_ms": int(rows[i + 1]["time"]),
            "entry": float(setup["entry"]), "sl": float(setup["sl"]),
            "tp1": float(setup["tp1"]), "tp2": float(setup["tp2"]),
            "tp3": float(setup["tp3"]), "features": features,
            "soft_rejects": soft_rejects,
        })
    return candidates


def simulate(candidate, rows, fee_rate, funding_records=None, funding_coverage_complete=False):
    entry_ms = candidate["entry_ms"]
    management_start_ms = int(candidate.get("management_start_ms", entry_ms))
    future = [x for x in rows if x["time"] >= management_start_ms]
    if not future:
        return None
    fa.ROUNDTRIP_FEE = 2.0 * fee_rate
    pos = fa.normalize_position(candidate["symbol"], {
        "id": f"BT-{candidate['symbol']}-{candidate['trigger_ms']}",
        "side": candidate["side"], "entry": candidate["entry"],
        "sl": candidate["sl"], "initial_sl": candidate["sl"],
        "tp1": candidate["tp1"], "tp2": candidate["tp2"], "tp3": candidate["tp3"],
        "risk_usd": 1.0, "margin": 0.0, "leverage": 1,
        "open_ms": entry_ms, "last_check_ms": entry_ms,
        "open_time": datetime.fromtimestamp(entry_ms / 1000, timezone.utc).isoformat(),
        "last_price": candidate["entry"], "remaining": 1.0, "realized_r": 0.0,
        "legs": [], "features": candidate["features"],
    })
    pos["funding_history_complete"] = bool(funding_coverage_complete)
    pos["funding_records"] = list(funding_records or [])
    pos["funding_index"] = 0
    pos["funding_cost_r"] = 0.0
    end_ms = entry_ms + fa.MAX_HOLD_HOURS * 3_600_000
    for candle in future:
        if candle["time"] >= end_ms:
            break
        fa.advance_position(pos, [candle])
        if pos.get("closed"):
            break
    if not pos.get("closed"):
        eligible = [x for x in future if x["time"] < end_ms]
        if not eligible:
            return None
        last = eligible[-1]
        if last["time"] + IV < end_ms:
            return None  # incomplete forward horizon: do not label as a loss/win
        fa.force_close(pos, last["close"], "TIME_EXIT", last["time"] + IV)
    return {
        "symbol": candidate["symbol"], "side": candidate["side"],
        "trigger_ms": candidate["trigger_ms"], "entry_ms": entry_ms,
        "close_ms": int(pos["close_ms"]), "r_net": float(pos["r_net"]),
        "r_gross": float(pos["realized_r"]),
        "mfe_r": float(pos.get("mfe_r", 0.0)), "mae_r": float(pos.get("mae_r", 0.0)),
        "fee_r": float(pos["fee_r"]),
        "fee_cost_r": float(pos.get("fee_cost_r", 0.0)),
        "slippage_cost_r": float(pos.get("slippage_cost_r", 0.0)),
        "funding_reserve_r": float(pos.get("funding_reserve_r", 0.0)),
        "funding_cost_r": float(pos.get("funding_cost_r", 0.0)),
        "funding_source": pos.get("funding_source", "configured_reserve"),
        "exit_reason": pos["exit_reason"],
        "score": int(candidate["features"].get("confluence_score", 0)),
        "confirmations": int(candidate["features"].get("confirmation_count", 0)),
        "available": int(candidate["features"].get("available_confirmation_count", 0)),
        "ratio": (int(candidate["features"].get("confirmation_count", 0)) /
                  max(1, int(candidate["features"].get("available_confirmation_count", 0)))),
        "rsi": float(candidate["features"].get("rsi", 50.0)),
        "vol_ratio": float(candidate["features"].get("vol_ratio", 0.0)),
        "ext_atr": float(candidate["features"].get("ext_atr", 99.0)),
        "atr_pct": float(candidate["features"].get("atr_pct", 0.0)),
        "stop_pct": float(candidate["features"].get("stop_pct", 0.0)),
        "close_loc": float(candidate["features"].get("close_loc", 0.0)),
        "btc_trend": str(candidate["features"].get("btc_trend", "UNKNOWN")),
        "sym_trend": str(candidate["features"].get("sym_trend", "UNKNOWN")),
        "macd_histogram": candidate["features"].get("macd_histogram"),
        "ichimoku_cloud": candidate["features"].get("ichimoku_cloud", "unavailable"),
        "soft_rejects": candidate["soft_rejects"],
    }


def metrics(trades):
    if not trades:
        return {"n": 0, "win_rate_pct": 0.0, "expectancy_r": 0.0,
                "gross_expectancy_r": 0.0, "average_cost_r": 0.0,
                "profit_factor": 0.0, "total_r": 0.0, "max_drawdown_r": 0.0}
    rs = [x["r_net"] for x in trades]
    gross_rs = [float(x.get("r_gross", x["r_net"])) for x in trades]
    costs = [float(x.get("fee_r", 0.0)) for x in trades]
    wins = sum(x for x in rs if x > 0)
    losses = -sum(x for x in rs if x < 0)
    equity = peak = dd = 0.0
    for value in rs:
        equity += value
        peak = max(peak, equity)
        dd = max(dd, peak - equity)
    return {
        "n": len(rs), "win_rate_pct": round(100 * sum(x > 0 for x in rs) / len(rs), 2),
        "expectancy_r": round(sum(rs) / len(rs), 4),
        "gross_expectancy_r": round(sum(gross_rs) / len(gross_rs), 4),
        "average_cost_r": round(sum(costs) / len(costs), 4),
        "profit_factor": round(wins / losses, 4) if losses else (999.0 if wins else 0.0),
        "total_r": round(sum(rs), 4), "max_drawdown_r": round(dd, 4),
    }


def cost_sensitivity(trades, multipliers=(1.0, 1.5, 2.0)):
    """Reprice recorded outcomes; stress fees/slippage/reserve, not realized historical funding."""
    out = {}
    for multiplier in multipliers:
        repriced = []
        for trade in trades:
            row = dict(trade)
            gross = float(row.get("r_gross", row.get("r_net", 0.0)))
            fee = float(row.get("fee_cost_r", 0.0))
            slippage = float(row.get("slippage_cost_r", 0.0))
            funding = float(row.get("funding_cost_r", 0.0))
            source = row.get("funding_source", "configured_reserve")
            reserve = float(row.get("funding_reserve_r", 0.0))
            if source == "historical_xt":
                net = gross - multiplier * (fee + slippage) - funding
            else:
                reserve_cost = reserve if reserve else funding
                net = gross - multiplier * (fee + slippage + reserve_cost)
            row["r_net"] = net
            row["fee_r"] = gross - net
            repriced.append(row)
        out[f"{multiplier:.1f}x"] = metrics(repriced)
    return out


def _attribution_stats(rows):
    if not rows:
        return {"n": 0, "gross_expectancy_r": 0.0, "net_expectancy_r": 0.0,
                "profit_factor": 0.0, "win_rate_pct": 0.0, "avg_fee_r": 0.0,
                "avg_slippage_r": 0.0, "avg_funding_r": 0.0, "avg_total_cost_r": 0.0,
                "sample_qualified_30": False}
    gross = [float(t.get("r_gross", t.get("r_net", 0.0))) for t in rows]
    net = [float(t.get("r_net", 0.0)) for t in rows]
    wins, losses = sum(x for x in net if x > 0), -sum(x for x in net if x < 0)
    fees = [float(t.get("fee_cost_r", 0.0)) for t in rows]
    slips = [float(t.get("slippage_cost_r", 0.0)) for t in rows]
    funding = [float(t.get("funding_cost_r", 0.0)) for t in rows]
    return {
        "n": len(rows),
        "gross_expectancy_r": round(sum(gross) / len(rows), 4),
        "net_expectancy_r": round(sum(net) / len(rows), 4),
        "profit_factor": round(wins / losses, 4) if losses else (999.0 if wins else 0.0),
        "win_rate_pct": round(100 * sum(x > 0 for x in net) / len(net), 2),
        "avg_fee_r": round(sum(fees) / len(rows), 4),
        "avg_slippage_r": round(sum(slips) / len(rows), 4),
        "avg_funding_r": round(sum(funding) / len(rows), 4),
        "avg_total_cost_r": round(sum(g - n for g, n in zip(gross, net)) / len(rows), 4),
        "sample_qualified_30": len(rows) >= 30,
    }


def loss_attribution(trades):
    """Explain gross edge and net losses by independent trade dimensions."""
    dimensions = {
        "side": lambda t: str(t.get("side", "UNKNOWN")),
        "symbol": lambda t: str(t.get("symbol", "UNKNOWN")),
        "market_regime": lambda t: str(t.get("sym_trend", "UNKNOWN")),
        "btc_regime": lambda t: str(t.get("btc_trend", "UNKNOWN")),
        "exit_reason": lambda t: str(t.get("exit_reason", "UNKNOWN")),
        "hour_utc": lambda t: str(datetime.fromtimestamp(int(t.get("entry_ms", 0)) / 1000, timezone.utc).hour).zfill(2),
        "side_x_regime": lambda t: str(t.get("side", "UNKNOWN")) + "|" + str(t.get("sym_trend", "UNKNOWN")),
    }
    result = {}
    for dimension, key_fn in dimensions.items():
        groups = {}
        for trade in trades:
            groups.setdefault(key_fn(trade), []).append(trade)
        rows = {key: _attribution_stats(group) for key, group in groups.items()}
        result[dimension] = dict(sorted(rows.items(), key=lambda item: (item[1]["net_expectancy_r"], -item[1]["n"])))
    return result

def filter_profile(trades, name):
    cfg = PROFILES[name]
    return [t for t in trades if not t["soft_rejects"]
            and t["score"] >= cfg["score"] and t["ratio"] >= cfg["ratio"]]


def non_overlapping(trades):
    chosen, next_free = [], {}
    for trade in sorted(trades, key=lambda x: (x["entry_ms"], x["symbol"])):
        if trade["entry_ms"] < next_free.get(trade["symbol"], 0):
            continue
        chosen.append(trade)
        next_free[trade["symbol"]] = trade["close_ms"]
    return chosen


def correlation_at_entry(a, b, candles, cutoff_ms):
    ka = [x for x in candles.get(a["symbol"], []) if x["time"] < cutoff_ms]
    kb = [x for x in candles.get(b["symbol"], []) if x["time"] < cutoff_ms]
    return fa.directional_return_correlation(ka[-97:], kb[-97:], a["side"], b["side"])


def portfolio_filter(trades, candles, max_positions=2):
    """Event-driven portfolio cap plus same-direction correlation cluster cap."""
    selected, active = [], []
    for trade in sorted(trades, key=lambda x: (x["entry_ms"], x["symbol"])):
        active = [x for x in active if x["close_ms"] > trade["entry_ms"]]
        if len(active) >= max_positions:
            continue
        if any(correlation_at_entry(trade, old, candles, trade["entry_ms"]) >= fa.CORRELATION_THRESHOLD
               for old in active):
            continue
        selected.append(trade)
        active.append(trade)
    return selected


def filter_sweeps(all_trades, start_ms, end_ms, candles):
    """Diagnostic feature sweeps; none are promoted automatically to live."""
    predicates = {
        "B_watch": lambda t: t["score"] >= 65 and t["ratio"] >= 0.65,
        "A_current": lambda t: t["score"] >= 75 and t["ratio"] >= 0.75,
        "A_plus_current": lambda t: t["score"] >= 85 and t["ratio"] >= 0.85,
        "confirm_4_of_5": lambda t: t["available"] == 5 and t["confirmations"] >= 4,
        "confirm_5_of_5": lambda t: t["available"] == 5 and t["confirmations"] == 5,
        "volume_1_5": lambda t: t["vol_ratio"] >= 1.5,
        "volume_2_0": lambda t: t["vol_ratio"] >= 2.0,
        "close_location_0_75": lambda t: t["close_loc"] >= 0.75,
        "extension_atr_le_1": lambda t: t["ext_atr"] <= 1.0,
        "stop_pct_ge_0_8": lambda t: t["stop_pct"] >= 0.8,
        "short_only": lambda t: t["side"] == "SHORT",
        "short_volume15_stop08": lambda t: t["side"] == "SHORT" and t["vol_ratio"] >= 1.5 and t["stop_pct"] >= 0.8,
        "short_close75_stop08": lambda t: t["side"] == "SHORT" and t["close_loc"] >= 0.75 and t["stop_pct"] >= 0.8,
        "short_volume15_close75_stop08": lambda t: t["side"] == "SHORT" and t["vol_ratio"] >= 1.5 and t["close_loc"] >= 0.75 and t["stop_pct"] >= 0.8,
    }
    split = start_ms + int((end_ms - start_ms) * 0.6)
    out = {}
    for name, predicate in predicates.items():
        selected = non_overlapping([t for t in all_trades if predicate(t)])
        train = [t for t in selected if t["entry_ms"] < split]
        oos = [t for t in selected if t["entry_ms"] >= split]
        portfolio_oos = portfolio_filter(oos, candles, max_positions=fa.MAX_FULL_RISK_POSITIONS)
        out[name] = {
            "all": metrics(selected),
            "train": metrics(train),
            "out_of_sample": metrics(oos),
            "oos_portfolio_corr_capped": metrics(portfolio_oos),
        }
    return out


def symbol_stability(all_trades, start_ms, end_ms):
    """Per-symbol A/A+ in-sample and OOS results; require 30 OOS trades and PF>=1.2."""
    split = start_ms + int((end_ms - start_ms) * 0.6)
    result = {}
    for profile in ("A", "A_plus"):
        selected = non_overlapping(filter_profile(all_trades, profile))
        rows = {}
        for symbol in sorted({t["symbol"] for t in selected}):
            group = [t for t in selected if t["symbol"] == symbol]
            oos = [t for t in group if t["entry_ms"] >= split]
            m = metrics(oos)
            rows[symbol] = {
                "all": metrics(group),
                "out_of_sample": m,
                "oos_qualified": m["n"] >= 30 and m["expectancy_r"] > 0 and m["profit_factor"] >= 1.2,
            }
        result[profile] = rows
    return result


def walk_forward(all_trades, start_ms, end_ms, train_days, test_days, min_train, candles=None):
    profiles = ["A", "A_plus"]  # B_watch is diagnostic only and can never be selected for trading.
    windows, cursor = [], start_ms + train_days * 86_400_000
    while cursor + test_days * 86_400_000 <= end_ms:
        train_start = cursor - train_days * 86_400_000
        test_end = cursor + test_days * 86_400_000
        train_rows = {name: non_overlapping([t for t in filter_profile(all_trades, name)
                             if train_start <= t["entry_ms"] < cursor and t["close_ms"] <= cursor]) for name in profiles}
        viable = []
        for name, rows in train_rows.items():
            m = metrics(rows)
            if len(rows) >= min_train and m["expectancy_r"] > 0 and m["profit_factor"] >= 1.2:
                viable.append((m["expectancy_r"], m["profit_factor"], -m["max_drawdown_r"], name))
        selected = max(viable)[-1] if viable else "A"
        test_rows = non_overlapping([t for t in filter_profile(all_trades, selected)
                     if cursor <= t["entry_ms"] < test_end])
        test_portfolio = portfolio_filter(test_rows, candles or {}, max_positions=fa.MAX_FULL_RISK_POSITIONS)
        windows.append({
            "train_start": train_start, "test_start": cursor, "test_end": test_end,
            "selected_profile": selected, "train_metrics": metrics(train_rows[selected]),
            "test_metrics": metrics(test_rows),
            "test_cost_sensitivity": cost_sensitivity(test_rows),
            "test_portfolio_corr_capped": metrics(test_portfolio),
            "test_portfolio_cost_sensitivity": cost_sensitivity(test_portfolio),
            "selection_reason": "best training expectancy with PF>=1.2" if viable else "fallback A: insufficient positive training evidence",
        })
        cursor += test_days * 86_400_000
    return windows



def excursion_summary(trades):
    """Summarize per-trade favorable/adverse excursion in initial-risk units."""
    def stats(rows):
        if not rows:
            return {"n":0,"mfe_mean_r":0.0,"mfe_median_r":0.0,"mae_mean_r":0.0,"mae_median_r":0.0}
        mfe=sorted(float(t.get("mfe_r",0.0)) for t in rows)
        mae=sorted(float(t.get("mae_r",0.0)) for t in rows)
        mid=lambda a: (a[(len(a)-1)//2]+a[len(a)//2])/2
        return {"n":len(rows),"mfe_mean_r":round(sum(mfe)/len(mfe),4),
                "mfe_median_r":round(mid(mfe),4),"mae_mean_r":round(sum(mae)/len(mae),4),
                "mae_median_r":round(mid(mae),4)}
    groups={"all":trades}
    for side in ("LONG","SHORT"):
        groups[f"side_{side.lower()}"]=[t for t in trades if t.get("side")==side]
    groups["net_winners"]=[t for t in trades if float(t.get("r_net",0))>0]
    groups["net_losers"]=[t for t in trades if float(t.get("r_net",0))<=0]
    return {name:stats(rows) for name,rows in groups.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--symbols", type=int, default=50)
    ap.add_argument("--train-days", type=int, default=45)
    ap.add_argument("--test-days", type=int, default=15)
    ap.add_argument("--min-train-trades", type=int, default=20)
    ap.add_argument("--out", default="reports/xt_walk_forward.json")
    ap.add_argument("--csv", default="reports/xt_trades.csv")
    args = ap.parse_args()

    fa.COINGLASS_MARKET_MAP = {}
    fa.TABDEAL_MARKET_MAP = {}
    end_ms = fa.now_ms()
    start_ms = end_ms - max(60, args.days) * 86_400_000
    symbols = fa.get_liquid_symbols(args.symbols)
    if "btc_usdt" not in symbols:
        symbols = ["btc_usdt"] + symbols[:-1]
    print(f"[INFO] XT universe={len(symbols)} days={args.days}; downloading 15m candles")

    def download(sym):
        return sym, fetch_klines_range(sym, start_ms - 100 * IV, end_ms)
    with ThreadPoolExecutor(max_workers=4) as pool:
        downloaded = dict(pool.map(download, symbols))
    btc_rows = downloaded.get("btc_usdt", [])
    if len(btc_rows) < 300:
        raise SystemExit("XT BTC 15m history insufficient; cannot produce a valid walk-forward report")
    coverage = {sym: len(rows) for sym, rows in downloaded.items()}
    candles = downloaded
    candidates, all_trades = [], []
    candidate_generation_diagnostics = {"totals": {}, "by_symbol": {}}
    fee_rates, fee_diagnostics = load_fee_schedule(fa, downloaded.keys())
    funding_records, funding_diagnostics = fetch_funding_universe(fa, downloaded.keys(), start_ms, end_ms)
    for sym, rows in downloaded.items():
        if len(rows) < 500:
            continue
        print(f"[SCAN] {sym} candles={len(rows)}")
        symbol_diagnostics = {}
        symbol_candidates = candidate_signals(sym, rows, btc_rows, diagnostics=symbol_diagnostics)
        candidate_generation_diagnostics["by_symbol"][sym] = symbol_diagnostics
        merge_candidate_diagnostics(candidate_generation_diagnostics["totals"], symbol_diagnostics)
        candidate_generation_diagnostics["totals"]["symbols_scanned"] = int(
            candidate_generation_diagnostics["totals"].get("symbols_scanned", 0)
        ) + 1
        if symbol_candidates:
            candidate_generation_diagnostics["totals"]["symbols_with_candidates"] = int(
                candidate_generation_diagnostics["totals"].get("symbols_with_candidates", 0)
            ) + 1
        candidates.extend(symbol_candidates)
    # Evaluate the same candidate set under B-watch, A and A+ thresholds.
    for candidate in candidates:
        if candidate["soft_rejects"] or candidate["trigger_ms"] < start_ms:
            continue
        rate = fee_for_symbol(candidate["symbol"], fee_rates, fa.TAKER_FEE)
        symbol = candidate["symbol"]
        funding_diag = funding_diagnostics["per_symbol"].get(symbol, {})
        trade = simulate(
            candidate, downloaded[symbol], rate,
            funding_records=funding_records.get(symbol, []),
            funding_coverage_complete=funding_diag.get("coverage_complete", False),
        )
        if trade:
            all_trades.append(trade)
    profile_results = {}
    for name in PROFILES:
        selected = non_overlapping(filter_profile(all_trades, name))
        profile_results[name] = {
            "all": metrics(selected),
            "train": metrics([x for x in selected if x["entry_ms"] < start_ms + int(args.days * 0.6) * 86_400_000]),
            "out_of_sample": metrics([x for x in selected if x["entry_ms"] >= start_ms + int(args.days * 0.6) * 86_400_000]),
            "portfolio_corr_capped": metrics(portfolio_filter(selected, candles, max_positions=fa.MAX_FULL_RISK_POSITIONS)),
            "cost_sensitivity": cost_sensitivity([x for x in selected if x["entry_ms"] >= start_ms + int(args.days * 0.6) * 86_400_000]),
        }
    windows = walk_forward(all_trades, start_ms, end_ms, args.train_days, args.test_days, args.min_train_trades, candles)
    sweeps = filter_sweeps(all_trades, start_ms, end_ms, candles)
    stability = symbol_stability(all_trades, start_ms, end_ms)
    oos_cutoff_ms = start_ms + int(args.days * 0.6) * 86_400_000
    oos_all = [t for t in all_trades if t["entry_ms"] >= oos_cutoff_ms]
    a_oos = non_overlapping([t for t in filter_profile(all_trades, "A") if t["entry_ms"] >= oos_cutoff_ms])
    a_plus_oos = non_overlapping([t for t in filter_profile(all_trades, "A_plus") if t["entry_ms"] >= oos_cutoff_ms])
    a_oos_portfolio = portfolio_filter(a_oos, candles, max_positions=fa.MAX_FULL_RISK_POSITIONS)
    attribution = {
        "all_candidates_oos": loss_attribution(oos_all),
        "A_profile_oos": loss_attribution(a_oos),
        "A_plus_profile_oos": loss_attribution(a_plus_oos),
        "A_profile_oos_portfolio_capped": loss_attribution(a_oos_portfolio),
    }
    soft_rejection_counts = {}
    grade_counts = {"A+": 0, "A": 0, "B": 0, "C": 0}
    for candidate in candidates:
        for reason in candidate["soft_rejects"]:
            soft_rejection_counts[reason] = soft_rejection_counts.get(reason, 0) + 1
        grade = fa.signal_grade(candidate["features"])
        grade_counts[grade] = grade_counts.get(grade, 0) + 1
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "exchange": "XT USDT-M public futures market data",
        "timeframes": {"regime": "1h derived from closed 15m candles", "entry": "15m"},
        "period_days_requested": args.days, "symbols_requested": args.symbols,
        "symbols_downloaded": len(downloaded), "symbols_with_500plus_candles": sum(v >= 500 for v in coverage.values()),
        "candle_coverage": coverage, "raw_structural_candidates": len(candidates),
        "candidate_generation_diagnostics": candidate_generation_diagnostics,
        "base_gate_candidates": sum(not x["soft_rejects"] for x in candidates),
        "soft_rejection_counts": soft_rejection_counts,
        "candidate_grade_counts": grade_counts,
        "base_gate_candidates_per_day": round(sum(not x["soft_rejects"] for x in candidates) / max(1, args.days), 3),
        "completed_trade_outcomes": len(all_trades),
        "fee_schedule": fee_diagnostics, "funding_history": funding_diagnostics,
        "profiles": profile_results, "walk_forward": windows,
        "feature_filter_sweeps": sweeps,
        "loss_attribution": attribution,
        "excursion_analysis": excursion_summary(a_oos),
        "symbol_stability": stability,
        "oos_qualified_symbols_A": [sym for sym, values in stability["A"].items() if values["oos_qualified"]],
        "oos_qualified_symbols_A_plus": [sym for sym, values in stability["A_plus"].items() if values["oos_qualified"]],
        "assumptions": {
            "entry": "next 15m candle open; no intrabar look-ahead",
            "same_candle_tp_sl": "SL first (conservative)",
            "fees": "two taker sides, using max(XT contract takerFee, configured fallback)",
            "slippage_and_funding": "two-sided slippage reserve plus historical XT funding when symbol coverage is complete; configured funding reserve otherwise",
            "position_policy": f"max {fa.MAX_FULL_RISK_POSITIONS} concurrent full-risk positions; directional correlation block at {fa.CORRELATION_THRESHOLD}",
            "incomplete_horizon": "excluded rather than marked as win/loss",
            "limitations": "Historical universe reconstructed from current XT listings; delisted contracts/survivorship bias remain. CoinGlass/Tabdeal historical snapshots are unavailable, so optional derivatives confirmations are treated as missing.",
        },
    }
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, ensure_ascii=False)
    os.makedirs(os.path.dirname(args.csv) or ".", exist_ok=True)
    with open(args.csv, "w", newline="", encoding="utf-8") as handle:
        fields = ["symbol", "side", "trigger_ms", "entry_ms", "close_ms", "r_net", "r_gross", "mfe_r", "mae_r", "fee_r",
                  "fee_cost_r", "slippage_cost_r", "funding_reserve_r", "funding_cost_r", "funding_source",
                  "exit_reason", "score", "confirmations", "available", "ratio", "rsi",
                  "vol_ratio", "ext_atr", "atr_pct", "stop_pct", "close_loc", "btc_trend",
                  "sym_trend", "macd_histogram", "ichimoku_cloud"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in sorted(all_trades, key=lambda x: x["entry_ms"]):
            writer.writerow({k: row.get(k) for k in fields})
    print(json.dumps({
        "symbols_downloaded": len(downloaded), "raw_candidates": len(candidates),
        "base_gate_candidates": report["base_gate_candidates"],
        "profiles": profile_results, "walk_forward_windows": len(windows),
        "feature_filter_sweeps": sweeps,
        "oos_qualified_symbols_A": report["oos_qualified_symbols_A"],
        "report": args.out, "csv": args.csv,
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
