#!/usr/bin/env python3
"""Multi-timeframe support/resistance touch radar for 30 curated XT USDT perpetuals."""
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

# 4H = major structure, 1H = intermediate structure,
# 30m = operational levels, 15m = touch/rejection confirmation.
TIMEFRAMES = {
    "4h": {"ms": 4 * 60 * 60 * 1000, "limit": 120, "min": 60, "label": "۴ساعته"},
    "1h": {"ms": 60 * 60 * 1000, "limit": 160, "min": 60, "label": "۱ساعته"},
    "30m": {"ms": 30 * 60 * 1000, "limit": 160, "min": 60, "label": "۳۰دقیقه"},
    "15m": {"ms": 15 * 60 * 1000, "limit": 160, "min": 60, "label": "۱۵دقیقه"},
}
LEVEL_TIMEFRAMES = ("4h", "1h", "30m")
SYMBOLS = [
    "btc_usdt", "eth_usdt", "bnb_usdt", "xrp_usdt", "sol_usdt",
    "ada_usdt", "doge_usdt", "trx_usdt", "ton_usdt", "link_usdt",
    "avax_usdt", "ltc_usdt", "bch_usdt", "dot_usdt", "uni_usdt",
    "aave_usdt", "etc_usdt", "xlm_usdt", "hbar_usdt", "atom_usdt",
    "near_usdt", "apt_usdt", "arb_usdt", "op_usdt", "inj_usdt",
    "sui_usdt", "fil_usdt", "icp_usdt", "render_usdt", "stx_usdt",
]
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "crypto-digest-mtf-support-resistance/2.0"})


def fetch_json(path, params):
    for attempt in range(3):
        try:
            time.sleep(0.12)
            response = SESSION.get(API + path, params=params, timeout=10)
            if response.status_code == 429:
                time.sleep(min(8, 1 + attempt * 2))
                continue
            response.raise_for_status()
            payload = response.json()
            if isinstance(payload, dict) and payload.get("returnCode") == 0:
                return payload.get("result")
            print(f"[DATA-ERROR] exchange_return_code={payload.get('returnCode') if isinstance(payload, dict) else 'invalid'}")
            return None
        except (requests.RequestException, ValueError) as exc:
            print(f"[DATA-ERROR] {path.rsplit('/', 1)[-1]} {type(exc).__name__}")
            if attempt < 2:
                time.sleep(0.5 * (attempt + 1))
    return None


def get_closed_candles(symbol, timeframe, now_ms=None):
    config = TIMEFRAMES[timeframe]
    now_ms = now_ms or int(time.time() * 1000)
    rows = fetch_json(
        "/future/market/v1/public/q/kline",
        {"symbol": symbol, "interval": timeframe, "limit": config["limit"]},
    )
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
    interval_ms = config["ms"]
    closed = [unique[key] for key in sorted(unique) if key + interval_ms <= now_ms]
    if len(closed) < config["min"]:
        return []
    if now_ms - (closed[-1]["time"] + interval_ms) > 2 * interval_ms:
        return []
    if len(closed) > 1 and closed[-1]["time"] - closed[-2]["time"] > 1.5 * interval_ms:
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


def ema(values, period):
    if len(values) < period:
        return None
    value = sum(values[:period]) / period
    for item in values[period:]:
        value = (item * (2 / (period + 1))) + value * (1 - 2 / (period + 1))
    return value


def timeframe_trend(candles):
    """Closed-candle EMA structure; never uses the currently forming candle."""
    closes = [item["close"] for item in candles]
    if len(closes) < 55:
        return "unknown"
    fast = ema(closes, 20)
    slow = ema(closes, 50)
    fast_previous = ema(closes[:-5], 20)
    if fast is None or slow is None or fast_previous is None:
        return "unknown"
    if closes[-1] > fast > slow and fast > fast_previous:
        return "bullish"
    if closes[-1] < fast < slow and fast < fast_previous:
        return "bearish"
    return "neutral"


