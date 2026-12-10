#!/usr/bin/env python3
"""30m support/resistance touch radar for the curated 30 XT USDT perpetuals."""
import html
import json
import math
import os
import time
from datetime import datetime, timezone, timedelta

import requests

API = "https://fapi.xt.com"
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHANNEL_ID = os.getenv("CHANNEL_ID", "").strip()
SEND_ENABLED = os.getenv("TELEGRAM_SEND_ENABLED", "0").strip().lower() in {"1", "true", "yes", "on"}
STATE_PATH = "data/support_resistance_state.json"
INTERVAL_MS = 30 * 60 * 1000
SYMBOLS = [
    "btc_usdt", "eth_usdt", "bnb_usdt", "xrp_usdt", "sol_usdt",
    "ada_usdt", "doge_usdt", "trx_usdt", "ton_usdt", "link_usdt",
    "avax_usdt", "ltc_usdt", "bch_usdt", "dot_usdt", "uni_usdt",
    "aave_usdt", "etc_usdt", "xlm_usdt", "hbar_usdt", "atom_usdt",
    "near_usdt", "apt_usdt", "arb_usdt", "op_usdt", "inj_usdt",
    "sui_usdt", "fil_usdt", "icp_usdt", "render_usdt", "stx_usdt",
]
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "crypto-digest-support-resistance/1.0"})


def fetch_json(path, params):
    for attempt in range(3):
        try:
            time.sleep(0.12)  # keep public XT requests below a conservative steady rate
            response = SESSION.get(API + path, params=params, timeout=10)
            if response.status_code == 429:
                time.sleep(min(8, 1 + attempt * 2))
                continue
            response.raise_for_status()
            payload = response.json()
            if isinstance(payload, dict) and payload.get("returnCode") == 0:
                return payload.get("result")
        except (requests.RequestException, ValueError) as exc:
            print(f"[DATA-ERROR] {path.rsplit('/', 1)[-1]} {type(exc).__name__}")
            if attempt < 2:
                time.sleep(0.5 * (attempt + 1))
    return None


def get_closed_30m(symbol, now_ms=None):
    now_ms = now_ms or int(time.time() * 1000)
    rows = fetch_json("/future/market/v1/public/q/kline",
                      {"symbol": symbol, "interval": "30m", "limit": 160})
    if not isinstance(rows, list):
        return []
    candles = []
    for row in rows:
        try:
            stamp = int(row.get("t", 0))
            if stamp < 10**11:
                stamp *= 1000
            candle = {
                "time": stamp,
                "open": float(row["o"]), "high": float(row["h"]),
                "low": float(row["l"]), "close": float(row["c"]),
                "volume": float(row.get("v", 0) or 0),
            }
            if stamp > 0 and candle["low"] > 0 and candle["high"] >= candle["low"]:
                candles.append(candle)
        except (KeyError, TypeError, ValueError):
            continue
    candles.sort(key=lambda item: item["time"])
    unique = {item["time"]: item for item in candles}
    closed = [unique[key] for key in sorted(unique) if key + INTERVAL_MS <= now_ms]
    if len(closed) < 40:
        return []
    latest_close = closed[-1]["time"] + INTERVAL_MS
    if now_ms - latest_close > 2 * INTERVAL_MS:
        return []
    if len(closed) > 1 and closed[-1]["time"] - closed[-2]["time"] > 1.5 * INTERVAL_MS:
        return []
    return closed


def get_live_price(symbol):
    result = fetch_json("/future/market/v1/public/q/ticker", {"symbol": symbol})
    if isinstance(result, list):
        result = result[0] if result else None
    if not isinstance(result, dict):
        return 0.0
    for key in ("p", "c", "lastPrice", "last", "close", "markPrice"):
        try:
            price = float(result.get(key) or 0)
            if math.isfinite(price) and price > 0:
                return price
        except (TypeError, ValueError):
            pass
    return 0.0


def atr(candles, period=14):
    if len(candles) < period + 1:
        return 0.0
    ranges = []
    for index in range(1, len(candles)):
        high, low = candles[index]["high"], candles[index]["low"]
        previous = candles[index - 1]["close"]
        ranges.append(max(high - low, abs(high - previous), abs(low - previous)))
    value = sum(ranges[:period]) / period
    for current in ranges[period:]:
        value = (value * (period - 1) + current) / period
    return value


def confirmed_levels(candles, left=3, right=3):
    """Confirmed pivots only; the last right candles are never used as pivots."""
    highs, lows = [], []
    start = max(left, len(candles) - 120)
    for index in range(start, len(candles) - right):
        window = candles[index-left:index+right+1]
        high = candles[index]["high"]
        low = candles[index]["low"]
        window_highs = [item["high"] for item in window]
        window_lows = [item["low"] for item in window]
        if high == max(window_highs) and window_highs.count(high) == 1:
            highs.append(high)
        if low == min(window_lows) and window_lows.count(low) == 1:
            lows.append(low)
    return highs, lows


def cluster_levels(levels, tolerance):
    clusters = []
    for level in sorted(levels):
        if not clusters or abs(level - clusters[-1][-1]) > tolerance:
            clusters.append([level])
        else:
            clusters[-1].append(level)
    return [sum(group) / len(group) for group in clusters if group]


