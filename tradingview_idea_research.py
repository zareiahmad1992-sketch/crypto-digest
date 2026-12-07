#!/usr/bin/env python3
"""Independent TradingView-inspired research variants. Research only; no orders."""
import argparse
import csv
import json
import os
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor

import futures_alerts as fa
import backtest_xt as bt
import strategy_experiments as se
from xt_fee_schedule import load_fee_schedule, fee_for_symbol
from xt_funding_history import fetch_funding_universe

DAY = 86_400_000


def efficiency_ratio(values):
    if len(values) < 2:
        return None
    path = sum(abs(b - a) for a, b in zip(values, values[1:]))
    return abs(values[-1] - values[0]) / path if path else 0.0


def choppiness_index(candles, period=14):
    if len(candles) < period + 1:
        return None
    window = candles[-(period + 1):]
    tr_sum = 0.0
    for prev, cur in zip(window, window[1:]):
        tr_sum += max(cur["high"] - cur["low"],
                      abs(cur["high"] - prev["close"]),
                      abs(cur["low"] - prev["close"]))
    high = max(x["high"] for x in window[1:])
    low = min(x["low"] for x in window[1:])
    span = high - low
    if span <= 0 or tr_sum <= 0:
        return 100.0
    import math
    return 100.0 * math.log10(tr_sum / span) / math.log10(period)


def rsi_value(closes, period=14):
    if len(closes) < period + 1:
        return None
    changes = [b - a for a, b in zip(closes, closes[1:])]
    gains = [max(x, 0.0) for x in changes]
    losses = [max(-x, 0.0) for x in changes]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for g, l in zip(gains[period:], losses[period:]):
        avg_gain = (avg_gain * (period - 1) + g) / period
        avg_loss = (avg_loss * (period - 1) + l) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    return 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)


def regime_features(candidate, rows):
    cutoff = candidate["trigger_ms"] + bt.IV
    hourly = [x for x in bt.resample_1h(rows) if x["time"] + 3_600_000 <= cutoff]
    if len(hourly) < 30:
        return None
    adx_value = se.adx(hourly[-80:])
    er = efficiency_ratio([x["close"] for x in hourly[-21:]])
    chop = choppiness_index(hourly[-15:], 14)
    if adx_value is None or er is None or chop is None:
        return None
    votes = sum((adx_value >= 20, er >= 0.30, chop <= 55))
    return {"adx": adx_value, "efficiency_ratio": er, "choppiness": chop, "trend_votes": votes}