def overall_direction(candles_by_tf):
    trends = {tf: timeframe_trend(candles_by_tf.get(tf, [])) for tf in ("4h", "1h", "30m")}
    h4, h1, m30 = trends["4h"], trends["1h"], trends["30m"]
    if h4 == h1 == "bullish":
        label = "صعودی؛ اصلاح کوتاه‌مدت" if m30 == "bearish" else "صعودی"
        emoji = "🟢"
    elif h4 == h1 == "bearish":
        label = "نزولی؛ پولبک کوتاه‌مدت" if m30 == "bullish" else "نزولی"
        emoji = "🔴"
    elif h4 == h1 == "neutral" and m30 == "neutral":
        label, emoji = "خنثی", "⚪"
    else:
        label, emoji = "ناهمسو / بدون جهت قطعی", "🟡"
    return {"label": label, "emoji": emoji, "timeframes": trends}


def confirmed_levels(candles, left=3, right=3):
    """Confirmed pivots only; the last right candles are never used as pivots."""
    highs, lows = [], []
    start = max(left, len(candles) - 120)
    for index in range(start, len(candles) - right):
        window = candles[index-left:index+right+1]
        high, low = candles[index]["high"], candles[index]["low"]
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
    return [
        {"price": sum(group) / len(group), "touches": len(group)}
        for group in clusters if group
    ]


def nearest_levels(candles, price):
    volatility = atr(candles)
    if volatility <= 0 or price <= 0:
        return None
    highs, lows = confirmed_levels(candles)
    merge_tolerance = max(volatility * 0.25, price * 0.001)
    supports = [x for x in cluster_levels(lows, merge_tolerance) if x["price"] < price]
    resistances = [x for x in cluster_levels(highs, merge_tolerance) if x["price"] > price]
    support = max(supports, key=lambda x: x["price"]) if supports else None
    resistance = min(resistances, key=lambda x: x["price"]) if resistances else None
    return {
        "support": support["price"] if support else None,
        "support_touches": support["touches"] if support else 0,
        "resistance": resistance["price"] if resistance else None,
        "resistance_touches": resistance["touches"] if resistance else 0,
        "atr": volatility,
        "tolerance": max(volatility * 0.18, price * 0.0012),
    }


def rejection_confirmation(candles, side, level, tolerance):
    """Check the latest completed 15m candle for a wick-through and close-back rejection."""
    if not candles:
        return False
    candle = candles[-1]
    if side == "support":
        return candle["low"] <= level + tolerance and candle["close"] > level
    return candle["high"] >= level - tolerance and candle["close"] < level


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


def level_key(symbol, timeframe, side, level):
    return f"{symbol}:{timeframe}:{side}:{level:.10g}"


def scan_symbol(symbol, state):
    candles_by_tf = {}
    levels_by_tf = {}
    for timeframe in TIMEFRAMES:
        candles = get_closed_candles(symbol, timeframe)
        candles_by_tf[timeframe] = candles
        if timeframe in LEVEL_TIMEFRAMES and candles:
            price_for_levels = candles[-1]["close"]
            levels_by_tf[timeframe] = nearest_levels(candles, price_for_levels)
        else:
            levels_by_tf[timeframe] = None

    price = get_live_price(symbol)
    if price <= 0:
        print(f"[SKIP] {symbol}: live price unavailable")
        return []
    confirm_candles = candles_by_tf.get("15m", [])
    events = []
    for timeframe in LEVEL_TIMEFRAMES:
        levels = levels_by_tf.get(timeframe)
        if not levels:
            print(f"[SKIP] {symbol} {timeframe}: stale or insufficient candles")
            continue
        tolerance = levels["tolerance"]
        for side in ("support", "resistance"):
            level = levels[side]
            if level is None:
                continue
            key = level_key(symbol, timeframe, side, level)
            record = state.setdefault(key, {"notified": False, "last_seen": 0})
            distance = abs(price - level)
            if distance > tolerance * 2:
                record["notified"] = False
            if distance <= tolerance and not record.get("notified", False):
                confirmed = rejection_confirmation(confirm_candles, side, level, tolerance)
                events.append({
                    "symbol": symbol.upper().replace("_", "/"),
                    "timeframe": timeframe,
                    "timeframe_label": TIMEFRAMES[timeframe]["label"],
                    "side": side,
                    "level": level,
                    "price": price,
                    "distance_pct": distance / level * 100,
                    "cluster_touches": levels[f"{side}_touches"],
                    "confirmed_15m": confirmed,
                    "direction": overall_direction(candles_by_tf),
                    "levels_snapshot": {
                        tf: {
                            "support": levels_by_tf[tf].get("support"),
                            "resistance": levels_by_tf[tf].get("resistance"),
                        }
                        for tf in LEVEL_TIMEFRAMES if levels_by_tf.get(tf)
                    },
                    "state_key": key,
                })
    return events