def nearest_levels(candles, price):
    volatility = atr(candles)
    if volatility <= 0 or price <= 0:
        return None
    highs, lows = confirmed_levels(candles)
    merge_tolerance = max(volatility * 0.25, price * 0.001)
    supports = [level for level in cluster_levels(lows, merge_tolerance) if level < price]
    resistances = [level for level in cluster_levels(highs, merge_tolerance) if level > price]
    support = max(supports) if supports else None
    resistance = min(resistances) if resistances else None
    touch_tolerance = max(volatility * 0.18, price * 0.0012)
    return {
        "support": support,
        "resistance": resistance,
        "atr": volatility,
        "tolerance": touch_tolerance,
    }


def load_state():
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state):
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    temp = STATE_PATH + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(state, handle, ensure_ascii=False, indent=2, sort_keys=True)
    os.replace(temp, STATE_PATH)


def level_key(symbol, side, level):
    return f"{symbol}:{side}:{level:.10g}"


def scan_symbol(symbol, state, now_ms=None):
    candles = get_closed_30m(symbol, now_ms)
    if not candles:
        print(f"[SKIP] {symbol}: no fresh closed 30m candles")
        return []
    price = get_live_price(symbol)
    if price <= 0:
        print(f"[SKIP] {symbol}: live price unavailable")
        return []
    levels = nearest_levels(candles, price)
    if not levels:
        return []
    tolerance = levels["tolerance"]
    events = []
    for side in ("support", "resistance"):
        level = levels[side]
        if level is None:
            continue
        key = level_key(symbol, side, level)
        record = state.setdefault(key, {"notified": False, "last_seen": 0})
        distance = abs(price - level)
        if distance > tolerance * 2:
            record["notified"] = False
        record["last_seen"] = int(time.time())
        if distance <= tolerance and not record.get("notified", False):
            events.append({
                "symbol": symbol.upper().replace("_", "/"),
                "side": side,
                "level": level,
                "price": price,
                "distance_pct": distance / level * 100,
                "timeframe": "30m",
                "state_key": key,
            })
    return events


def format_report(events):
    local_time = datetime.now(timezone.utc).astimezone(
        timezone(timedelta(hours=4))
    ).strftime("%Y-%m-%d %H:%M")
    lines = [
        "📍 <b>گزارش برخورد به حمایت و مقاومت | ۳۰ دقیقه</b>",
        f"🕒 زمان: {local_time} (UTC+4)",
        "━━━━━━━━━━━━━━━━━━",
    ]
    for event in events:
        support = event["side"] == "support"
        label = "حمایت" if support else "مقاومت"
        emoji = "🟢" if support else "🔴"
        lines.extend([
            f"{emoji} <b>{html.escape(event['symbol'])}</b>",
            f"نوع برخورد: <b>{label}</b>",
            f"سطح: <code>{event['level']:.10g}</code>",
            f"قیمت فعلی: <code>{event['price']:.10g}</code>",
            f"فاصله از سطح: <code>{event['distance_pct']:.3f}%</code>",
            "──────────────",
        ])
    lines.append("<i>فقط نمادهای رسیده به محدوده سطح نمایش داده شده‌اند؛ سایر نمادها در پشت‌صحنه بررسی می‌شوند. این گزارش سیگنال ورود یا سفارش معاملاتی نیست.</i>")
    return "\n".join(lines)


def send_report(text):
    if not SEND_ENABLED:
        print("[TG-SUPPRESSED] TELEGRAM_SEND_ENABLED is off")
        return False
    if not BOT_TOKEN or not CHANNEL_ID:
        print("[TG-ERROR] BOT_TOKEN or CHANNEL_ID missing")
        return False
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    for attempt in range(3):
        try:
            response = SESSION.post(url, json={
                "chat_id": CHANNEL_ID, "text": text,
                "parse_mode": "HTML", "disable_web_page_preview": True,
            }, timeout=12)
            payload = response.json()
            if response.status_code == 200 and payload.get("ok") is True:
                print(f"[TG-SUCCESS] HTTP=200 message_id={payload.get('result', {}).get('message_id')}")
                return True
            if response.status_code == 429:
                time.sleep(int(payload.get("parameters", {}).get("retry_after", 3)))
            else:
                print(f"[TG-ERROR] HTTP={response.status_code} {str(payload.get('description', ''))[:120]}")
                return False
        except (requests.RequestException, ValueError) as exc:
            print(f"[TG-ERROR] {type(exc).__name__}")
            time.sleep(0.5 * (attempt + 1))
    return False


def main():
    if not SEND_ENABLED:
        print("[STOP] Telegram delivery is disabled; no report will be sent.")
        return
    state = load_state()
    events = []
    for symbol in SYMBOLS:
        try:
            events.extend(scan_symbol(symbol, state))
        except Exception as exc:
            print(f"[SCAN-ERROR] {symbol}: {type(exc).__name__}")
    print(f"[SCAN] symbols={len(SYMBOLS)} touched={len(events)}")
    if events:
        for offset in range(0, len(events), 8):
            batch = events[offset:offset + 8]
            if not send_report(format_report(batch)):
                print("[WARN] report batch failed; unsent levels remain eligible for retry")
                break
            for event in batch:
                state[event["state_key"]]["notified"] = True
            save_state(state)
    else:
        save_state(state)
        print("[SCAN] no support/resistance touch; Telegram remains silent.")


if __name__ == "__main__":
    main()