def vwap_ema_rsi_features(candidate, rows):
    history = [x for x in rows if x["time"] <= candidate["trigger_ms"]]
    if len(history) < 205:
        return None
    day_start = (candidate["trigger_ms"] // DAY) * DAY
    day_rows = [x for x in history if x["time"] >= day_start]
    volume = sum(max(0.0, x["volume"]) for x in day_rows)
    if volume <= 0:
        return None
    vwap = sum(((x["high"] + x["low"] + x["close"]) / 3.0) * max(0.0, x["volume"])
               for x in day_rows) / volume
    closes = [x["close"] for x in history]
    ema50 = se.ema(closes[-250:], 50)
    ema200 = se.ema(closes[-250:], 200)
    rsi = rsi_value(closes[-40:], 14)
    if not ema50 or not ema200 or rsi is None:
        return None
    return {"vwap_utc_day": vwap, "ema50": ema50, "ema200": ema200, "rsi14": rsi,
            "close": closes[-1]}


def passes_vwap(candidate, features):
    if not features:
        return False
    if candidate["side"] == "LONG":
        return features["close"] > features["vwap_utc_day"] and features["ema50"] > features["ema200"] and 50 <= features["rsi14"] <= 70
    return features["close"] < features["vwap_utc_day"] and features["ema50"] < features["ema200"] and 30 <= features["rsi14"] <= 50



def _signal_index(candidate, rows):
    return max((i for i, row in enumerate(rows)
                if row["time"] <= candidate["trigger_ms"]), default=-1)


def _ema(values, period):
    if len(values) < period:
        return None
    value = sum(values[:period]) / period
    alpha = 2.0 / (period + 1)
    for price in values[period:]:
        value = price * alpha + value * (1.0 - alpha)
    return value


def passes_donchian_ema200(candidate, rows, length=20):
    """Confirmed close outside prior Donchian channel, aligned with EMA200."""
    i = _signal_index(candidate, rows)
    if i < max(length, 200) or i >= len(rows):
        return False
    prior = rows[i-length:i]
    closes = [x["close"] for x in rows[:i+1]]
    ema200 = _ema(closes[-250:], 200)
    if ema200 is None:
        return False
    c = rows[i]
    if candidate["side"] == "LONG":
        return c["close"] > max(x["high"] for x in prior) and c["close"] > ema200
    return c["close"] < min(x["low"] for x in prior) and c["close"] < ema200


def passes_squeeze_release(candidate, rows, lookback=5, bb_period=20,
                           bb_mult=2.0, kc_mult=1.5):
    """Prior BB-inside-Keltner squeeze followed by a confirmed directional release."""
    i = _signal_index(candidate, rows)
    if i < bb_period + 2 or i >= len(rows):
        return False
    import math
    release = rows[i]
    for j in range(max(bb_period, i-lookback), i):
        window = rows[j-bb_period+1:j+1]
        wc = [x["close"] for x in window]
        mid = sum(wc) / bb_period
        sd = math.sqrt(sum((x-mid)**2 for x in wc) / bb_period)
        atr_value = se.atr(rows[max(0, j-19):j+1])
        if not atr_value:
            continue
        kc_mid = _ema(wc, bb_period)
        if kc_mid is None:
            continue
        squeeze = (mid-bb_mult*sd > kc_mid-kc_mult*atr_value and
                   mid+bb_mult*sd < kc_mid+kc_mult*atr_value)
        if not squeeze:
            continue
        current = rows[i-bb_period+1:i+1]
        cc = [x["close"] for x in current]
        bmid = sum(cc) / bb_period
        bsd = math.sqrt(sum((x-bmid)**2 for x in cc) / bb_period)
        upper, lower = bmid+bb_mult*bsd, bmid-bb_mult*bsd
        if candidate["side"] == "LONG" and release["close"] > upper:
            return True
        if candidate["side"] == "SHORT" and release["close"] < lower:
            return True
    return False


def passes_adaptive_momentum(candidate, rows, adx_floor=20.0,
                             volume_mult=1.2, min_body_atr=0.5):
    """EMA21/50/200 stack, ADX, RSI band, relative volume and candle strength."""
    i = _signal_index(candidate, rows)
    if i < 205 or i >= len(rows):
        return False
    history = rows[:i+1]
    closes = [x["close"] for x in history]
    c = history[-1]
    ema21, ema50, ema200 = (_ema(closes[-250:], p) for p in (21, 50, 200))
    if not all((ema21, ema50, ema200)):
        return False
    rsi = rsi_value(closes[-50:], 14)
    a = se.atr(history[-20:])
    if rsi is None or not a or a <= 0:
        return False
    vol_avg = sum(x["volume"] for x in history[-21:-1]) / 20
    if vol_avg <= 0 or c["volume"] < vol_avg * volume_mult:
        return False
    if abs(c["close"]-c["open"]) < min_body_atr*a:
        return False
    atr_pct = 100*a/c["close"] if c["close"] else 0
    if not 0.15 <= atr_pct <= 3.0:
        return False
    hourly = [x for x in bt.resample_1h(history)
              if x["time"] + 3_600_000 <= c["time"] + bt.IV]
    adx_value = se.adx(hourly[-80:]) if len(hourly) >= 30 else None
    if adx_value is None or adx_value < adx_floor:
        return False
    if candidate["side"] == "LONG":
        return c["close"] > ema21 > ema50 > ema200 and 50 <= rsi <= 70
    return c["close"] < ema21 < ema50 < ema200 and 30 <= rsi <= 50


def passes_rr(candidate, fee_rate):
    risk = abs(candidate["entry"] - candidate["sl"])
    reward = abs(candidate["tp2"] - candidate["entry"])
    if risk <= 0:
        return False
    gross_rr = reward / risk
    estimated_roundtrip_cost_r = (2.0 * fee_rate + 2.0 * fa.SLIPPAGE_RESERVE) * candidate["entry"] / risk
    return gross_rr >= 1.5 and gross_rr - estimated_roundtrip_cost_r >= 1.25


def limit_fill(candidate, rows, max_wait=4):
    """Conservative trigger-close passive limit; unfilled orders are excluded."""
    start = next((i for i, row in enumerate(rows) if row["time"] == candidate["entry_ms"]), None)
    if start is None:
        return None
    limit_price = float(candidate.get("trigger_close", candidate["entry"]))
    side = candidate["side"]
    for i in range(start, min(len(rows), start + max_wait)):
        candle = rows[i]
        if side == "LONG":
            if candle["open"] <= limit_price:
                fill = candle["open"]
            elif candle["low"] <= limit_price:
                fill = limit_price
            else:
                continue
        else:
            if candle["open"] >= limit_price:
                fill = candle["open"]
            elif candle["high"] >= limit_price:
                fill = limit_price
            else:
                continue
        return {**candidate, "entry": float(fill), "entry_ms": candle["time"],
                "entry_type": "PASSIVE_TRIGGER_CLOSE_LIMIT", "limit_price": limit_price}
    return None


def _stats(rows):
    return bt.metrics(rows)


def summarize_variant(rows, start_ms, end_ms, candles):
    selected = bt.non_overlapping(rows)
    split = start_ms + int((end_ms - start_ms) * 0.60)
    train = [x for x in selected if x["entry_ms"] < split]
    oos = [x for x in selected if x["entry_ms"] >= split]
    capped = bt.portfolio_filter(oos, candles, max_positions=fa.MAX_FULL_RISK_POSITIONS)
    return {
        "all": _stats(selected), "train": _stats(train), "out_of_sample": _stats(oos),
        "oos_portfolio_corr_capped": _stats(capped),
        "oos_cost_sensitivity": bt.cost_sensitivity(oos),
        "oos_portfolio_cost_sensitivity": bt.cost_sensitivity(capped),
    }


def run(days=180, symbols_count=50, out="reports/tradingview_ideas_research.json",
        csv_path="reports/tradingview_ideas_trades.csv"):
    fa.CAPITAL_USD = float(os.getenv("ACCOUNT_EQUITY_USD", "200"))
    fa.DEFAULT_RISK_USD = fa.CAPITAL_USD * fa.RISK_PERCENT
    fa.COINGLASS_MARKET_MAP, fa.TABDEAL_MARKET_MAP = {}, {}
    end_ms = fa.now_ms()
    start_ms = end_ms - max(60, days) * DAY
    symbols = fa.get_liquid_symbols(symbols_count)
    if "btc_usdt" not in symbols:
        symbols = ["btc_usdt"] + symbols[:-1]

    def download(symbol):
        return symbol, bt.fetch_klines_range(symbol, start_ms - 250 * bt.IV, end_ms)

    with ThreadPoolExecutor(max_workers=4) as pool:
        candles = dict(pool.map(download, symbols))
    btc_rows = candles.get("btc_usdt", [])
    if len(btc_rows) < 500:
        raise SystemExit("Insufficient XT BTC history for TradingView idea tests")

    candidates = []
    for symbol, rows in candles.items():
        if len(rows) < 700:
            continue
        for raw in bt.candidate_signals(symbol, rows, btc_rows):
            if not raw["soft_rejects"] and raw["trigger_ms"] >= start_ms:
                candidates.append(se.add_context(raw, rows))

    fees, fee_diag = load_fee_schedule(fa, candles.keys())
    funding, funding_diag = fetch_funding_universe(fa, candles.keys(), start_ms, end_ms)
    funding_summary = {
        "symbols_requested": funding_diag["symbols_requested"],
        "symbols_with_complete_coverage": funding_diag["symbols_with_complete_coverage"],
        "symbols_using_reserve_fallback": funding_diag["symbols_using_reserve_fallback"],
    }
    variants = {
        "baseline_next_open": [],
        "A_regime_vote_2_of_3": [],
        "B_momentum_ema20_pullback": [],
        "C_vwap_ema50_200_rsi": [],
        "D_net_reward_risk_gate": [],
        "E_passive_limit_trigger_close": [],
        "F_donchian20_ema200_breakout": [],
        "G_bollinger_squeeze_release": [],
        "H_adaptive_ema_adx_rsi_volume": [],
    }
    selected_counts = {name: 0 for name in variants}
    for candidate in candidates:
        symbol = candidate["symbol"]
        rows = candles[symbol]
        fee = fee_for_symbol(symbol, fees, fa.TAKER_FEE)
        fund_diag = funding_diag["per_symbol"].get(symbol, {})
        kwargs = {
            "funding_records": funding.get(symbol, []),
            "funding_coverage_complete": fund_diag.get("coverage_complete", False),
            "stop_atr_mult": 1.5, "tp1_r": 1.0, "tp2_r": 2.0, "tp3_r": 3.0,
        }

        variants["baseline_next_open"].append((candidate, rows, fee, kwargs))
        selected_counts["baseline_next_open"] += 1

        if passes_donchian_ema200(candidate, rows):
            variants["F_donchian20_ema200_breakout"].append((candidate, rows, fee, kwargs))
            selected_counts["F_donchian20_ema200_breakout"] += 1

        if passes_squeeze_release(candidate, rows):
            variants["G_bollinger_squeeze_release"].append((candidate, rows, fee, kwargs))
            selected_counts["G_bollinger_squeeze_release"] += 1

        if passes_adaptive_momentum(candidate, rows):
            variants["H_adaptive_ema_adx_rsi_volume"].append((candidate, rows, fee, kwargs))
            selected_counts["H_adaptive_ema_adx_rsi_volume"] += 1

        regime = regime_features(candidate, rows)
        if regime and regime["trend_votes"] >= 2:
            c = {**candidate, "regime_diagnostics": regime}
            variants["A_regime_vote_2_of_3"].append((c, rows, fee, kwargs))
            selected_counts["A_regime_vote_2_of_3"] += 1

        pullback = se.pullback_entry(candidate, rows, max_wait=4, tolerance_atr=0.25)
        if pullback:
            signal_ms = pullback.get("entry_signal_ms", pullback["trigger_ms"])
            history = [x for x in rows if x["time"] <= signal_ms]
            pullback["atr_15m"] = se.atr(history[-60:])
            if pullback["atr_15m"]:
                variants["B_momentum_ema20_pullback"].append((pullback, rows, fee, kwargs))
                selected_counts["B_momentum_ema20_pullback"] += 1

        vwap = vwap_ema_rsi_features(candidate, rows)
        if passes_vwap(candidate, vwap):
            c = {**candidate, "vwap_diagnostics": vwap}
            variants["C_vwap_ema50_200_rsi"].append((c, rows, fee, kwargs))
            selected_counts["C_vwap_ema50_200_rsi"] += 1

        if passes_rr(candidate, fee):
            variants["D_net_reward_risk_gate"].append((candidate, rows, fee, kwargs))
            selected_counts["D_net_reward_risk_gate"] += 1

        limit_candidate = limit_fill(candidate, rows, max_wait=4)
        if limit_candidate:
            history = [x for x in rows if x["time"] <= limit_candidate["trigger_ms"]]
            limit_candidate["atr_15m"] = se.atr(history[-60:])
            if limit_candidate["atr_15m"]:
                variants["E_passive_limit_trigger_close"].append((limit_candidate, rows, fee, kwargs))
                selected_counts["E_passive_limit_trigger_close"] += 1

    trade_rows = {}
    results = {}
    for name, items in variants.items():
        trades = []
        for candidate, rows, fee, kwargs in items:
            symbol = candidate["symbol"]
            trade = se.simulate_custom(
                candidate, rows, fee, cost_multiplier=1.0,
                funding_records=kwargs["funding_records"],
                funding_coverage_complete=kwargs["funding_coverage_complete"],
                stop_atr_mult=kwargs["stop_atr_mult"], tp1_r=kwargs["tp1_r"],
                tp2_r=kwargs["tp2_r"], tp3_r=kwargs["tp3_r"],
            )
            if trade:
                trades.append(trade)
        trade_rows[name] = trades
        results[name] = {
            **summarize_variant(trades, start_ms, end_ms, candles),
            "candidate_count": selected_counts[name],
            "completed_trades": len(trades),
            "funding_complete_symbols": funding_summary["symbols_with_complete_coverage"],
            "funding_fallback_symbols": len(funding_summary["symbols_using_reserve_fallback"]),
        }

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "period_days_requested": days, "symbols_requested": symbols_count,
        "symbols_downloaded": len(candles), "raw_candidates": len(candidates),
        "fee_schedule": fee_diag, "funding_history_summary": {
            "symbols_requested": funding_summary["symbols_requested"],
            "symbols_with_complete_coverage": funding_summary["symbols_with_complete_coverage"],
            "symbols_using_reserve_fallback": funding_summary["symbols_using_reserve_fallback"],
        },
        "variants": results,
        "methodology": {
            "A_regime": "2-of-3 closed-1h votes: ADX>=20, Efficiency Ratio>=0.30, Choppiness<=55",
            "B_pullback": "first EMA20 touch and directional reclaim within four 15m candles; enter next candle open",
            "C_vwap": "UTC-day VWAP, EMA50/200 direction, RSI14 band; all computed from data available at trigger close",
            "D_rr": "TP2 gross reward/risk>=1.5 and estimated post-fee/slippage reward/risk>=1.25",
            "E_limit": "passive limit at trigger close, up to four 15m candles; gap-through fills at open, otherwise touch fills at limit; unfilled orders excluded",
            "F_donchian": "confirmed 20-candle Donchian close breakout aligned with EMA200; prior channel excludes signal candle",
            "G_squeeze": "prior Bollinger(20,2) inside Keltner(20,1.5 ATR) within five bars, then confirmed close outside Bollinger band",
            "H_adaptive": "EMA21/50/200 stack, 1h ADX>=20, RSI directional band, volume>=1.2x prior-20 average, candle body>=0.5 ATR and ATR% 0.15-3.0",
            "execution": "same ATR1.5 / TP1=1R, TP2=2R, TP3=3R exit engine; conservative stop-first; same XT fee, slippage and historical funding accounting",
            "cost_stress": "1x/1.5x/2x repricing; historical realized funding is not scaled",
            "limitations": "Limit queue position, partial fills, maker rebates, and adverse selection are not historically observable; limit results are optimistic on fill mechanics and must not be treated as executable performance. Current-symbol survivorship bias remains.",
        },
    }
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, ensure_ascii=False)
    os.makedirs(os.path.dirname(csv_path) or ".", exist_ok=True)
    fields = sorted({key for rows in trade_rows.values() for row in rows for key in row})
    with open(csv_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["variant"] + fields)
        writer.writeheader()
        for name, rows in trade_rows.items():
            for row in rows:
                writer.writerow({"variant": name, **row})
    print(json.dumps({"raw_candidates": len(candidates), "variants": results,
                      "report": out, "csv": csv_path}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=180)
    parser.add_argument("--symbols", type=int, default=50)
    parser.add_argument("--out", default="reports/tradingview_ideas_research.json")
    parser.add_argument("--csv", default="reports/tradingview_ideas_trades.csv")
    args = parser.parse_args()
    run(args.days, args.symbols, args.out, args.csv)
