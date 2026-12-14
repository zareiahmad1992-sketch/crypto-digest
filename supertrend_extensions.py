"""Read-only BOSWaves Supertrend Extensions radar for XT USDT perpetuals.

Build marker: main-branch execution trigger 2026-12-14.

Faithful computational port of the supplied Pine v6 core:
ATR(14), multiplier 5, SMA(high-low, 100) * 2.7 deviation levels,
four projected targets, and crossing-volume annotations.

This module never places orders and never sends Telegram messages.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = "https://fapi.xt.com"
SYMBOL_LIST = f"{BASE}/future/market/v1/public/symbol/list"
TICKERS = f"{BASE}/future/market/v1/public/q/tickers"
KLINE = f"{BASE}/future/market/v1/public/q/kline"
DEFAULT_INTERVAL = "15m"
INTERVAL_MS = {"5m": 300_000, "15m": 900_000, "30m": 1_800_000, "1h": 3_600_000, "4h": 14_400_000}


def _get_json(url: str, params: dict | None = None, timeout: int = 20, opener=urllib.request.urlopen):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "crypto-digest-boswaves-radar/1"})
    last = None
    for attempt in range(4):
        try:
            with opener(req, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, dict) or payload.get("returnCode") not in (0, "0", None):
                raise ValueError(f"XT API error: {payload!r}")
            return payload
        except Exception as exc:
            last = exc
            if attempt == 3:
                raise
            time.sleep(0.5 * (2 ** attempt))
    raise RuntimeError(str(last))


def _rows(payload: dict) -> list:
    result = payload.get("result")
    if not isinstance(result, list):
        raise ValueError("XT response result must be a list")
    return result


def select_top_performers(limit: int = 40, min_turnover_usdt: float = 250_000,
                          fetch_json=_get_json) -> list[dict]:
    """Select top 24h percentage gainers among active XT USDT perpetuals.

    Turnover is a hard liquidity floor. Ranking is by (close/open - 1), descending.
    If XT metadata or required ticker fields are unavailable, fail closed.
    """
    configs = _rows(fetch_json(SYMBOL_LIST))
    tickers = _rows(fetch_json(TICKERS))
    config_by_symbol = {str(x.get("symbol") or x.get("pair") or "").lower(): x
                        for x in configs if isinstance(x, dict)}
    ranked = []
    for row in tickers:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("s") or row.get("symbol") or "").lower()
        cfg = config_by_symbol.get(symbol)
        if not symbol.endswith("_usdt") or not isinstance(cfg, dict):
            continue
        contract_type = str(cfg.get("contractType") or "").lower()
        quote = str(cfg.get("quoteCoin") or "usdt").lower()
        if contract_type and contract_type not in {"perpetual", "perpetual_contract"}:
            continue
        if quote != "usdt" or cfg.get("tradeSwitch") is False:
            continue
        try:
            open_price = float(row.get("o"))
            close_price = float(row.get("c"))
            turnover = float(row.get("v") or 0)
        except (TypeError, ValueError):
            continue
        if open_price <= 0 or close_price <= 0 or turnover < min_turnover_usdt:
            continue
        change_pct = (close_price / open_price - 1.0) * 100.0
        if change_pct <= 0:
            continue
        ranked.append({"symbol": symbol, "change_24h_pct": change_pct,
                       "turnover_24h_usdt": turnover, "last_price": close_price})
    ranked.sort(key=lambda x: (x["change_24h_pct"], x["turnover_24h_usdt"]), reverse=True)
    return ranked[:max(1, min(int(limit), 40))]


def _timestamp_ms(value) -> int:
    n = int(value)
    if n >= 1_000_000_000_000:
        return n
    if n >= 1_000_000_000:
        return n * 1000
    raise ValueError(f"Unrecognized XT candle timestamp: {value!r}")


def parse_candles(payload: dict, symbol: str) -> list[dict]:
    result = _rows(payload)
    candles = []
    for row in result:
        if not isinstance(row, dict):
            continue
        ts = _timestamp_ms(row["t"])
        candle_symbol = str(row.get("s") or symbol).lower()
        if candle_symbol != symbol.lower():
            raise ValueError(f"XT symbol mismatch: {candle_symbol} != {symbol}")
        candle = {"timestamp_ms": ts, "open": float(row["o"]), "high": float(row["h"]),
                  "low": float(row["l"]), "close": float(row["c"]),
                  "volume": float(row.get("a") or 0.0)}
        if candle["low"] <= 0 or candle["high"] < candle["low"] or candle["close"] <= 0:
            raise ValueError(f"Invalid OHLC candle for {symbol} at {ts}")
        candles.append(candle)
    candles.sort(key=lambda x: x["timestamp_ms"])
    deduped = {}
    for candle in candles:
        deduped[candle["timestamp_ms"]] = candle
    return list(deduped.values())


def fetch_candles(symbol: str, interval: str = DEFAULT_INTERVAL, limit: int = 300,
                  fetch_json=_get_json) -> list[dict]:
    if interval not in INTERVAL_MS:
        raise ValueError(f"Unsupported interval: {interval}")
    payload = fetch_json(KLINE, {"symbol": symbol, "interval": interval, "limit": max(150, min(int(limit), 1500))})
    return parse_candles(payload, symbol)


def _wilder_atr(candles: list[dict], period: int) -> list[float | None]:
    tr = []
    for i, c in enumerate(candles):
        prev_close = candles[i - 1]["close"] if i else c["close"]
        tr.append(max(c["high"] - c["low"], abs(c["high"] - prev_close), abs(c["low"] - prev_close)))
    out = [None] * len(candles)
    if len(tr) < period:
        return out
    value = sum(tr[:period]) / period
    out[period - 1] = value
    for i in range(period, len(tr)):
        value = (value * (period - 1) + tr[i]) / period
        out[i] = value
    return out


def calculate(candles: list[dict], atr_length: int = 14, atr_multiplier: float = 5.0,
              deviation_multiplier: float = 2.7, deviation_count: int = 4) -> dict:
    """Calculate trend flips and active/crossed extension targets on chronological bars."""
    if atr_length < 1 or not 1 <= deviation_count <= 6:
        raise ValueError("Invalid indicator parameters")
    if len(candles) < max(atr_length, 100) + 2:
        raise ValueError("At least 102 chronological candles are required")
    candles = sorted(candles, key=lambda x: x["timestamp_ms"])
    atrs = _wilder_atr(candles, atr_length)
    trail_upper = trail_lower = None
    trend = 0
    previous_trend = 0
    active_levels = []
    flips = []
    bars = []
    ranges = [float(c["high"]) - float(c["low"]) for c in candles]
    for i, candle in enumerate(candles):
        atr = atrs[i]
        if atr is None:
            bars.append({"timestamp_ms": candle["timestamp_ms"], "trend": 0, "st_line": None,
                         "flip": None, "targets": []})
            continue
        raw_upper = (candle["high"] + candle["low"]) / 2.0 + atr * atr_multiplier
        raw_lower = (candle["high"] + candle["low"]) / 2.0 - atr * atr_multiplier
        prev_close = candles[i - 1]["close"] if i else None
        prior_upper, prior_lower = trail_upper, trail_lower
        trail_lower = (max(raw_lower, prior_lower) if prior_lower is not None and prev_close > prior_lower else raw_lower)
        trail_upper = (min(raw_upper, prior_upper) if prior_upper is not None and prev_close < prior_upper else raw_upper)
        previous_trend = trend
        if candle["close"] > trail_upper:
            trend = 1
        if candle["close"] < trail_lower:
            trend = -1
        flip = None
        if trend != previous_trend and previous_trend != 0:
            flip = "bullish" if trend == 1 else "bearish"
            dist = (sum(ranges[i - 99:i + 1]) / 100.0) * deviation_multiplier if i >= 99 else None
            active_levels = []
            if dist is not None:
                for n in range(1, deviation_count + 1):
                    level = candle["close"] + dist * n if trend == 1 else candle["close"] - dist * n
                    active_levels.append({"index": n, "price": level, "crossed": False,
                                          "crossed_at_ms": None, "crossing_volume": None})
            flips.append({"timestamp_ms": candle["timestamp_ms"], "direction": flip,
                          "flip_price": candle["close"], "deviation_distance": dist,
                          "targets": [x.copy() for x in active_levels]})
        prev_high = candles[i - 1]["high"] if i else None
        prev_low = candles[i - 1]["low"] if i else None
        for level in active_levels:
            if level["crossed"]:
                continue
            crossed = (trend == 1 and candle["high"] > level["price"] and prev_high is not None and prev_high <= level["price"])
            crossed = crossed or (trend == -1 and candle["low"] < level["price"] and prev_low is not None and prev_low >= level["price"])
            if crossed:
                level["crossed"] = True
                level["crossed_at_ms"] = candle["timestamp_ms"]
                level["crossing_volume"] = candle["volume"]
        st_line = trail_lower if trend == 1 else trail_upper
        bars.append({"timestamp_ms": candle["timestamp_ms"], "trend": trend, "st_line": st_line,
                     "flip": flip, "targets": [x.copy() for x in active_levels]})
    last = bars[-1]
    return {"trend": "bullish" if last["trend"] == 1 else "bearish" if last["trend"] == -1 else "neutral",
            "last_bar": last, "flips": flips, "active_targets": last["targets"],
            "parameters": {"atr_length": atr_length, "atr_multiplier": atr_multiplier,
                           "deviation_multiplier": deviation_multiplier, "deviation_count": deviation_count}}


def scan(limit: int = 40, interval: str = DEFAULT_INTERVAL, min_turnover_usdt: float = 250_000,
         output: str = "artifacts/boswaves_supertrend_radar.json") -> dict:
    universe = select_top_performers(limit=limit, min_turnover_usdt=min_turnover_usdt)
    results, errors = [], []
    for item in universe:
        try:
            candles = fetch_candles(item["symbol"], interval=interval, limit=300)
            # Only fully closed candles are eligible. XT candle timestamp is candle open time.
            now = int(time.time() * 1000)
            step = INTERVAL_MS[interval]
            closed = [c for c in candles if c["timestamp_ms"] + step <= now]
            if len(closed) < 102:
                raise ValueError(f"Insufficient closed candles: {len(closed)}")
            indicator = calculate(closed)
            results.append({**item, "timeframe": interval, "closed_candles": len(closed), **indicator})
        except Exception as exc:
            errors.append({"symbol": item["symbol"], "error": f"{type(exc).__name__}: {str(exc)[:180]}"})
    report = {"generated_at": datetime.now(timezone.utc).isoformat(), "mode": "read_only_no_telegram_no_orders",
              "universe_rule": "top positive 24h percentage gainers among active XT USDT perpetuals; turnover floor enforced",
              "requested_limit": limit, "selected_symbols": [x["symbol"] for x in universe],
              "timeframe": interval, "results": results, "errors": errors}
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--timeframe", choices=sorted(INTERVAL_MS), default=DEFAULT_INTERVAL)
    parser.add_argument("--min-turnover-usdt", type=float, default=250_000)
    parser.add_argument("--output", default="artifacts/boswaves_supertrend_radar.json")
    args = parser.parse_args()
    report = scan(args.limit, args.timeframe, args.min_turnover_usdt, args.output)
    print(json.dumps({"selected": len(report["selected_symbols"]), "successful": len(report["results"]),
                      "errors": len(report["errors"]), "output": args.output}, ensure_ascii=False))


if __name__ == "__main__":
    main()
