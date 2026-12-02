import html
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Crypto Futures MTF Engine (15m Trigger + 1H Trend + BTC Filter)
- Runs every 5 minutes on GitHub Actions for instant live TP/SL checks
- Strict R-Based sizing (1% risk = 1R, Isolated Margin, Dynamic Leverage <= 30)
- Multi-stage exits: TP1 (50%, +1.2R + True BE), TP2 (25%, +2.5R + SL@TP1), TP3 (25%, +4.0R)
- Guaranteed 2-hour non-silent radar pulse (active PnL or flat market)
- Persistent trade history logging to data/trade_history.json
"""

import os
import sys
import json
import time
import math
import re
import requests
from datetime import datetime, timezone, timedelta

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
BOT_TOKEN = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN", "")
CHANNEL_ID = os.getenv("CHANNEL_ID") or os.getenv("TELEGRAM_CHANNEL_ID", "")

XT_BASE = "https://fapi.xt.com/future/market/v1/public/q"
FF_CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

DATA_DIR = "data"
POSITIONS_FILE = os.path.join(DATA_DIR, "futures_positions.json")
LEGACY_POSITIONS_FILE = os.path.join(DATA_DIR, "active_positions.json")
PULSE_FILE = os.path.join(DATA_DIR, "futures_last_pulse.txt")
TRADE_HIST_FILE = os.path.join(DATA_DIR, "trade_history.json")
NEWS_CACHE_FILE = os.path.join(DATA_DIR, "news_calendar_cache.json")

SYMBOLS = [
    "btc_usdt", "eth_usdt", "sol_usdt", "xrp_usdt", "doge_usdt",
    "bnb_usdt", "avax_usdt", "link_usdt", "arb_usdt", "op_usdt"
]

DEFAULT_EQUITY = 1000.0
DEFAULT_RISK_PCT = 0.01
PULSE_INTERVAL_SEC = 3600

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "Mozilla/5.0 (CryptoDigestBot/2.0)"})


def tehran_now() -> datetime:
    return datetime.now(TEHRAN_TZ)


def fmt_price(p: float) -> str:
    """Format prices with clean separators and proportional decimals."""
    try:
        p = float(p)
    except Exception:
        return "0"
    if p <= 0:
        return "0"
    if p >= 1000:
        return f"{p:,.2f}"
    if p >= 1:
        return f"{p:.4f}"
    if p >= 0.01:
        return f"{p:.5f}"
    return f"{p:.8f}".rstrip("0").rstrip(".") if p < 0.0001 else f"{p:.7f}"


format_price = fmt_price


def split_telegram_message(text: str, limit: int = 3900) -> list:
    if len(text) <= limit:
        return [text]
    chunks = []
    cur = []
    cur_len = 0
    for line in text.split("\n"):
        add_len = len(line) + 1
        if cur and cur_len + add_len > limit:
            chunks.append("\n".join(cur))
            cur = [line]
            cur_len = add_len
        else:
            cur.append(line)
            cur_len += add_len
    if cur:
        chunks.append("\n".join(cur))
    return chunks


def tg_send(text: str, reply_markup=None) -> bool:
    """Bulletproof Telegram sender with retries, 429 handling, chunking, and HTML->plain fallback."""
    bot_token = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN") or BOT_TOKEN
    channel_id = os.getenv("CHANNEL_ID") or os.getenv("TELEGRAM_CHANNEL_ID") or CHANNEL_ID
    if not bot_token or not channel_id:
        preview = text[:180].replace("\n", " ")
        print(f"[TG-LOCAL] {preview}...")
        return False

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    chunks = split_telegram_message(text, 3900)
    all_ok = True

    for idx, chunk in enumerate(chunks):
        payload = {
            "chat_id": channel_id,
            "text": chunk,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup and idx == len(chunks) - 1:
            payload["reply_markup"] = json.dumps(reply_markup)

        sent = False
        for attempt in range(1, 4):
            try:
                r = SESSION.post(url, json=payload, timeout=15)
                if r.status_code == 200:
                    data = r.json()
                    if data.get("ok"):
                        print(f"[TG-OK] chunk {idx + 1}/{len(chunks)} delivered.")
                        sent = True
                        break
                if r.status_code == 429:
                    retry_after = 3
                    try:
                        retry_after = min(15, int(r.json().get("parameters", {}).get("retry_after", 3)))
                    except Exception:
                        pass
                    print(f"[TG-429] rate limited, waiting {retry_after}s...")
                    time.sleep(retry_after)
                    continue
                if r.status_code == 400 and ("parse" in r.text.lower() or "entities" in r.text.lower()):
                    plain_payload = dict(payload)
                    plain_payload.pop("parse_mode", None)
                    plain_payload["text"] = re.sub(r"<[^>]+>", "", chunk)
                    r_fb = SESSION.post(url, json=plain_payload, timeout=15)
                    if r_fb.status_code == 200 and r_fb.json().get("ok"):
                        print(f"[TG-OK-PLAIN] chunk {idx + 1}/{len(chunks)} delivered via plain fallback.")
                        sent = True
                        break
                time.sleep(1.5 * attempt)
            except Exception as e:
                print(f"[TG-EXC] attempt={attempt} err={e}")
                time.sleep(1.5 * attempt)
        if not sent:
            all_ok = False
    return all_ok


send_telegram = tg_send


class RobustSizingDict(dict):
    """Dictionary that gracefully resolves leverage/margin/sizing key aliases."""
    def __getitem__(self, key):
        if key in self:
            return super().__getitem__(key)
        k = str(key).lower()
        if "lev" in k:
            return super().get("leverage", 5)
        if "margin" in k:
            return super().get("margin_isolated", 20.0)
        if "pos" in k or "size" in k or "notional" in k:
            return super().get("position_size_usd", 100.0)
        if "risk" in k:
            return super().get("risk_usd", 10.0)
        if "dist" in k or "sl" in k:
            return super().get("sl_dist_pct", 1.5)
        return super().get(key, 0.0)


def calc_r_risk_sizing(entry_price: float, sl_price: float, equity: float = 1000.0, risk_pct: float = 1.0, **kwargs):
    if "equity_usd" in kwargs:
        equity = float(kwargs["equity_usd"])
    if "risk_percent" in kwargs:
        risk_pct = float(kwargs["risk_percent"])
    
    ep = float(entry_price or 0.0)
    sp = float(sl_price or 0.0)
    eq = float(equity or 1000.0)
    rp = float(risk_pct or 1.0)
    
    if ep <= 0 or sp <= 0 or abs(ep - sp) < 1e-12:
        return RobustSizingDict({
            "risk_usd": 0.0,
            "risk_amount": 0.0,
            "risk_pct": rp,
            "equity": eq,
            "position_size_usd": 0.0,
            "pos_size_usd": 0.0,
            "position_size": 0.0,
            "notional_usd": 0.0,
            "position_value": 0.0,
            "leverage": 1,
            "safe_leverage": 1,
            "suggested_leverage": 1,
            "max_leverage": 1,
            "margin_isolated": 0.0,
            "required_margin": 0.0,
            "margin_usd": 0.0,
            "margin": 0.0,
            "sl_dist_pct": 0.0,
            "sl_dist": 0.0,
        })
    
    risk_usd = round(eq * (rp / 100.0), 2)
    sl_dist_pct = abs(ep - sp) / ep
    sl_dist = abs(ep - sp)
    
    pos_notional = risk_usd / max(sl_dist_pct, 1e-6)
    pos_coin = pos_notional / ep
    
    raw_leverage = math.ceil(pos_notional / eq)
    safe_leverage = max(1, min(int(raw_leverage), 30))
    margin_isolated = round(pos_notional / safe_leverage, 2)
    
    return RobustSizingDict({
        "risk_usd": risk_usd,
        "risk_amount": risk_usd,
        "risk_pct": rp,
        "equity": eq,
        "position_size_usd": round(pos_notional, 2),
        "pos_size_usd": round(pos_notional, 2),
        "position_size": round(pos_coin, 4),
        "notional_usd": round(pos_notional, 2),
        "position_value": round(pos_notional, 2),
        "leverage": safe_leverage,
        "safe_leverage": safe_leverage,
        "suggested_leverage": safe_leverage,
        "max_leverage": 30,
        "margin_isolated": margin_isolated,
        "required_margin": margin_isolated,
        "margin_usd": margin_isolated,
        "margin": margin_isolated,
        "sl_dist_pct": round(sl_dist_pct * 100.0, 2),
        "sl_dist": round(sl_dist, 4),
    })


def calc_tp_targets(entry: float, sl: float, side: str = "LONG") -> dict:
    ep = float(entry)
    sp = float(sl)
    r_dist = abs(ep - sp)
    is_long = str(side).upper() == "LONG"
    prec = 7 if ep < 0.01 else (5 if ep < 1 else (4 if ep < 1000 else 2))
    if is_long:
        tp1 = ep + r_dist * 1.2
        tp2 = ep + r_dist * 2.5
        tp3 = ep + r_dist * 4.0
    else:
        tp1 = max(1e-9, ep - r_dist * 1.2)
        tp2 = max(1e-9, ep - r_dist * 2.5)
        tp3 = max(1e-9, ep - r_dist * 4.0)
    return {
        "tp1": round(tp1, prec),
        "tp2": round(tp2, prec),
        "tp3": round(tp3, prec),
        "r_dist": round(r_dist, prec),
    }


def calc_true_be_sl(entry: float, side: str = "LONG") -> float:
    ep = float(entry)
    prec = 7 if ep < 0.01 else (5 if ep < 1 else (4 if ep < 1000 else 2))
    if str(side).upper() == "LONG":
        return round(ep * 1.0015, prec)
    return round(ep * 0.9985, prec)


def calc_ema(values: list, period: int) -> float:
    if not values:
        return 0.0
    vals = [float(v) for v in values]
    if len(vals) < period:
        return sum(vals) / len(vals)
    k = 2.0 / (period + 1)
    ema = sum(vals[:period]) / period
    for v in vals[period:]:
        ema = (v * k) + (ema * (1.0 - k))
    return ema


def calc_rsi(closes: list, period: int = 14) -> float:
    if not closes or len(closes) < period + 1:
        return 50.0
    vals = [float(c) for c in closes]
    gains = []
    losses = []
    for i in range(1, len(vals)):
        diff = vals[i] - vals[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def calc_atr(klines: list, period: int = 14) -> float:
    if not klines or len(klines) < period + 1:
        return 0.0
    trs = []
    for i in range(1, len(klines)):
        h = float(klines[i]["high"])
        l = float(klines[i]["low"])
        pc = float(klines[i - 1]["close"])
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    if len(trs) < period:
        return sum(trs) / len(trs) if trs else 0.0
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr


def get_klines(sym: str, interval: str = "15m", limit: int = 80) -> list:
    base = sym.replace("_usdt", "").lower()
    url = f"{XT_BASE}/kline?symbol={base}_usdt&interval={interval}&limit={limit}"
    try:
        r = SESSION.get(url, timeout=10)
        if r.status_code != 200:
            return []
        data = r.json()
        raw = data.get("result") or []
        out = []
        for row in raw:
            if isinstance(row, dict):
                out.append({
                    "time": int(row.get("t", 0)),
                    "open": float(row.get("o", 0)),
                    "high": float(row.get("h", 0)),
                    "low": float(row.get("l", 0)),
                    "close": float(row.get("c", 0)),
                    "volume": float(row.get("v", 0) or row.get("a", 0)),
                })
        out.sort(key=lambda x: x["time"])
        return out
    except Exception:
        return []


def get_ticker_price(sym: str) -> float:
    base = sym.replace("_usdt", "").lower()
    url = f"{XT_BASE}/ticker?symbol={base}_usdt"
    try:
        r = SESSION.get(url, timeout=8)
        if r.status_code == 200:
            d = r.json()
            res = d.get("result")
            if isinstance(res, dict):
                for key in ("c", "p", "last", "price"):
                    val = res.get(key)
                    if val is not None:
                        fval = float(val)
                        if fval > 0:
                            return fval
    except Exception:
        pass
    klines = get_klines(sym, "15m", 3)
    if klines:
        c = float(klines[-1].get("close", 0.0))
        if c > 0:
            return c
    return 0.0


get_live_price = get_ticker_price


def check_news_guard() -> tuple:
    events = None
    now_ts = time.time()
    try:
        if os.path.exists(NEWS_CACHE_FILE):
            with open(NEWS_CACHE_FILE, "r", encoding="utf-8") as f:
                cache = json.load(f)
            if isinstance(cache, dict) and now_ts - float(cache.get("ts", 0)) < 21600:
                events = cache.get("events", [])
    except Exception:
        events = None

    if events is None:
        try:
            r = SESSION.get(FF_CALENDAR_URL, timeout=10)
            if r.status_code == 200:
                events = r.json()
                os.makedirs(DATA_DIR, exist_ok=True)
                with open(NEWS_CACHE_FILE, "w", encoding="utf-8") as f:
                    json.dump({"ts": now_ts, "events": events}, f)
            else:
                return (False, f"UNKNOWN (HTTP {r.status_code})")
        except Exception:
            return (False, "UNKNOWN (timeout)")

    now_utc = datetime.now(timezone.utc)
    for ev in events or []:
        try:
            if ev.get("country") == "USD" and ev.get("impact") == "High":
                dt_str = ev.get("date", "")
                ev_dt = datetime.fromisoformat(dt_str)
                if ev_dt.tzinfo is None:
                    ev_dt = ev_dt.replace(tzinfo=timezone.utc)
                diff_min = abs((ev_dt - now_utc).total_seconds()) / 60.0
                if diff_min <= 45.0:
                    return (True, f"HIGH USD NEWS: {ev.get('title', 'Event')} ({int(diff_min)}m)")
        except Exception:
            continue
    return (False, "Clear")


def normalize_position(sym: str, raw: dict) -> dict:
    side = str(raw.get("side") or raw.get("direction") or "LONG").upper()
    if side not in ("LONG", "SHORT"):
        side = "LONG" if "UP" in side or "BUY" in side else "SHORT"
    entry = float(raw.get("entry") or raw.get("entry_price") or 0.0)
    sl = float(raw.get("sl") or raw.get("sl_price") or 0.0)
    init_sl = float(raw.get("initial_sl") or sl)
    if entry <= 0 or sl <= 0:
        return {}
    targets = calc_tp_targets(entry, init_sl, side)
    return {
        "symbol": sym if sym.endswith("_usdt") else f"{sym.lower()}_usdt",
        "side": side,
        "entry": entry,
        "sl": sl,
        "initial_sl": init_sl,
        "tp1": float(raw.get("tp1") or targets["tp1"]),
        "tp2": float(raw.get("tp2") or targets["tp2"]),
        "tp3": float(raw.get("tp3") or targets["tp3"]),
        "risk_usd": float(raw.get("risk_usd") or 10.0),
        "margin": float(raw.get("margin") or raw.get("margin_isolated") or 20.0),
        "leverage": int(raw.get("leverage") or raw.get("safe_leverage") or 5),
        "open_time": str(raw.get("open_time") or raw.get("opened_at") or tehran_now().strftime("%Y-%m-%d %H:%M")),
        "tp1_done": bool(raw.get("tp1_done") or raw.get("tp1_hit") or False),
        "tp2_done": bool(raw.get("tp2_done") or raw.get("tp2_hit") or False),
        "tp3_done": bool(raw.get("tp3_done") or raw.get("tp3_hit") or False),
        "be_active": bool(raw.get("be_active") or raw.get("tp1_done") or raw.get("tp1_hit") or False),
        "last_price": float(raw.get("last_price") or 0.0),
    }


def load_positions(pos_file: str = POSITIONS_FILE, legacy_file: str = LEGACY_POSITIONS_FILE) -> dict:
    merged = {}
    for path in (legacy_file, pos_file):
        if not path or not os.path.exists(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                for k, v in d.items():
                    if k.startswith("_") or not isinstance(v, dict):
                        continue
                    norm_sym = k.lower() if k.lower().endswith("_usdt") else f"{k.lower()}_usdt"
                    norm = normalize_position(norm_sym, v)
                    if norm:
                        merged[norm_sym] = norm
        except Exception:
            continue
    return merged


def save_positions(positions: dict, pos_file: str = POSITIONS_FILE, legacy_file: str = LEGACY_POSITIONS_FILE):
    os.makedirs(os.path.dirname(pos_file) or ".", exist_ok=True)
    with open(pos_file, "w", encoding="utf-8") as f:
        json.dump(positions, f, indent=2, ensure_ascii=False)
    if legacy_file:
        os.makedirs(os.path.dirname(legacy_file) or ".", exist_ok=True)
        with open(legacy_file, "w", encoding="utf-8") as f:
            json.dump(positions, f, indent=2, ensure_ascii=False)


def log_closed_trade(
    sym: str,
    pos: dict,
    exit_price: float,
    r_multiple: float,
    exit_type: str,
    hist_file: str = TRADE_HIST_FILE,
) -> dict:
    now_ir = tehran_now()
    entry = float(pos["entry"])
    side = str(pos["side"]).upper()
    lev = int(pos.get("leverage", 5))
    raw_pct = ((exit_price - entry) / entry * 100.0) if side == "LONG" else ((entry - exit_price) / entry * 100.0)
    pnl_pct = round(raw_pct * lev, 2)
    clean_sym = sym.replace("_usdt", "").upper() + "USDT"

    record = {
        "symbol": clean_sym,
        "side": side,
        "direction": side,
        "entry": entry,
        "exit_price": float(exit_price),
        "r_multiple": round(float(r_multiple), 2),
        "exit_type": exit_type,
        "result": exit_type,
        "pnl_pct": pnl_pct,
        "leverage": lev,
        "opened_at": pos.get("open_time", now_ir.strftime("%Y-%m-%d %H:%M")),
        "closed_at": now_ir.strftime("%Y-%m-%d %H:%M:%S"),
        "date": now_ir.strftime("%Y-%m-%d"),
    }

    hist = []
    if os.path.exists(hist_file):
        try:
            with open(hist_file, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                if isinstance(loaded, list):
                    hist = loaded
        except Exception:
            hist = []

    hist.append(record)
    os.makedirs(os.path.dirname(hist_file) or ".", exist_ok=True)
    with open(hist_file, "w", encoding="utf-8") as f:
        json.dump(hist[-500:], f, indent=2, ensure_ascii=False)
    return record


def calc_floating_r(pos: dict, cur_price: float) -> float:
    entry = float(pos["entry"])
    init_sl = float(pos.get("initial_sl") or pos["sl"])
    r_dist = abs(entry - init_sl)
    if r_dist <= 1e-12 or cur_price <= 0:
        return 0.0
    if str(pos["side"]).upper() == "LONG":
        return (cur_price - entry) / r_dist
    return (entry - cur_price) / r_dist


def evaluate_position_lifecycle(sym: str, pos: dict, cur_price: float) -> tuple:
    if cur_price <= 0:
        return ("HOLD", pos, 0.0, "")

    pos = dict(pos)
    pos["last_price"] = cur_price
    side = str(pos["side"]).upper()
    is_long = side == "LONG"
    entry = float(pos["entry"])
    sl = float(pos["sl"])
    init_sl = float(pos.get("initial_sl") or sl)
    tp1 = float(pos["tp1"])
    tp2 = float(pos["tp2"])
    tp3 = float(pos["tp3"])
    coin = sym.replace("_usdt", "").upper()
    side_icon = "🟢" if is_long else "🔴"
    side_fa = f"{side_icon} <b>{side}</b>"

    sl_hit = (cur_price <= sl) if is_long else (cur_price >= sl)
    tp1_hit = (cur_price >= tp1) if is_long else (cur_price <= tp1)
    tp2_hit = (cur_price >= tp2) if is_long else (cur_price <= tp2)
    tp3_hit = (cur_price >= tp3) if is_long else (cur_price <= tp3)

    if not pos["tp1_done"]:
        if sl_hit:
            msg = (
                f"🛑 <b>گزارش فعال شدن حد ضرر (Stop Loss)</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"💎 <b>نماد:</b> <code>#{coin}USDT</code> ({side_fa})\n"
                f"🔹 <b>نقطه ورود:</b> <code>${fmt_price(entry)}</code>\n"
                f"🔻 <b>نقطه خروج:</b> <code>${fmt_price(cur_price)}</code>\n"
                f"📉 <b>نتیجه ثبت‌شده:</b> <code>-1.00R</code>\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"🛡 <i>پایبندی سخت‌گیرانه به حد ضرر مانع از افت بیشتر سرمایه شد.</i>\n"
                f"🆔 @crypto_digest_ir"
            )
            return ("CLOSED_SL", None, -1.0, msg)

        if tp1_hit:
            be_sl = calc_true_be_sl(entry, side)
            pos["tp1_done"] = True
            pos["be_active"] = True
            pos["sl"] = be_sl
            msg = (
                f"🎯 <b>تارگت اول (TP1) با موفقیت تاچ شد!</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"💎 <b>نماد:</b> <code>#{coin}USDT</code> ({side_fa})\n"
                f"🔹 <b>قیمت خروج پله‌ای:</b> <code>${fmt_price(cur_price)}</code> (<code>+1.20R</code>)\n"
                f"✅ <b>اقدام معاملاتی:</b> <b>۵۰٪ حجم پوزیشن</b> سیو سود شد.\n"
                f"🛡 <b>ریسک‌فری:</b> حد ضرر به نقطه ورود امن (BE) منتقل شد: <code>${fmt_price(be_sl)}</code>\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"🆔 @crypto_digest_ir"
            )
            return ("TP1", pos, 0.60, msg)

        return ("HOLD", pos, 0.0, "")

    if not pos["tp2_done"]:
        if sl_hit:
            msg = (
                f"🛡 <b>خروج باقیمانده پوزیشن در نقطه ریسک‌فری (BE)</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"💎 <b>نماد:</b> <code>#{coin}USDT</code> ({side_fa})\n"
                f"🔹 <b>قیمت خروج:</b> <code>${fmt_price(cur_price)}</code>\n"
                f"✅ <b>برآیند نهایی کل معامله:</b> <code>+0.60R</code> <i>(با احتساب ۵۰٪ سود TP1)</i>\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"🆔 @crypto_digest_ir"
            )
            return ("CLOSED_BE", None, 0.60, msg)

        if tp2_hit:
            pos["tp2_done"] = True
            pos["sl"] = tp1
            msg = (
                f"🎯🎯 <b>تارگت دوم (TP2) با موفقیت تاچ شد!</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"💎 <b>نماد:</b> <code>#{coin}USDT</code> ({side_fa})\n"
                f"🔹 <b>قیمت خروج پله‌ای:</b> <code>${fmt_price(cur_price)}</code> (<code>+2.50R</code>)\n"
                f"✅ <b>اقدام معاملاتی:</b> <b>۲۵٪ دیگر</b> سیو سود شد (مجموعاً ۷۵٪ خروج).\n"
                f"🔒 <b>قفل سود:</b> حد ضرر ۲۵٪ باقیمانده روی TP1 قفل شد: <code>${fmt_price(tp1)}</code>\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"🆔 @crypto_digest_ir"
            )
            return ("TP2", pos, 1.23, msg)

        return ("HOLD", pos, 0.0, "")

    if sl_hit:
        rem_r = calc_floating_r(pos, cur_price)
        total_r = round(0.5 * 1.2 + 0.25 * 2.5 + 0.25 * max(1.2, rem_r), 2)
        msg = (
            f"🔒 <b>بسته شدن ۲۵٪ نهایی پوزیشن روی سود قفل‌شده</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"💎 <b>نماد:</b> <code>#{coin}USDT</code> ({side_fa})\n"
            f"🔹 <b>قیمت خروج:</b> <code>${fmt_price(cur_price)}</code>\n"
            f"🏆 <b>برآیند نهایی کل پوزیشن:</b> <code>+{total_r:.2f}R</code>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🆔 @crypto_digest_ir"
        )
        return ("CLOSED_TRAIL", None, total_r, msg)

    if tp3_hit:
        total_r = round(0.5 * 1.2 + 0.25 * 2.5 + 0.25 * 4.0, 2)
        msg = (
            f"🏆🔥 <b>تارگت نهایی (TP3) تاچ شد! (فول تارگت)</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"💎 <b>نماد:</b> <code>#{coin}USDT</code> ({side_fa})\n"
            f"🔹 <b>قیمت خروج:</b> <code>${fmt_price(cur_price)}</code> (<code>+4.00R</code>)\n"
            f"💰 <b>برآیند نهایی کل پوزیشن:</b> <code>+{total_r:.2f}R</code>\n"
            f"🏆 معامله با حداکثر بازدهی طبق تارگت‌های تحلیلی بسته شد.\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🆔 @crypto_digest_ir"
        )
        return ("CLOSED_TP3", None, total_r, msg)

    return ("HOLD", pos, 0.0, "")


def get_1h_trend(sym: str) -> str:
    kl = get_klines(sym, "1h", 70)
    if len(kl) < 55:
        return "UNKNOWN"
    closed = [k["close"] for k in kl[:-1]]
    ema20 = calc_ema(closed, 20)
    ema50 = calc_ema(closed, 50)
    if ema20 > ema50 * 1.0005:
        return "BULLISH"
    if ema20 < ema50 * 0.9995:
        return "BEARISH"
    return "NEUTRAL"


def scan_symbol_setup(sym: str, btc_trend: str, diag: dict = None) -> dict:
    if diag is not None:
        diag["symbol"] = sym
        diag["price"] = 0.0
        diag["trend"] = "UNKNOWN"
        diag["reason"] = "نامشخص"

    if btc_trend not in ("BULLISH", "BEARISH"):
        if diag is not None:
            diag["reason"] = f"روند ۱ساعته بیت‌کوین خنثی است ({btc_trend})"
        return {}

    h1_trend = get_1h_trend(sym)
    if diag is not None:
        diag["trend"] = h1_trend

    if h1_trend != btc_trend:
        if diag is not None:
            diag["reason"] = f"روند ۱ساعته ({h1_trend}) همگام با روند بیت‌کوین ({btc_trend}) نیست"
        return {}

    kl = get_klines(sym, "15m", 60)
    if len(kl) < 35:
        if diag is not None:
            diag["reason"] = "داده‌های کندل ۱۵m ناکافی است"
        return {}

    closed_kl = kl[:-1]
    candle = closed_kl[-1]
    closes = [k["close"] for k in closed_kl]
    vols = [k["volume"] for k in closed_kl]
    entry = float(candle["close"])
    open_p = float(candle["open"])

    if diag is not None:
        diag["price"] = entry

    if entry <= 0:
        if diag is not None:
            diag["reason"] = "قیمت نامعتبر"
        return {}

    ema20 = calc_ema(closes, 20)
    rsi = calc_rsi(closes, 14)
    atr = calc_atr(closed_kl, 14)
    avg_vol = sum(vols[-21:-1]) / 20.0 if len(vols) >= 21 else (sum(vols) / len(vols) if vols else 0.0)
    cur_vol = float(candle["volume"])
    vol_ratio = (cur_vol / avg_vol) if avg_vol > 0 else 0.0

    if avg_vol <= 0 or cur_vol < avg_vol * 1.2 or atr <= 0:
        if diag is not None:
            diag["reason"] = f"حجم ناکافی ({vol_ratio:.2f}x کمتر از ۱.۲x میانگین ۲۰ کندل)"
        return {}

    side = ""
    if h1_trend == "BULLISH":
        if entry <= open_p:
            if diag is not None:
                diag["reason"] = f"کندل ۱۵m صعودی بسته نشد (حجم: {vol_ratio:.2f}x)"
            return {}
        if entry <= ema20:
            if diag is not None:
                diag["reason"] = f"قیمت زیر میانگین EMA20 تایم ۱۵m است (حجم: {vol_ratio:.2f}x)"
            return {}
        if not (52.0 <= rsi <= 78.0):
            if diag is not None:
                diag["reason"] = f"شاخص RSI در بازه ورود نیست ({rsi:.1f})"
            return {}
        side = "LONG"
    elif h1_trend == "BEARISH":
        if entry >= open_p:
            if diag is not None:
                diag["reason"] = f"کندل ۱۵m نزولی بسته نشد (حجم: {vol_ratio:.2f}x)"
            return {}
        if entry >= ema20:
            if diag is not None:
                diag["reason"] = f"قیمت بالای میانگین EMA20 تایم ۱۵m است (حجم: {vol_ratio:.2f}x)"
            return {}
        if not (22.0 <= rsi <= 48.0):
            if diag is not None:
                diag["reason"] = f"شاخص RSI در بازه ورود نیست ({rsi:.1f})"
            return {}
        side = "SHORT"
    else:
        if diag is not None:
            diag["reason"] = "عدم تطابق شروط ورود"
        return {}

    sl_dist = max(entry * 0.006, min(entry * 0.045, atr * 1.5))
    prec = 7 if entry < 0.01 else (5 if entry < 1 else (4 if entry < 1000 else 2))
    sl = round(entry - sl_dist, prec) if side == "LONG" else round(entry + sl_dist, prec)
    targets = calc_tp_targets(entry, sl, side)
    sizing = calc_r_risk_sizing(entry=entry, sl=sl, equity=DEFAULT_EQUITY, risk_pct=DEFAULT_RISK_PCT)

    if diag is not None:
        diag["reason"] = f"سیگنال {side} تایید شد"
        diag["side"] = side

    return {
        "symbol": sym,
        "side": side,
        "entry": entry,
        "sl": sl,
        "initial_sl": sl,
        "tp1": targets["tp1"],
        "tp2": targets["tp2"],
        "tp3": targets["tp3"],
        "rsi": round(rsi, 1),
        "vol_ratio": round(cur_vol / avg_vol, 2),
        "sizing": sizing,
    }




def get_xt_trade_button(sym: str) -> dict:
    """Generates a 1-click deep link inline button to the specific USDT-M perpetual contract on XT.com."""
    clean_sym = sym.lower().strip()
    pair_display = sym.upper().replace("_", "")
    xt_url = f"https://www.xt.com/en/futures/trade/{clean_sym}"
    return {
        "inline_keyboard": [
            [
                {
                    "text": f"🚀 معامله سریع {pair_display} در صرافی XT (یک کلیک)",
                    "url": xt_url
                }
            ]
        ]
    }

def format_entry_signal(setup: dict) -> str:
    coin = setup["symbol"].replace("_usdt", "").upper()
    side = setup["side"]
    side_icon = "🟢" if side == "LONG" else "🔴"
    side_fa = "خرید (LONG)" if side == "LONG" else "فروش (SHORT)"
    s = setup["sizing"]
    return (
        f"⚡ <b>سیگنال جدید فیوچرز [MTF 15m/1H]</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"💎 <b>جفت‌ارز:</b> <code>#{coin}USDT</code>\n"
        f"🧭 <b>جهت معامله:</b> {side_icon} <b>{side_fa}</b>\n"
        f"🔹 <b>نقطه ورود:</b> <code>${fmt_price(setup['entry'])}</code> <i>(کندل تایید ۱۵دقیقه)</i>\n"
        f"🎯 <b>تارگت اول (۵۰٪):</b> <code>${fmt_price(setup['tp1'])}</code> (+1.2R | انتقال SL به ورود)\n"
        f"🎯 <b>تارگت دوم (۲۵٪):</b> <code>${fmt_price(setup['tp2'])}</code> (+2.5R | قفل SL روی TP1)\n"
        f"🏆 <b>تارگت سوم (۲۵٪):</b> <code>${fmt_price(setup['tp3'])}</code> (+4.0R)\n"
        f"🛑 <b>حد ضرر (SL):</b> <code>${fmt_price(setup['sl'])}</code> ({s['sl_dist_pct']}%)\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"⚖️ <b>تنظیمات مدیریت ریسک (ایزوله | ۱R):</b>\n"
        f"• اهرم پیشنهادی: <code>{s['safe_leverage']}x</code> (Isolated)\n"
        f"• مارجین تخصیصی: <code>${s['required_margin']}</code> (به‌ازای ۱۰۰۰$ سرمایه)\n"
        f"• ریسک مجاز: <code>${s['risk_usd']}</code> (۱٪ بالانس)\n"
        f"• شاخص‌ها: RSI: <code>{setup['rsi']}</code> | حجم: <code>{setup['vol_ratio']}x</code>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🆔 @crypto_digest_ir"
    )


def format_active_radar(positions: dict, live_prices: dict, btc_trend: str) -> str:
    now_str = tehran_now().strftime("%H:%M")
    lines = [
        f"📡 <b>دیده‌بان لحظه‌ای پوزیشن‌های فعال فیوچرز</b>",
        f"⏰ ساعت <code>{now_str}</code> به‌وقت تهران | روند ۱ ساعته بیت‌کوین: <code>{btc_trend}</code>",
        "━━━━━━━━━━━━━━━━━━━━━",
    ]
    total_float_r = 0.0
    valid_count = 0
    for sym, pos in positions.items():
        coin = sym.replace("_usdt", "").upper()
        side = str(pos["side"]).upper()
        icon = "🟢" if side == "LONG" else "🔴"
        ep = float(pos["entry"])
        cp = float(live_prices.get(sym) or pos.get("last_price") or 0.0)
        if cp > 0:
            r_now = calc_floating_r(pos, cp)
            total_float_r += r_now
            valid_count += 1
            price_str = f"${fmt_price(cp)}"
            r_str = f"{r_now:+.2f}R"
        else:
            price_str = "در حال استعلام"
            r_str = "N/A"

        if pos.get("tp2_done"):
            st = "TP2 تاچ شد - سود روی TP1 قفل"
        elif pos.get("tp1_done"):
            st = "TP1 تاچ شد - ریسک‌فری (BE)"
        else:
            st = "در جریان (در انتظار TP1)"

        lines.append(
            f"◾ {icon} <b>#{coin}USDT</b> ({side})\n"
            f"   ورود: <code>${fmt_price(ep)}</code> | فعلی: <code>{price_str}</code> | شناور: <code>{r_str}</code>\n"
            f"   وضعیت: <i>{st}</i>"
        )

    lines.append("━━━━━━━━━━━━━━━━━━━━━")
    if valid_count > 0:
        lines.append(f"📊 <b>مجموع برآیند شناور کل:</b> <code>{total_float_r:+.2f}R</code>")
    lines.append("🛡 رصد آنی حد سود و ضرر هر ۵ دقیقه فعال است.")
    lines.append("🆔 @crypto_digest_ir")
    return "\n".join(lines)


def format_flat_radar(btc_price: float, btc_trend: str, news_status: str, scan_diagnostics: dict = None) -> str:
    now_str = tehran_now().strftime("%H:%M")
    btc_str = fmt_price(btc_price) if btc_price > 0 else "نامشخص"

    if "BULL" in str(btc_trend).upper():
        trend_badge = "🟢 صعودی (BULLISH)"
    elif "BEAR" in str(btc_trend).upper():
        trend_badge = "🔴 نزولی (BEARISH)"
    else:
        trend_badge = "⚪ رنج / خنثی"

    rows = []
    if scan_diagnostics:
        for sym, d in scan_diagnostics.items():
            sym_clean = sym.replace("_usdt", "").upper()
            p_val = d.get("price", 0.0)
            p_str = fmt_price(p_val) if p_val > 0 else "---"
            reason = d.get("reason", "تثبیت در محدوده رنج")
            rows.append(f"▫️ <code>{sym_clean}/USDT</code> (<code>${p_str}</code>)\n   └ <i>{reason}</i>")
    symbols_block = "\n".join(rows) if rows else "▫️ تمام نمادهای تحت نظر در وضعیت رنج بدون شکست معتبر هستند."

    return (
        f"📡 <b>دیدبان ساعتی وضعیت بازار فیوچرز</b>\n"
        f"⏰ ساعت <code>{now_str}</code> به‌وقت تهران\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🪙 <b>قیمت بیت‌کوین (BTC):</b> <code>${btc_str}</code>\n"
        f"📊 <b>روند ۱ ساعته لیدر:</b> {trend_badge}\n"
        f"📰 <b>سپر اخبار اقتصادی:</b> <code>{news_status}</code>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🔍 <b>وضعیت تکنیکال ۱۰ نماد تحت رصد:</b>\n\n"
        f"{symbols_block}\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🛡 <b>فیلتر تاییدیه ورود:</b>\n"
        f"<i>سیگنال ورود فقط با هم‌راستایی روند ۱H، شکست معتبر در کندل ۱۵m و تاییدیه حجم (حداقل ۱.۲x) صادر می‌گردد.</i>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🆔 @crypto_digest_ir"
    )



def read_last_pulse(pulse_file: str = PULSE_FILE) -> float:
    try:
        if os.path.exists(pulse_file):
            with open(pulse_file, "r", encoding="utf-8") as f:
                return float(f.read().strip() or 0)
    except Exception:
        pass
    return 0.0


def write_last_pulse(ts: float, pulse_file: str = PULSE_FILE):
    os.makedirs(os.path.dirname(pulse_file) or ".", exist_ok=True)
    with open(pulse_file, "w", encoding="utf-8") as f:
        f.write(str(int(ts)))


def main():
    can_persist = has_write_permission()
    positions = load_positions()
    state_changed = False
    live_prices = {}

    print(f"[*] Loaded {len(positions)} active positions.")
    to_close = []
    for sym, pos in list(positions.items()):
        cur_price = get_live_price(sym)
        if cur_price <= 0:
            continue
        live_prices[sym] = cur_price
        side = pos.get("side", "LONG")
        entry = float(pos.get("entry", cur_price))
        sl = float(pos.get("sl", 0.0))
        tp1 = float(pos.get("tp1", 0.0))
        tp2 = float(pos.get("tp2", 0.0))
        tp3 = float(pos.get("tp3", 0.0))
        stage = pos.get("stage", "OPEN")
        be_applied = pos.get("be_applied", False)

        is_sl = (cur_price <= sl) if side == "LONG" else (cur_price >= sl)
        if is_sl:
            r_mult = -1.0 if not be_applied else 0.0
            pnl_usd = pos.get("risk_usd", DEFAULT_RISK_USD) * r_mult * (0.5 if stage == "TP1_HIT" else (0.25 if stage == "TP2_HIT" else 1.0))
            msg = format_exit_signal(pos, "STOP_LOSS", cur_price, r_mult, pnl_usd)
            tg_send(msg)
            to_close.append(sym)
            state_changed = True
            continue

        if stage == "OPEN":
            hit_tp1 = (cur_price >= tp1) if side == "LONG" else (cur_price <= tp1)
            if hit_tp1:
                pos["stage"] = "TP1_HIT"
                pos["be_applied"] = True
                new_sl = round(entry * 1.0015, 6) if side == "LONG" else round(entry * 0.9985, 6)
                pos["sl"] = new_sl
                r_mult = 1.2
                pnl_usd = pos.get("risk_usd", DEFAULT_RISK_USD) * 0.5 * 1.2
                msg = format_tp_update(pos, "TP1", cur_price, r_mult, pnl_usd, new_sl)
                tg_send(msg)
                state_changed = True

        elif stage == "TP1_HIT":
            hit_tp2 = (cur_price >= tp2) if side == "LONG" else (cur_price <= tp2)
            if hit_tp2:
                pos["stage"] = "TP2_HIT"
                pos["sl"] = tp1
                r_mult = 2.5
                pnl_usd = pos.get("risk_usd", DEFAULT_RISK_USD) * 0.25 * 2.5
                msg = format_tp_update(pos, "TP2", cur_price, r_mult, pnl_usd, tp1)
                tg_send(msg)
                state_changed = True

        elif stage == "TP2_HIT":
            hit_tp3 = (cur_price >= tp3) if side == "LONG" else (cur_price <= tp3)
            if hit_tp3:
                r_mult = 4.0
                pnl_usd = pos.get("risk_usd", DEFAULT_RISK_USD) * 0.25 * 4.0
                msg = format_exit_signal(pos, "TP3_FULL", cur_price, r_mult, pnl_usd)
                tg_send(msg)
                to_close.append(sym)
                state_changed = True

    for sym in to_close:
        if sym in positions:
            del positions[sym]

    btc_trend = get_1h_trend("btc_usdt")
    news_ok, news_status = check_news_guard()
    print(f"[*] BTC 1H Trend: {btc_trend} | News Guard: {news_status}")

    scan_diagnostics = {}
    if btc_trend in ("BULLISH", "BEARISH") and news_ok:
        for sym in SYMBOLS:
            if sym in positions:
                continue
            try:
                diag = {}
                setup = scan_symbol_setup(sym, btc_trend, diag=diag)
                cur_p = diag.get("price", 0.0)
                if cur_p > 0:
                    live_prices[sym] = cur_p
                scan_diagnostics[sym] = diag
                if not setup:
                    print(f"[-] {sym}: {diag.get('reason', 'no setup')}")
                    continue
                print(f"[ENTRY-FOUND] {sym} {setup['side']} @ {setup['entry']}")
                msg = format_entry_signal(setup)
                btn = get_xt_trade_button(sym)
                delivered = tg_send(msg, reply_markup=btn)
                if delivered or can_persist:
                    s = setup["sizing"]
                    positions[sym] = normalize_position(sym, {
                        "symbol": sym,
                        "side": setup["side"],
                        "entry": setup["entry"],
                        "sl": setup["sl"],
                        "initial_sl": setup["sl"],
                        "tp1": setup["tp1"],
                        "tp2": setup["tp2"],
                        "tp3": setup["tp3"],
                        "risk_usd": s["risk_usd"],
                        "margin": s["required_margin"],
                        "leverage": s["safe_leverage"],
                        "open_time": tehran_now().strftime("%Y-%m-%d %H:%M"),
                        "last_price": setup["entry"],
                    })
                    live_prices[sym] = setup["entry"]
                    state_changed = True
            except Exception as e:
                print(f"[ERROR] scan {sym}: {e}")
    else:
        print(f"[*] New entries paused: BTC={btc_trend}, News={news_status}")
        for sym in SYMBOLS:
            if sym not in positions:
                p = get_live_price(sym)
                if p > 0:
                    live_prices[sym] = p
                reason = "سپر اخبار اقتصادی فعال است" if not news_ok else f"روند بیت‌کوین خنثی است ({btc_trend})"
                scan_diagnostics[sym] = {"symbol": sym, "price": p, "reason": reason}

    now_ts = time.time()
    last_pulse = read_last_pulse()
    if last_pulse == 0 or (now_ts - last_pulse) >= PULSE_INTERVAL_SEC:
        if positions:
            for sym in positions:
                if sym not in live_prices or live_prices[sym] <= 0:
                    p = get_live_price(sym)
                    if p > 0:
                        live_prices[sym] = p
            radar_msg = format_active_radar(positions, live_prices, btc_trend)
        else:
            btc_p = live_prices.get("btc_usdt") or get_live_price("btc_usdt")
            radar_msg = format_flat_radar(btc_p, btc_trend, news_status, scan_diagnostics)
        if tg_send(radar_msg) and can_persist:
            write_last_pulse(now_ts)
            print("[+] Hourly radar pulse delivered & timestamp saved.")

    if can_persist and (state_changed or positions):
        save_positions(positions)

    print("[+] MTF engine run completed.")



if __name__ == "__main__":
    main()