def format_report(events):
    local_time = datetime.now(timezone.utc).astimezone(
        timezone(timedelta(hours=4))
    ).strftime("%Y-%m-%d %H:%M")
    lines = [
        "📍 <b>رادار حمایت، مقاومت و جهت بازار فیوچرز</b>",
        "⏱ سطوح: ۴ساعته | ۱ساعته | ۳۰دقیقه  •  جهت: ساختار EMA روی کندل‌های بسته‌شده",
        "🔎 تأیید واکنش: کندل بسته‌شده ۱۵دقیقه",
        f"🕒 زمان: {local_time} (UTC+4)",
        "━━━━━━━━━━━━━━━━━━",
    ]
    for event in events:
        support = event["side"] == "support"
        label = "حمایت" if support else "مقاومت"
        emoji = "🟢" if support else "🔴"
        confirmation = "🟢 کندل ۱۵دقیقه نشانه برگشت از سطح دارد" if event["confirmed_15m"] else "⏳ در کندل ۱۵دقیقه هنوز نشانه برگشت دیده نشد"
        direction = event.get("direction", {})
        trends = direction.get("timeframes", {})
        trend_text = " | ".join(
            f"{TIMEFRAMES[tf]['label']}: { {'bullish': 'صعودی', 'bearish': 'نزولی', 'neutral': 'خنثی', 'unknown': 'نامشخص'}.get(trends.get(tf), 'نامشخص') }"
            for tf in ("4h", "1h", "30m")
        )
        level_lines = []
        for tf in LEVEL_TIMEFRAMES:
            snapshot = event.get("levels_snapshot", {}).get(tf, {})
            support_level = snapshot.get("support")
            resistance_level = snapshot.get("resistance")
            support_text = f"{support_level:.10g}" if support_level is not None else "—"
            resistance_text = f"{resistance_level:.10g}" if resistance_level is not None else "—"
            level_lines.append(f"{TIMEFRAMES[tf]['label']}: حمایت {support_text} | مقاومت {resistance_text}")
        lines.extend([
            f"{emoji} <b>{html.escape(event['symbol'])}</b>",
            f"سطح: <b>{label}</b> | تایم‌فریم: <b>{event['timeframe_label']}</b>",
            f"قیمت سطح: <code>{event['level']:.10g}</code>",
            f"قیمت فعلی: <code>{event['price']:.10g}</code>",
            f"فاصله از سطح: <code>{event['distance_pct']:.3f}%</code>",
            f"قدرت ساختاری: <b>{event['cluster_touches']} برخورد پیوت</b>",
            f"جهت غالب: <b>{direction.get('emoji', '🟡')} {direction.get('label', 'نامشخص')}</b>",
            f"<i>{html.escape(trend_text)}</i>",
            *[html.escape(item) for item in level_lines],
            confirmation,
            "──────────────",
        ])
    lines.append("<i>فقط ارزهای رسیده به محدوده سطوح نمایش داده می‌شوند؛ بقیه ۳۰ ارز در پشت‌صحنه رصد می‌شوند. نشانه برگشت در یک کندل تضمین ادامه حرکت نیست؛ این گزارش سیگنال ورود یا سفارش معاملاتی محسوب نمی‌شود.</i>")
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
    print(f"[SCAN] symbols={len(SYMBOLS)} timeframes=4h,1h,30m,15m touched_levels={len(events)}")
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
