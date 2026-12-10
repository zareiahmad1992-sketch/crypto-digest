#!/usr/bin/env python3
"""Walk-forward quality backtest for the 30-symbol XT futures S/R radar.

Uses historical 15m candles, builds only fully closed 30m/1h/4h bars, and
replays the live scanner's confirmed-pivot + ATR-cluster level logic.
No Telegram messages and no exchange orders are sent.
"""
import json
import math
import os
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

import requests

API = "https://fapi.xt.com"
INTERVAL_MS = 15 * 60 * 1000
LOOKBACK_DAYS = int(os.getenv("BACKTEST_DAYS", "30"))
OUT_JSON = "support_resistance_backtest.json"
OUT_MD = "support_resistance_backtest.md"
SYMBOLS = [
    "btc_usdt", "eth_usdt", "bnb_usdt", "xrp_usdt", "sol_usdt",
    "ada_usdt", "doge_usdt", "trx_usdt", "ton_usdt", "link_usdt",
    "avax_usdt", "ltc_usdt", "bch_usdt", "dot_usdt", "uni_usdt",
    "aave_usdt", "etc_usdt", "xlm_usdt", "hbar_usdt", "atom_usdt",
    "near_usdt", "apt_usdt", "arb_usdt", "op_usdt", "inj_usdt",
    "sui_usdt", "fil_usdt", "icp_usdt", "render_usdt", "stx_usdt",
]
TIMEFRAMES = {"30m": 2, "1h": 4, "4h": 16}
OUTCOME_HORIZON_BARS = {"30m": 8, "1h": 16, "4h": 64}
_rate_lock = threading.Lock()
_last_request = 0.0


def get_json(path, params):
    global _last_request
    for attempt in range(4):
        with _rate_lock:
            wait = 0.12 - (time.monotonic() - _last_request)
            if wait > 0:
                time.sleep(wait)
            _last_request = time.monotonic()
        try:
            response = requests.get(API + path, params=params, timeout=20)
            if response.status_code == 429:
                time.sleep(1 + attempt * 2)
                continue
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or payload.get("returnCode") != 0:
                raise RuntimeError(f"XT response error: {str(payload)[:180]}")
            return payload.get("result")
        except (requests.RequestException, ValueError, RuntimeError):
            if attempt == 3:
                raise
            time.sleep(0.5 * (attempt + 1))
    return None


def fetch_15m(symbol, start_ms, end_ms):
    found = {}
    cursor = start_ms
    page_span = 1499 * INTERVAL_MS
    while cursor < end_ms:
        window_end = min(end_ms, cursor + page_span)
        rows = get_json(
            "/future/market/v1/public/q/kline",
            {"symbol": symbol, "interval": "15m", "startTime": cursor,
             "endTime": window_end, "limit": 1500},
        )
        if not isinstance(rows, list):
            raise RuntimeError(f"Invalid kline payload for {symbol}")
        for row in rows:
            try:
                stamp = int(row["t"])
                if stamp < 10**11:
                    stamp *= 1000
                candle = {
                    "time": stamp, "open": float(row["o"]),
                    "high": float(row["h"]), "low": float(row["l"]),
                    "close": float(row["c"]), "volume": float(row.get("v", 0) or 0),
                }
                values = (candle["open"], candle["high"], candle["low"], candle["close"], candle["volume"])
                if (start_ms <= stamp < end_ms and stamp % INTERVAL_MS == 0
                        and all(math.isfinite(value) for value in values)
                        and candle["low"] > 0 and candle["high"] >= candle["low"]
                        and candle["low"] <= min(candle["open"], candle["close"])
                        and candle["high"] >= max(candle["open"], candle["close"])):
                    found[stamp] = candle
            except (KeyError, TypeError, ValueError):
                continue
        cursor = window_end
    candles = [found[k] for k in sorted(found)]
    # Drop incomplete or discontinuous bars; gaps must not be silently bridged.
    return [c for c in candles if c["time"] + INTERVAL_MS <= end_ms]


