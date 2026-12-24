"""BOSWaves Supertrend Extensions scanner and Telegram signal delivery for XT USDT perpetuals.

Build marker: BOSWaves Telegram event delivery enabled 2026-12-14.

Faithful computational port of the supplied Pine v6 core:
ATR(14), multiplier 5, SMA(high-low, 100) * 2.7 deviation levels,
four projected targets, and crossing-volume annotations.

This module sends confirmed new signals only when invoked with --telegram. It never places orders.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import html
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
# User-requested priority additions; include only active, liquid XT USDT perpetuals.
PRIORITY_SYMBOLS = ("skyai_usdt", "frax_usdt", "asp_usdt")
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
    """Select a balanced, liquid universe of 24h gainers and losers.

    Priority symbols are retained when listed and liquid. Remaining slots are
    split between gainers (LONG_WATCH) and losers (SHORT_WATCH), then any
    unfilled slots are backfilled from the opposite side. This changes only
    scan coverage; it does not alter BOSWaves entry/exit rules.
    """
    configs = _rows(fetch_json(SYMBOL_LIST))
    tickers = _rows(fetch_json(TICKERS))
    config_by_symbol = {str(x.get("symbol") or x.get("pair") or "").lower(): x
                        for x in configs if isinstance(x, dict)}
    gainers, losers, priority = [], [], []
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
        is_priority = symbol in PRIORITY_SYMBOLS
        if change_pct == 0 and not is_priority:
            continue
        item = {"symbol": symbol, "change_24h_pct": change_pct,
                "turnover_24h_usdt": turnover, "last_price": close_price,
                "priority_watchlist": is_priority,
                "universe_side": ("LONG_WATCH" if change_pct > 0 else
                                  "SHORT_WATCH" if change_pct < 0 else "PRIORITY")}
        if is_priority:
            priority.append(item)
        elif change_pct > 0:
            gainers.append(item)
        else:
            losers.append(item)

    key = lambda x: (abs(x["change_24h_pct"]), x["turnover_24h_usdt"])
    gainers.sort(key=key, reverse=True)
    losers.sort(key=key, reverse=True)
    priority.sort(key=lambda x: (abs(x["change_24h_pct"]), x["turnover_24h_usdt"]), reverse=True)
    cap = max(1, min(int(limit), 40))
    chosen = priority[:cap]
    remaining = cap - len(chosen)
    if remaining <= 0:
        return chosen

    long_quota = (remaining + 1) // 2
    short_quota = remaining // 2
    selected_symbols = {x["symbol"] for x in chosen}
    long_rows = [x for x in gainers if x["symbol"] not in selected_symbols]
    short_rows = [x for x in losers if x["symbol"] not in selected_symbols]
    chosen.extend(long_rows[:long_quota])
    chosen.extend(short_rows[:short_quota])
    selected_symbols = {x["symbol"] for x in chosen}

    # If one direction has too few liquid candidates, use the best remaining
    # candidates from the other direction rather than silently shrinking scan.
    backfill = [x for x in long_rows[long_quota:] + short_rows[short_quota:]
                if x["symbol"] not in selected_symbols]
    backfill.sort(key=key, reverse=True)
    chosen.extend(backfill[:cap - len(chosen)])
    return chosen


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
                          "flip_price": candle["close"],
                          # Freeze the active Supertrend band on the confirmed flip candle.
                          # This is the stop used by the independent lifecycle tracker.
                          "stop_line": trail_lower if trend == 1 else trail_upper,
                          "deviation_distance": dist,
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


def universe_metadata(universe: list[dict]) -> dict:
    """Summarize the balanced market universe without confusing watchlist side with signal side."""
    sides = {"LONG_WATCH": 0, "SHORT_WATCH": 0, "PRIORITY": 0}
    for item in universe:
        side = item.get("universe_side")
        if side in sides:
            sides[side] += 1
    changes = [float(x["change_24h_pct"]) for x in universe if x.get("change_24h_pct") is not None]
    return {
        "universe_rule": "balanced top 24h gainers and losers among active XT USDT perpetuals; 250k USDT turnover floor; priority symbols retained when liquid",
        "selected_side_counts": sides,
        "selected_change_min_pct": round(min(changes), 3) if changes else None,
        "selected_change_max_pct": round(max(changes), 3) if changes else None,
    }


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
              **universe_metadata(universe),
              "requested_limit": limit, "selected_symbols": [x["symbol"] for x in universe],
              "timeframe": interval, "results": results, "errors": errors}
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report



def _format_price(value: float) -> str:
    return f"{value:,.8f}".rstrip("0").rstrip(".")


def _telegram_request(token: str, payload: dict) -> dict:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError(f"Telegram sendMessage failed: {result.get('description', 'unknown error')}")
    return result


def deliver_telegram(report: dict, state_path: str = "data/boswaves_telegram_state.json",
                     token: str | None = None, chat_id: str | None = None,
                     send=_telegram_request) -> dict:
    """Send only newly confirmed trend flips and first-time TP level crossings.

    The state file is advanced only after all generated messages are accepted by Telegram.
    Missing credentials fail closed; this function never sends a test message.
    """
    token = (token if token is not None else os.getenv("BOT_TOKEN", "")).strip()
    chat_id = (chat_id if chat_id is not None else os.getenv("CHANNEL_ID", "")).strip()
    if not token or not chat_id:
        raise RuntimeError("Telegram delivery not started: BOT_TOKEN and CHANNEL_ID must both be configured.")

    state_file = Path(state_path)
    state_file.parent.mkdir(parents=True, exist_ok=True)
    if state_file.exists():
        try:
            state = json.loads(state_file.read_text(encoding="utf-8"))
            if not isinstance(state, dict):
                raise ValueError("state root must be an object")
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            backup = state_file.with_suffix(state_file.suffix + ".bak")
            try:
                state = json.loads(backup.read_text(encoding="utf-8"))
                if not isinstance(state, dict):
                    raise ValueError("backup root must be an object")
            except (OSError, json.JSONDecodeError, ValueError):
                raise RuntimeError(f"Telegram state is corrupt; refusing to reset deduplication watermark: {exc}") from exc
    else:
        state = {}

    next_state = dict(state)
    events = []
    detected_at_ms = int(time.time() * 1000)
    for item in report.get("results", []):
        symbol = str(item.get("symbol", "")).upper().replace("_", "/")
        if not symbol:
            continue
        old = state.get(item["symbol"], {})
        if not isinstance(old, dict):
            old = {}
        last_bar = item.get("last_bar", {})
        flips = item.get("flips", [])
        latest_flip = flips[-1] if flips else None
        old_flip_ts = int(old.get("last_flip_ts", 0) or 0)
        latest_flip_ts = int(latest_flip.get("timestamp_ms", 0) or 0) if latest_flip else 0
        notified = set(str(x) for x in old.get("notified_targets", []))

        # A missing/zero watermark is a baseline, not permission to replay an old flip.
        # This prevents historical signals and already-crossed targets from being sent on
        # first deployment or for symbols that had no prior flip recorded.
        if not old_flip_ts:
            baseline_ts = latest_flip_ts
            baseline_notified = set()
            for target in item.get("active_targets", []):
                crossed_at = target.get("crossed_at_ms")
                if target.get("crossed") and crossed_at is not None:
                    baseline_notified.add(f"{baseline_ts}:{target.get('index')}:{crossed_at}")
            next_state[item["symbol"]] = {
                "last_flip_ts": baseline_ts,
                "notified_targets": sorted(baseline_notified),
                "last_seen_trend": item.get("trend"),
            }
            continue

        if latest_flip and latest_flip_ts > old_flip_ts:
            direction = "LONG 🟢" if latest_flip["direction"] == "bullish" else "SHORT 🔴"
            targets = latest_flip.get("targets", [])
            target_text = "\n".join(
                f"TP{t['index']}: <code>{_format_price(float(t['price']))}</code>"
                for t in targets
            ) or "سطوح هدف در دسترس نیست"
            stop = latest_flip.get("stop_line")
            stop_text = f"\nحد ضرر: <code>{_format_price(float(stop))}</code>" if stop is not None else ""
            trade_id = f"{item['symbol']}:{latest_flip_ts}"
            interval_ms = INTERVAL_MS.get(str(item.get("timeframe", "15m")), INTERVAL_MS["15m"])
            candle_close_ms = int(latest_flip["timestamp_ms"]) + interval_ms
            age_seconds = max(0.0, (detected_at_ms - candle_close_ms) / 1000.0)
            # The scan runs every five minutes. Never publish stale flips from a
            # missed run or an outdated state watermark; advance the watermark so
            # the same historical flip is not replayed on every subsequent scan.
            if age_seconds > 300:
                next_state[item["symbol"]] = {
                    "last_flip_ts": latest_flip_ts,
                    "notified_targets": [],
                    "last_seen_trend": item.get("trend"),
                }
                continue
            signal_price = float(latest_flip["flip_price"])
            current_price = float(item.get("last_price", signal_price))
            drift_pct = ((current_price / signal_price) - 1.0) * 100.0 if signal_price else 0.0
            events.append({
                "symbol": item["symbol"], "trade_id": trade_id,
                "candle_close_ms": candle_close_ms, "detected_at_ms": detected_at_ms,
                "age_seconds": age_seconds, "signal_price": signal_price,
                "delivery_price": current_price, "drift_pct": drift_pct,
                "message": (
                    f"🚨 <b>{symbol} | سیگنال جدید BOSWaves</b>\\n"
                    f"شناسه: <code>{trade_id}</code>\\n"
                    f"جهت: <b>{direction}</b>\\n"
                    f"قیمت تغییر روند: <code>{_format_price(signal_price)}</code>"
                    f"{stop_text}\\n{target_text}\\n"
                    f"قیمت هنگام اسکن: <code>{_format_price(current_price)}</code>\\n"
                    f"تأخیر شناسایی: <b>{age_seconds/60:.1f} دقیقه</b>\\n"
                    f"اختلاف قیمت از سیگنال: <b>{drift_pct:+.2f}%</b>\\n"
                    f"تایم‌فریم: {html.escape(str(item.get('timeframe', '15m')))}"
                )
            })
            notified = set()
            old_flip_ts = latest_flip_ts

        # TP/SL lifecycle updates are sent by boswaves_signal_tracker.py.
        # This workflow is the single source for new-signal notifications only.
        notified = set()

        next_state[item["symbol"]] = {
            "last_flip_ts": old_flip_ts,
            "notified_targets": sorted(notified),
            "last_seen_trend": item.get("trend"),
        }

    if not events:
        state_file.write_text(json.dumps(next_state, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"sent": 0, "events": 0}

    # One Telegram message per event: never bundle a fresh signal with TP/SL updates.
    delivery_rows = []
    for event in events:
        result = send(token, {"chat_id": chat_id, "text": event["message"], "parse_mode": "HTML",
                              "disable_web_page_preview": True})
        accepted_at_ms = int(time.time() * 1000)
        message_id = result.get("result", {}).get("message_id") if isinstance(result, dict) else None
        row = {k: event[k] for k in ("trade_id", "candle_close_ms", "detected_at_ms", "age_seconds", "signal_price", "delivery_price", "drift_pct")}
        row.update({"telegram_accepted_at_ms": accepted_at_ms, "telegram_message_id": message_id,
                    "delivery_delay_seconds": max(0.0, (accepted_at_ms-event["candle_close_ms"])/1000.0),
                    "status": "late" if (accepted_at_ms-event["candle_close_ms"]) > 300_000 else "on_time"})
        next_state[event["symbol"]]["last_signal_delivery"] = row
        delivery_rows.append(row)
        time.sleep(0.15)

    tmp = state_file.with_suffix(state_file.suffix + ".tmp")
    if state_file.exists():
        backup = state_file.with_suffix(state_file.suffix + ".bak")
        backup.write_text(state_file.read_text(encoding="utf-8"), encoding="utf-8")
    tmp.write_text(json.dumps(next_state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(state_file)
    return {"sent": len(events), "events": len(events), "delivery_audit": delivery_rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--timeframe", choices=sorted(INTERVAL_MS), default=DEFAULT_INTERVAL)
    parser.add_argument("--min-turnover-usdt", type=float, default=250_000)
    parser.add_argument("--output", default="artifacts/boswaves_supertrend_radar.json")
    parser.add_argument("--telegram", action="store_true", help="Send only new confirmed flips and TP crossings")
    parser.add_argument("--state", default="data/boswaves_telegram_state.json")
    args = parser.parse_args()
    report = scan(args.limit, args.timeframe, args.min_turnover_usdt, args.output)
    delivery = deliver_telegram(report, args.state) if args.telegram else {"sent": 0, "events": 0}
    print(json.dumps({"selected": len(report["selected_symbols"]), "successful": len(report["results"]),
                      "errors": len(report["errors"]), "telegram_messages": delivery["sent"],
                      "telegram_events": delivery["events"], "output": args.output}, ensure_ascii=False))


if __name__ == "__main__":
    main()
