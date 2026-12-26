#!/usr/bin/env python3
"""Read-only forward paper validation for the BOSWaves LONG Breakout+S/R candidate.

No Telegram, no exchange orders, and no production state is read or modified.
Run every 15 minutes from GitHub Actions; state is persisted on the research branch.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import supertrend_extensions as bos

STATE = Path("data/boswaves_long_paper_state.json")
REPORT = Path("reports/boswaves_long_paper_latest.json")
SIGNAL_STEP = bos.INTERVAL_MS["15m"]
MONITOR_STEP = bos.INTERVAL_MS["5m"]
FEE_SIDE = 0.0006
SLIP_SIDE = 0.0003
VALIDATION_MIN_DAYS = 14
VALIDATION_MAX_DAYS = 28
MIN_CLOSED_TRADES = 30


def read_state(path: Path = STATE) -> dict:
    if not path.exists():
        return {"schema_version": 1, "started_at_ms": None, "symbols": {},
                "open_trades": {}, "closed_trades": [], "cycles": 0}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise RuntimeError("Paper state schema invalid; refusing to reset validation history.")
    data.setdefault("symbols", {})
    data.setdefault("open_trades", {})
    data.setdefault("closed_trades", [])
    data.setdefault("cycles", 0)
    return data


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def adx_series(rows: list[dict], period: int = 14) -> list[float | None]:
    n = len(rows)
    out = [None] * n
    if n < period * 2 + 1:
        return out
    trs, plus, minus = [], [], []
    for i in range(1, n):
        cur, prev = rows[i], rows[i - 1]
        up, down = cur["high"] - prev["high"], prev["low"] - cur["low"]
        trs.append(max(cur["high"] - cur["low"], abs(cur["high"] - prev["close"]),
                       abs(cur["low"] - prev["close"])))
        plus.append(up if up > down and up > 0 else 0.0)
        minus.append(down if down > up and down > 0 else 0.0)
    def wilder(values):
        value = sum(values[:period]) / period
        result = [None] * (period - 1) + [value]
        for x in values[period:]:
            value = (value * (period - 1) + x) / period
            result.append(value)
        return result
    atr, p, m = wilder(trs), wilder(plus), wilder(minus)
    dx = []
    for i in range(len(trs)):
        if atr[i] is None or atr[i] <= 0:
            dx.append(None)
        else:
            pdi, mdi = 100 * p[i] / atr[i], 100 * m[i] / atr[i]
            dx.append(100 * abs(pdi - mdi) / (pdi + mdi) if pdi + mdi else 0.0)
    seed = [dx[j] for j in range(period - 1, 2 * period - 1) if dx[j] is not None]
    if len(seed) < period:
        return out
    value = sum(seed) / period
    out[2 * period - 1] = value
    for j in range(2 * period - 1, len(dx)):
        if dx[j] is not None:
            value = (value * (period - 1) + dx[j]) / period
            out[j + 1] = value
    return out


def confirmed_pivots(rows: list[dict], i: int, lookback: int = 180):
    highs, lows = [], []
    end, start = i - 3, max(3, i - 3 - lookback)
    for j in range(start, end + 1):
        w = rows[j - 3:j + 4]
        if len(w) != 7:
            continue
        hs, ls = [x["high"] for x in w], [x["low"] for x in w]
        if rows[j]["high"] == max(hs) and hs.count(rows[j]["high"]) == 1:
            highs.append((j, rows[j]["high"]))
        if rows[j]["low"] == min(ls) and ls.count(rows[j]["low"]) == 1:
            lows.append((j, rows[j]["low"]))
    return highs, lows


def features_at(rows: list[dict], i: int, atr, adx):
    c = rows[i]
    prior = rows[max(0, i - 20):i]
    breakout = len(prior) >= 20 and c["close"] > max(x["high"] for x in prior)
    highs, lows = confirmed_pivots(rows, i)
    if len(highs) >= 2 and len(lows) >= 2:
        trend = highs[-1][1] > highs[-2][1] and lows[-1][1] > lows[-2][1]
    else:
        trend = False
    obstacles = [p for _, p in highs if p > c["close"]]
    nearest = min(obstacles) if obstacles else None
    return {"breakout": breakout, "trend_structure": trend,
            "range": adx is not None and adx >= 18.0,
            "nearest_obstacle": nearest, "atr": atr}


def replay_monitor_bar(side, entry, active_stop, target_prices, hit_targets, bar):
    stop_hit = bar["low"] <= active_stop if side == 1 else bar["high"] >= active_stop
    if stop_hit:
        op = float(bar["open"])
        exit_price = min(float(active_stop), op) if side == 1 else max(float(active_stop), op)
        return active_stop, hit_targets, ("SL_after_TP" if hit_targets else "SL"), exit_price
    for k, price in enumerate(target_prices, 1):
        if k in hit_targets:
            continue
        touched = bar["high"] >= price if side == 1 else bar["low"] <= price
        if touched:
            hit_targets.append(k)
            candidate = float(entry) if k == 1 else float(target_prices[k - 2])
            active_stop = max(float(active_stop), candidate) if side == 1 else min(float(active_stop), candidate)
    if len(hit_targets) == 4:
        return active_stop, hit_targets, "TP4", float(target_prices[3])
    return active_stop, hit_targets, None, None


def net_r(trade: dict, multiplier: float = 1.0) -> float:
    gross = (float(trade["exit"]) - float(trade["entry"])) / float(trade["risk"])
    cost = (float(trade["entry"]) + float(trade["exit"])) * (FEE_SIDE + SLIP_SIDE) / float(trade["risk"])
    return gross - cost * multiplier


def metrics(trades: list[dict], multiplier: float = 1.0) -> dict:
    values = [net_r(t, multiplier) for t in trades]
    if not values:
        return {"n": 0, "net_r": 0.0, "expectancy_r": None, "pf": None, "win_rate_pct": None}
    gains = sum(v for v in values if v > 0)
    losses = -sum(v for v in values if v < 0)
    return {
        "n": len(values),
        "net_r": round(sum(values), 4),
        "expectancy_r": round(sum(values) / len(values), 5),
        "pf": round(gains / losses, 4) if losses else None,
        "win_rate_pct": round(100 * sum(v > 0 for v in values) / len(values), 2),
    }


def close_trade(state: dict, symbol: str, exit_price: float, reason: str, exit_ms: int) -> None:
    trade = state["open_trades"].pop(symbol)
    trade.update({"exit": float(exit_price), "exit_reason": reason, "exit_ms": int(exit_ms),
                  "closed_at": datetime.now(timezone.utc).isoformat()})
    for mult in (1.0, 1.5, 2.0):
        trade[f"net_{str(mult).replace('.', '_')}x_r"] = round(net_r(trade, mult), 5)
    state["closed_trades"].append(trade)


def monitor_trade(state: dict, symbol: str, bars: list[dict], now_ms: int, until_ms: int | None = None) -> None:
    trade = state["open_trades"].get(symbol)
    if not trade:
        return
    after = max(int(trade["last_monitor_ts"]), int(trade["signal_close_ms"]))
    closed = [b for b in bars if int(b["timestamp_ms"]) > after
              and int(b["timestamp_ms"]) + MONITOR_STEP <= now_ms
              and (until_ms is None or int(b["timestamp_ms"]) + MONITOR_STEP < until_ms)]
    for bar in closed:
        stop, hits, outcome, price = replay_monitor_bar(
            1, float(trade["entry"]), float(trade["active_stop"]),
            trade["targets"], list(trade["tp_hits"]), bar)
        trade["active_stop"] = float(stop)
        trade["tp_hits"] = list(hits)
        trade["last_monitor_ts"] = int(bar["timestamp_ms"])
        if outcome:
            close_trade(state, symbol, float(price), outcome, int(bar["timestamp_ms"]) + MONITOR_STEP)
            return


def run_once(state_path: Path = STATE, report_path: Path = REPORT) -> dict:
    now_ms = int(time.time() * 1000)
    state = read_state(state_path)
    if state["started_at_ms"] is None:
        state["started_at_ms"] = now_ms

    universe = bos.select_top_performers(limit=40, min_turnover_usdt=250_000)
    selected = {x["symbol"] for x in universe}
    selected.update(state["open_trades"].keys())
    cycle = {"started_at": datetime.now(timezone.utc).isoformat(),
             "symbols_selected": len(selected), "errors": [], "new_long_candidates": 0,
             "accepted_entries": 0, "ignored_short_flips": 0}

    for symbol in sorted(selected):
        try:
            rows_all = bos.fetch_candles(symbol, "15m", 300)
            rows = [c for c in rows_all if int(c["timestamp_ms"]) + SIGNAL_STEP <= now_ms]
            if len(rows) < 102:
                raise RuntimeError(f"only {len(rows)} closed 15m candles")
            calc = bos.calculate(rows)
            flips = calc["flips"]
            last_candle = rows[-1]
            item = state["symbols"].setdefault(symbol, {})
            last_flip = flips[-1] if flips else None
            latest_flip_ts = int(last_flip["timestamp_ms"]) if last_flip else 0
            watermark = item.get("last_flip_ts")

            # First observation establishes a watermark and never imports historical entries.
            if watermark is None:
                item["last_flip_ts"] = latest_flip_ts
            else:
                monitor_rows = bos.fetch_candles(symbol, "5m", 500)
                monitor_closed = [c for c in monitor_rows
                                  if int(c["timestamp_ms"]) + MONITOR_STEP <= now_ms]
                open_trade = state["open_trades"].get(symbol)
                is_new_flip = bool(last_flip and latest_flip_ts > int(watermark))
                reversal_close_ms = latest_flip_ts + SIGNAL_STEP if is_new_flip and last_flip["direction"] == "bearish" else None
                if open_trade:
                    monitor_trade(state, symbol, monitor_closed, now_ms, reversal_close_ms)
                    open_trade = state["open_trades"].get(symbol)

                if is_new_flip:
                    # Close the prior LONG at the actual confirmed reversal candle close.
                    if open_trade and last_flip["direction"] == "bearish":
                        flip_candle = next(c for c in rows if int(c["timestamp_ms"]) == latest_flip_ts)
                        close_trade(state, symbol, float(flip_candle["close"]),
                                    "reversal", reversal_close_ms)
                        open_trade = None

                    item["last_flip_ts"] = latest_flip_ts
                    if last_flip["direction"] == "bearish":
                        cycle["ignored_short_flips"] += 1
                    elif (last_flip["direction"] == "bullish"
                          and latest_flip_ts == int(last_candle["timestamp_ms"])
                          and open_trade is None):
                        idx = len(rows) - 1
                        atrs = bos._wilder_atr(rows, 14)
                        adxs = adx_series(rows)
                        feature = features_at(rows, idx, 1, atrs[idx], adxs[idx])
                        obstacle = feature.get("nearest_obstacle")
                        entry = float(last_flip["flip_price"])
                        stop = last_flip.get("stop_line")
                        targets = [float(t["price"]) for t in (last_flip.get("targets") or [])[:4]]
                        risk = entry - float(stop) if stop is not None else 0.0
                        sr_room = obstacle is None or (float(obstacle) - entry) / risk >= 1.0 if risk > 0 else False
                        if feature.get("breakout") and sr_room and risk > 0 and len(targets) == 4 and all(p > entry for p in targets):
                            cycle["new_long_candidates"] += 1
                            state["open_trades"][symbol] = {
                                "symbol": symbol, "side": "LONG", "entry": entry, "initial_stop": float(stop),
                                "active_stop": float(stop), "risk": risk, "targets": targets, "tp_hits": [],
                                "signal_ts": latest_flip_ts, "signal_close_ms": latest_flip_ts + SIGNAL_STEP,
                                "last_monitor_ts": latest_flip_ts + SIGNAL_STEP,
                                "entry_at": datetime.now(timezone.utc).isoformat(),
                                "filter": "breakout+sr_room",
                            }
                            cycle["accepted_entries"] += 1
                # Keep all existing open positions tracked even if coin leaves the current 40.
                if symbol in state["open_trades"]:
                    trade = state["open_trades"][symbol]
                    trade["last_seen_cycle_ms"] = now_ms
        except Exception as exc:
            cycle["errors"].append({"symbol": symbol, "error": f"{type(exc).__name__}: {str(exc)[:180]}"})

    state["cycles"] = int(state.get("cycles", 0)) + 1
    state["last_cycle_at"] = datetime.now(timezone.utc).isoformat()
    elapsed_days = max(0.0, (now_ms - int(state["started_at_ms"])) / 86_400_000)
    closed = state["closed_trades"]
    m1, m15, m2 = (metrics(closed, x) for x in (1.0, 1.5, 2.0))
    enough_time = elapsed_days >= VALIDATION_MIN_DAYS
    enough_trades = len(closed) >= MIN_CLOSED_TRADES
    if enough_time and enough_trades:
        decision = "PASS" if (m2["expectancy_r"] is not None and m2["expectancy_r"] > 0
                              and m2["pf"] is not None and m2["pf"] > 1.0) else "FAIL"
        complete = True
    elif elapsed_days >= VALIDATION_MAX_DAYS:
        decision, complete = "INSUFFICIENT_SAMPLE", True
    else:
        decision, complete = "COLLECTING", False

    report = {
        "mode": "research_only_paper_validation_no_telegram_no_exchange_orders",
        "candidate": "BOSWaves LONG; 15m confirmed flip; prior-20-bar breakout; confirmed opposing 3x3 pivot room >= 1R",
        "monitor": "closed 5m bars; stop-first; TP1 moves stop to breakeven next bar; TP2+ moves stop to prior target next bar; TP4 closes; opposite 15m flip closes at confirmed close",
        "costs": {"taker_fee_per_side": FEE_SIDE, "slippage_per_side": SLIP_SIDE,
                  "stress_multipliers": [1.0, 1.5, 2.0]},
        "started_at_ms": state["started_at_ms"], "elapsed_days": round(elapsed_days, 3),
        "minimum_days": VALIDATION_MIN_DAYS, "maximum_days": VALIDATION_MAX_DAYS,
        "minimum_closed_trades": MIN_CLOSED_TRADES, "cycles": state["cycles"],
        "closed_trades": len(closed), "open_trades": len(state["open_trades"]),
        "metrics": {"1x": m1, "1.5x": m15, "2x": m2},
        "decision": decision, "complete": complete,
        "last_cycle": cycle, "closed_trade_log": closed,
        "open_trade_log": list(state["open_trades"].values()),
    }
    write_json(state_path, state)
    write_json(report_path, report)
    return report


if __name__ == "__main__":
    result = run_once()
    print(json.dumps({k: result[k] for k in (
        "elapsed_days", "cycles", "closed_trades", "open_trades", "metrics", "decision", "complete", "last_cycle"
    )}, ensure_ascii=False, indent=2))