def resample(rows, width):
    span = width * INTERVAL_MS
    buckets = defaultdict(list)
    for row in rows:
        start = (row["time"] // span) * span
        buckets[start].append(row)
    result = []
    for start, group in sorted(buckets.items()):
        group.sort(key=lambda x: x["time"])
        expected = [start + i * INTERVAL_MS for i in range(width)]
        if [x["time"] for x in group] != expected:
            continue
        result.append({
            "time": start, "open": group[0]["open"],
            "high": max(x["high"] for x in group),
            "low": min(x["low"] for x in group),
            "close": group[-1]["close"],
            "volume": sum(x["volume"] for x in group),
        })
    return result


def atr(rows, period=14):
    if len(rows) < period + 1:
        return 0.0
    ranges = []
    for i in range(1, len(rows)):
        c, previous = rows[i], rows[i - 1]["close"]
        ranges.append(max(c["high"] - c["low"],
                          abs(c["high"] - previous), abs(c["low"] - previous)))
    value = sum(ranges[:period]) / period
    for current in ranges[period:]:
        value = (value * (period - 1) + current) / period
    return value


def grouped_levels(values, tolerance):
    groups = []
    for value in sorted(values):
        if not groups or abs(value - groups[-1][-1]) > tolerance:
            groups.append([value])
        else:
            groups[-1].append(value)
    return [{"price": sum(g) / len(g), "touches": len(g)} for g in groups]


def find_levels(history):
    """Same pivot window, ATR merge tolerance and near-level tolerance as live radar."""
    if len(history) < 60:
        return None
    price = history[-1]["close"]
    volatility = atr(history)
    if price <= 0 or volatility <= 0:
        return None
    highs, lows = [], []
    start = max(3, len(history) - 120)
    for i in range(start, len(history) - 3):
        window = history[i - 3:i + 4]
        h, low = history[i]["high"], history[i]["low"]
        hs, ls = [x["high"] for x in window], [x["low"] for x in window]
        if h == max(hs) and hs.count(h) == 1:
            highs.append(h)
        if low == min(ls) and ls.count(low) == 1:
            lows.append(low)
    merge_tol = max(volatility * 0.25, price * 0.001)
    supports = [x for x in grouped_levels(lows, merge_tol) if x["price"] < price]
    resistances = [x for x in grouped_levels(highs, merge_tol) if x["price"] > price]
    return {
        "support": max(supports, key=lambda x: x["price"]) if supports else None,
        "resistance": min(resistances, key=lambda x: x["price"]) if resistances else None,
        "atr": volatility,
        "tolerance": max(volatility * 0.18, price * 0.0012),
    }


def bar_touch_distance(candle, level, tolerance):
    """Return distance to a level when the candle range intersects its tolerance."""
    if candle["high"] < level - tolerance or candle["low"] > level + tolerance:
        return None
    if candle["low"] <= level <= candle["high"]:
        return 0.0
    return min(abs(candle["high"] - level), abs(candle["low"] - level))


def classify_outcome(event, future):
    level, side, volatility = event["level"], event["side"], event["atr"]
    if side == "support":
        favorable = max(x["high"] for x in future) - event["price"]
        adverse = event["price"] - min(x["low"] for x in future)
    else:
        favorable = event["price"] - min(x["low"] for x in future)
        adverse = max(x["high"] for x in future) - event["price"]
    threshold = 0.5 * volatility
    good, bad = favorable >= threshold, adverse >= threshold
    if good and not bad:
        label = "clean_bounce"
    elif bad and not good:
        label = "break_or_fail"
    elif good and bad:
        label = "both_sides_hit"
    else:
        label = "no_followthrough"
    return label, favorable / volatility, adverse / volatility


def backtest_symbol(symbol, rows):
    if len(rows) < 60 * 16 + 8:
        return [], {"symbol": symbol, "status": "insufficient_history", "candles_15m": len(rows)}
    htf = {tf: resample(rows, width) for tf, width in TIMEFRAMES.items()}
    ends = {tf: [x["time"] + width * INTERVAL_MS for x in bars]
            for (tf, width), bars in zip(TIMEFRAMES.items(), htf.values())}
    events, last_event = [], {}
    for i, candle in enumerate(rows):
        event_time = candle["time"] + INTERVAL_MS
        for tf, bars in htf.items():
            horizon = OUTCOME_HORIZON_BARS[tf]
            if i + horizon >= len(rows):
                continue
            # Do not score a forward outcome across missing 15m bars.
            if any(rows[i + offset]["time"] != candle["time"] + offset * INTERVAL_MS
                   for offset in range(1, horizon + 1)):
                continue
            # Only use higher-timeframe bars that had fully closed at this timestamp.
            available = 0
            while available < len(ends[tf]) and ends[tf][available] <= event_time:
                available += 1
            history = bars[max(0, available - 120):available]
            levels = find_levels(history)
            if not levels:
                continue
            for side in ("support", "resistance"):
                item = levels[side]
                if not item:
                    continue
                level, tolerance = item["price"], levels["tolerance"]
                # Live radar polls the ticker intrabar; OHLC range intersection is
                # the closest reproducible historical proxy for that touch.
                touch_distance = bar_touch_distance(candle, level, tolerance)
                if touch_distance is None:
                    continue
                dedupe_key = (tf, side)
                previous = last_event.get(dedupe_key)
                if previous and i - previous["index"] <= 4 and abs(level - previous["level"]) <= 2 * max(tolerance, previous["tolerance"]):
                    continue
                last_event[dedupe_key] = {"index": i, "level": level, "tolerance": tolerance}
                if side == "support":
                    confirmed = candle["low"] <= level + tolerance and candle["close"] > level
                else:
                    confirmed = candle["high"] >= level - tolerance and candle["close"] < level
                event = {
                    "symbol": symbol, "timeframe": tf, "side": side,
                    "timestamp": event_time, "level": level, "price": candle["close"],
                    "distance_pct": touch_distance / level * 100,
                    "atr": levels["atr"], "cluster_touches": item["touches"],
                    "confirmed_15m": confirmed,
                }
                outcome, favorable_r, adverse_r = classify_outcome(
                    event, rows[i + 1:i + 1 + horizon]
                )
                event.update({"outcome": outcome, "favorable_atr": favorable_r,
                              "adverse_atr": adverse_r, "horizon_15m_bars": horizon})
                events.append(event)
    return events, {"symbol": symbol, "status": "ok", "candles_15m": len(rows),
                    "bars_30m": len(htf["30m"]), "bars_1h": len(htf["1h"]),
                    "bars_4h": len(htf["4h"])}


def summarize(events):
    def bucket_metrics(items):
        counts = defaultdict(int)
        for item in items:
            counts[item["outcome"]] += 1
        n = len(items)
        return {
            "events": n,
            "clean_bounce_pct": round(100 * counts["clean_bounce"] / n, 2) if n else 0,
            "break_or_fail_pct": round(100 * counts["break_or_fail"] / n, 2) if n else 0,
            "both_sides_hit_pct": round(100 * counts["both_sides_hit"] / n, 2) if n else 0,
        }

    result = {}
    for tf in TIMEFRAMES:
        selected = [e for e in events if e["timeframe"] == tf]
        counts = defaultdict(int)
        for event in selected:
            counts[event["outcome"]] += 1
        n = len(selected)
        confirmed = [e for e in selected if e["confirmed_15m"]]
        result[tf] = {
            "events": n,
            "clean_bounce": counts["clean_bounce"],
            "break_or_fail": counts["break_or_fail"],
            "both_sides_hit": counts["both_sides_hit"],
            "no_followthrough": counts["no_followthrough"],
            "clean_bounce_pct": round(100 * counts["clean_bounce"] / n, 2) if n else 0,
            "break_or_fail_pct": round(100 * counts["break_or_fail"] / n, 2) if n else 0,
            "both_sides_hit_pct": round(100 * counts["both_sides_hit"] / n, 2) if n else 0,
            "confirmed_15m_events": len(confirmed),
            "confirmed_clean_bounce_pct": round(
                100 * sum(e["outcome"] == "clean_bounce" for e in confirmed) / len(confirmed), 2
            ) if confirmed else 0,
            "average_cluster_touches": round(
                sum(e["cluster_touches"] for e in selected) / n, 2
            ) if n else 0,
            "by_pivot_strength": {
                "one_pivot": bucket_metrics([e for e in selected if e["cluster_touches"] == 1]),
                "two_or_more_pivots": bucket_metrics([e for e in selected if e["cluster_touches"] >= 2]),
                "confirmed_and_two_or_more": bucket_metrics([
                    e for e in selected if e["confirmed_15m"] and e["cluster_touches"] >= 2
                ]),
            },
        }
    return result


def main():
    end_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    start_ms = end_ms - LOOKBACK_DAYS * 24 * 60 * 60 * 1000
    fetched, failures = {}, []
    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs = {pool.submit(fetch_15m, symbol, start_ms, end_ms): symbol for symbol in SYMBOLS}
        for job in as_completed(jobs):
            symbol = jobs[job]
            try:
                fetched[symbol] = job.result()
                print(f"[DATA] {symbol}: {len(fetched[symbol])} complete 15m candles")
            except Exception as exc:
                failures.append({"symbol": symbol, "error": type(exc).__name__})
                print(f"[DATA-ERROR] {symbol}: {type(exc).__name__}")
    all_events, coverage = [], []
    for symbol in SYMBOLS:
        rows = fetched.get(symbol, [])
        events, status = backtest_symbol(symbol, rows)
        all_events.extend(events)
        coverage.append(status)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "lookback_days": LOOKBACK_DAYS,
        "symbols_requested": len(SYMBOLS),
        "symbols_fetched": len(fetched),
        "symbols_with_sufficient_history": sum(x["status"] == "ok" for x in coverage),
        "fetch_failures": failures,
        "timeframe_results": summarize(all_events),
        "coverage": coverage,
        "events": all_events,
        "methodology": {
            "data": "XT historical 15m OHLCV; complete 30m/1h/4h bars resampled from 15m",
            "lookahead": "Only fully closed higher-timeframe bars and confirmed pivots are used",
            "touch": "15m OHLC range intersects the live scanner ATR/price tolerance; candle close is the conservative forward-outcome reference",
            "confirmation": "Same latest completed 15m candle wick-through and close-back check",
            "outcome": "Next four 15m candles; clean bounce requires >=0.5 ATR favorable excursion and <0.5 ATR adverse excursion",
            "limitations": "Outcome horizons are 2h for 30m, 4h for 1h and 16h for 4h; OHLC path within each 15m candle is unknown; both-sides-hit is kept separate, not counted as success",
            "execution": "No fees are applied because this evaluates level quality, not a trade-entry strategy",
        },
    }
    with open(OUT_JSON, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    lines = [
        "# Futures support/resistance walk-forward backtest",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Window: {LOOKBACK_DAYS} days",
        f"- Symbols fetched: {len(fetched)}/{len(SYMBOLS)}",
        f"- Symbols with sufficient history: {report['symbols_with_sufficient_history']}/{len(SYMBOLS)}",
        "",
        "| Timeframe | Events | Clean bounce | Break/fail | Both sides hit | 15m-confirmed events | Confirmed clean bounce |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for tf, row in report["timeframe_results"].items():
        lines.append(
            f"| {tf} | {row['events']} | {row['clean_bounce_pct']}% "
            f"({row['clean_bounce']}) | {row['break_or_fail_pct']}% "
            f"({row['break_or_fail']}) | {row['both_sides_hit_pct']}% "
            f"({row['both_sides_hit']}) | {row['confirmed_15m_events']} | "
            f"{row['confirmed_clean_bounce_pct']}% |"
        )
        strength = row["by_pivot_strength"]
        lines.append(
            f"\n**{tf} pivot-strength split:** one pivot: "
            f"{strength['one_pivot']['clean_bounce_pct']}% clean "
            f"({strength['one_pivot']['events']} events); two or more pivots: "
            f"{strength['two_or_more_pivots']['clean_bounce_pct']}% clean "
            f"({strength['two_or_more_pivots']['events']} events); "
            f"15m-confirmed + 2+ pivots: "
            f"{strength['confirmed_and_two_or_more']['clean_bounce_pct']}% clean "
            f"({strength['confirmed_and_two_or_more']['events']} events)."
        )
    lines.extend(["", "## Methodology", ""])
    lines.extend(f"- {key}: {value}" for key, value in report["methodology"].items())
    lines.extend(["", "## Data coverage", ""])
    lines.extend(f"- {x['symbol']}: {x['status']}, {x.get('candles_15m', 0)} candles"
                 for x in coverage)
    with open(OUT_MD, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    print("[BACKTEST-SUMMARY] " + json.dumps(report["timeframe_results"], ensure_ascii=False))
    if report["symbols_with_sufficient_history"] < 20:
        raise SystemExit("Insufficient data coverage: fewer than 20 symbols completed the backtest")


if __name__ == "__main__":
    main()
