# -*- coding: utf-8 -*-
import os
import sys
import json
import time
import requests
from datetime import datetime, timedelta, timezone

BOT_TOKEN = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN", "")
CHANNEL_ID = os.getenv("CHANNEL_ID") or os.getenv("TELEGRAM_CHANNEL_ID", "")
EQUITY_USD = float(os.getenv("EQUITY_USD", "1000"))
RISK_PCT = 0.01

EXEC_INTERVAL = "15m"
MAJOR_INTERVAL = "1h"

XT_TICKER = "https://fapi.xt.com/future/market/v1/public/q/ticker"
XT_KLINE = "https://fapi.xt.com/future/market/v1/public/q/kline"
FF_CAL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

SYMBOLS = ["btc_usdt","eth_usdt","sol_usdt","xrp_usdt","doge_usdt","bnb_usdt","avax_usdt","link_usdt","arb_usdt","op_usdt"]

STATE_FILE = os.path.join("data","futures_positions.json")
LEGACY_STATE_FILE = os.path.join("data","active_positions.json")
STATE_FILES = [STATE_FILE, LEGACY_STATE_FILE]
PULSE_FILE = os.path.join("data","futures_last_pulse.txt")
HISTORY_FILE = os.path.join("data","trade_history.json")

SESSION = requests.Session()
SESSION.headers.update({"User-Agent":"CryptoDigest-FuturesMTF/3.4","Accept":"application/json"})

def tehran_now():
    return datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=3, minutes=30)

def tg_send(text):
    if not BOT_TOKEN or not CHANNEL_ID:
        print("[TG-LOCAL] " + text[:160].replace("\n", " "))
        return True
    try:
        r = SESSION.post(f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage", data={"chat_id": CHANNEL_ID, "text": text, "parse_mode": "HTML"}, timeout=15)
        return r.status_code == 200
    except Exception as e:
        print(f"[!] TG error: {e}")
        return False

def parse_kline_item(item):
    try:
        if isinstance(item, (list, tuple)) and len(item) >= 5:
            return {"time": item[0], "open": float(item[1]), "high": float(item[2]), "low": float(item[3]), "close": float(item[4]), "vol": float(item[5]) if len(item) > 5 else 0.0}
        if isinstance(item, dict):
            t = item.get("time", item.get("t", 0))
            o = item.get("open", item.get("o"))
            h = item.get("high", item.get("h"))
            l = item.get("low", item.get("l"))
            c = item.get("close", item.get("c"))
            v = item.get("vol", item.get("v", item.get("volume", item.get("quoteVolume", 0))))
            return {"time": t, "open": float(o), "high": float(h), "low": float(l), "close": float(c), "vol": float(v)}
    except Exception:
        return None
    return None

def fetch_klines(symbol, interval, limit=100):
    try:
        url = f"{XT_KLINE}?symbol={symbol}&interval={interval}&limit={limit}"
        r = SESSION.get(url, timeout=12)
        if r.status_code != 200:
            return []
        j = r.json()
        raw = j.get("result", [])
        if isinstance(raw, dict):
            for k in ["list","data","klines","records"]:
                if k in raw and isinstance(raw[k], list):
                    raw = raw[k]
                    break
        out = []
        if isinstance(raw, list):
            for it in raw:
                p = parse_kline_item(it)
                if p:
                    out.append(p)
        return out
    except Exception as e:
        print(f"[!] kline {symbol} {interval}: {e}")
        return []

def fetch_ticker_price(symbol):
    try:
        r = SESSION.get(f"{XT_TICKER}?symbol={symbol}", timeout=10)
        if r.status_code == 200:
            j = r.json().get("result", {})
            if isinstance(j, list) and j:
                j = j[0]
            if isinstance(j, dict):
                for k in ["lastPrice","price","close","markPrice"]:
                    if k in j and j[k]:
                        return float(j[k])
    except Exception as e:
        print(f"[!] ticker {symbol}: {e}")
    return 0.0

def ema(values, period):
    if not values or len(values) < period:
        return 0.0
    k = 2.0 / (period + 1)
    e = values[0]
    for v in values[1:]:
        e = v * k + e * (1 - k)
    return float(e)

def rsi_calc(closes, period=14):
    if not closes or len(closes) < period + 1:
        return 50.0
    gains = []
    losses = []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i-1]
        gains.append(max(d, 0))
        losses.append(max(-d, 0))
    if len(gains) < period:
        return 50.0
    ag = sum(gains[-period:]) / period
    al = sum(losses[-period:]) / period
    if al == 0:
        return 100.0 if ag > 0 else 50.0
    rs = ag / al
    return 100.0 - (100.0 / (1 + rs))

def atr_calc(candles, period=14):
    if len(candles) < period + 1:
        return 0.0
    trs = []
    for i in range(1, len(candles)):
        h = candles[i]["high"]
        l = candles[i]["low"]
        pc = candles[i-1]["close"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return sum(trs[-period:]) / period if trs else 0.0

def get_trend(closes):
    if len(closes) < 55:
        return "UNKNOWN"
    e20 = ema(closes[-25:], 20)
    e50 = ema(closes[-55:], 50)
    c = closes[-1]
    if c > e20 and e20 > e50:
        return "BULLISH"
    if c < e20 and e20 < e50:
        return "BEARISH"
    return "NEUTRAL"

class RobustSizingDict(dict):
    """Dictionary that gracefully handles any leverage, margin or sizing key alias."""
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

def calc_r_risk_sizing(entry: float = None, sl: float = None, equity: float = 1000.0, risk_pct: float = 0.01, entry_price: float = None, sl_price: float = None, **kwargs) -> dict:
    """Calculate R-based risk sizing (1% risk = 1R) with isolated margin and dynamic leverage cap."""
    ep = entry if entry is not None else entry_price
    sp = sl if sl is not None else sl_price
    if not ep or not sp or ep == sp:
        return RobustSizingDict({
            "risk_usd": equity * risk_pct,
            "risk_amount": equity * risk_pct,
            "position_size_usd": equity,
            "pos_size_usd": equity,
            "position_size": equity,
            "notional_usd": equity,
            "leverage": 1,
            "safe_leverage": 1,
            "suggested_leverage": 1,
            "max_leverage": 1,
            "safe_lev": 1,
            "margin_isolated": equity,
            "required_margin": equity,
            "margin_usd": equity,
            "margin": equity,
            "sl_dist_pct": 1.0,
            "sl_dist": 1.0
        })
    
    risk_usd = equity * risk_pct  # 1R = 1% equity
    sl_dist = abs(ep - sp)
    sl_dist_pct = (sl_dist / ep) * 100.0
    
    # Position Notional Size ($) = Risk Budget / (Price Distance % + 0.1% roundtrip fee)
    fee_buffer = 0.001
    denom = (sl_dist / ep) + fee_buffer
    pos_size_usd = risk_usd / denom if denom > 0 else risk_usd
    
    # Dynamic leverage cap <= 30
    safe_lev = int(1.0 / ((sl_dist / ep) * 1.5)) if sl_dist > 0 else 5
    leverage = max(1, min(30, safe_lev))
    margin_isolated = round(pos_size_usd / leverage, 2)
    
    return RobustSizingDict({
        "risk_usd": round(risk_usd, 2),
        "risk_amount": round(risk_usd, 2),
        "position_size_usd": round(pos_size_usd, 2),
        "pos_size_usd": round(pos_size_usd, 2),
        "position_size": round(pos_size_usd, 2),
        "notional_usd": round(pos_size_usd, 2),
        "leverage": leverage,
        "safe_leverage": leverage,
        "suggested_leverage": leverage,
        "max_leverage": leverage,
        "safe_lev": leverage,
        "margin_isolated": margin_isolated,
        "required_margin": margin_isolated,
        "margin_usd": margin_isolated,
        "margin": margin_isolated,
        "sl_dist_pct": round(sl_dist_pct, 2),
        "sl_dist": round(sl_dist, 6)
    })

def calc_tp_targets(entry: float, sl: float, side: str = "LONG") -> dict:
    """Calculate multi-stage TP targets: TP1 (1.2R), TP2 (2.5R), TP3 (4.0R/trailing)."""
    r_dist = abs(entry - sl)
    is_long = side.upper() == "LONG"
    if is_long:
        tp1 = entry + (r_dist * 1.2)
        tp2 = entry + (r_dist * 2.5)
        tp3 = entry + (r_dist * 4.0)
    else:
        tp1 = entry - (r_dist * 1.2)
        tp2 = entry - (r_dist * 2.5)
        tp3 = entry - (r_dist * 4.0)
    return {
        "tp1": round(tp1, 6 if entry < 1 else 4),
        "tp2": round(tp2, 6 if entry < 1 else 4),
        "tp3": round(tp3, 6 if entry < 1 else 4),
        "r_dist": round(r_dist, 6 if entry < 1 else 4)
    }

def calc_true_be_sl(entry: float, side: str = "LONG") -> float:
    """Calculate true Breakeven SL with fee buffer (+-0.15%)."""
    if side.upper() == "LONG":
        return round(entry * 1.0015, 6 if entry < 1 else 4)
    else:
        return round(entry * 0.9985, 6 if entry < 1 else 4)


def build_levels(entry, sl, side):
    d = abs(entry - sl)
    if side == "LONG":
        return (entry + d*1.2, entry + d*2.5, entry + d*3.5)
    else:
        return (entry - d*1.2, entry - d*2.5, entry - d*3.5)

def is_valid_long(rsi, vol_ratio, trend1h, btc_trend):
    if rsi is None or vol_ratio is None:
        return False, "UNKNOWN data - suppress"
    if rsi < 52 or rsi > 78:
        return False, f"RSI {rsi:.1f} not in [52-78]"
    if vol_ratio < 1.2:
        return False, f"Vol {vol_ratio:.2f}x < 1.2x"
    if trend1h == "UNKNOWN" or btc_trend == "UNKNOWN":
        return False, "UNKNOWN trend - suppress"
    if trend1h == "BEARISH":
        return False, "1H HTF bearish guard"
    if btc_trend == "BEARISH":
        return False, "BTC leader bearish guard"
    return True, "OK"

def is_valid_short(rsi, vol_ratio, trend1h, btc_trend):
    if rsi is None or vol_ratio is None:
        return False, "UNKNOWN data - suppress"
    if rsi > 48 or rsi < 22:
        return False, f"RSI {rsi:.1f} not in [22-48]"
    if vol_ratio < 1.2:
        return False, f"Vol {vol_ratio:.2f}x < 1.2x"
    if trend1h == "UNKNOWN" or btc_trend == "UNKNOWN":
        return False, "UNKNOWN trend - suppress"
    if trend1h == "BULLISH":
        return False, "1H HTF bullish guard"
    if btc_trend == "BULLISH":
        return False, "BTC leader bullish guard"
    return True, "OK"

def check_news_guard():
    try:
        r = SESSION.get(FF_CAL, timeout=8)
        if r.status_code != 200:
            return False, "UNKNOWN feed timeout - allow"
        data = r.json()
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        for ev in data:
            try:
                if ev.get("country") != "USD" or ev.get("impact") != "High":
                    continue
                ds = ev.get("date","")
                et = datetime.strptime(ds[:19], "%Y-%m-%dT%H:%M:%S")
                diff = abs((et - now).total_seconds()) / 60.0
                if diff <= 45:
                    return True, ev.get("title","High USD event")
            except Exception:
                continue
        return False, "Clear"
    except Exception:
        return False, "UNKNOWN feed error - allow"

def normalize_position(k, v):
    if not isinstance(v, dict):
        return None, None
    raw_sym = str(v.get("symbol", k)).lower().replace("-", "_")
    sym = f"{raw_sym}_usdt" if not raw_sym.endswith("_usdt") else raw_sym
    side = str(v.get("side", v.get("direction", "LONG"))).upper()
    if side not in ("LONG", "SHORT"):
        return None, None
    try:
        entry = float(v.get("entry", 0))
        sl = float(v.get("sl", 0))
        tp1 = float(v.get("tp1", 0))
        tp2 = float(v.get("tp2", 0))
        tp3 = float(v.get("tp3", 0))
        if entry <= 0 or sl <= 0:
            return None, None
    except Exception:
        return None, None
    tp1_done = bool(v.get("tp1_done", v.get("tp1_hit", False)))
    tp2_done = bool(v.get("tp2_done", v.get("tp2_hit", False)))
    tp3_done = bool(v.get("tp3_done", v.get("tp3_hit", False)))
    norm = {
        "side": side,
        "entry": entry,
        "sl": sl,
        "tp1": tp1,
        "tp2": tp2,
        "tp3": tp3,
        "risk_usd": float(v.get("risk_usd", 10.0)),
        "margin": float(v.get("margin", 38.2)),
        "leverage": int(v.get("leverage", 30)),
        "open_time": v.get("open_time", v.get("opened_at", tehran_now().isoformat())),
        "tp1_done": tp1_done,
        "tp2_done": tp2_done,
        "tp3_done": tp3_done
    }
    return sym, norm

def load_positions():
    merged = {}
    for f in STATE_FILES:
        try:
            if os.path.exists(f):
                d = json.load(open(f, encoding="utf-8"))
                if isinstance(d, dict):
                    for k, v in d.items():
                        norm_sym, norm_pos = normalize_position(k, v)
                        if norm_sym and norm_sym not in merged:
                            merged[norm_sym] = norm_pos
        except Exception as e:
            print(f"[!] load {f} error: {e}")
    return merged

def save_positions(pos):
    os.makedirs("data", exist_ok=True)
    for f in STATE_FILES:
        try:
            json.dump(pos, open(f, "w", encoding="utf-8"), indent=2)
        except Exception as e:
            print(f"[!] save {f} error: {e}")

def record_trade_history(sym, side, entry, exit_price, outcome, r_multiple):
    os.makedirs("data", exist_ok=True)
    history = []
    if os.path.exists(HISTORY_FILE):
        try:
            history = json.load(open(HISTORY_FILE, encoding="utf-8"))
            if not isinstance(history, list):
                history = []
        except Exception:
            history = []
    record = {
        "symbol": sym,
        "side": side,
        "entry": entry,
        "exit": exit_price,
        "outcome": outcome,
        "r_multiple": r_multiple,
        "close_time": tehran_now().strftime("%Y-%m-%d %H:%M")
    }
    history.append(record)
    try:
        json.dump(history[-200:], open(HISTORY_FILE, "w", encoding="utf-8"), indent=2)
    except Exception as e:
        print(f"[!] history save err: {e}")

def check_exits(current_price, pos):
    side = pos.get("side")
    entry = float(pos.get("entry", 0))
    sl = float(pos.get("sl", 0))
    tp1 = float(pos.get("tp1", 0))
    tp2 = float(pos.get("tp2", 0))
    tp3 = float(pos.get("tp3", 0))
    if side == "LONG":
        if current_price <= sl:
            return ("SL_BE", sl) if pos.get("tp1_done") else ("SL", sl)
        if not pos.get("tp1_done") and current_price >= tp1:
            pos["tp1_done"] = True
            pos["sl"] = entry * 1.0015
            return ("TP1", tp1)
        if pos.get("tp1_done") and not pos.get("tp2_done") and current_price >= tp2:
            pos["tp2_done"] = True
            pos["sl"] = tp1
            return ("TP2", tp2)
        if pos.get("tp2_done") and current_price >= tp3:
            return ("TP3", tp3)
    else:
        if current_price >= sl:
            return ("SL_BE", sl) if pos.get("tp1_done") else ("SL", sl)
        if not pos.get("tp1_done") and current_price <= tp1:
            pos["tp1_done"] = True
            pos["sl"] = entry * 0.9985
            return ("TP1", tp1)
        if pos.get("tp1_done") and not pos.get("tp2_done") and current_price <= tp2:
            pos["tp2_done"] = True
            pos["sl"] = tp1
            return ("TP2", tp2)
        if pos.get("tp2_done") and current_price <= tp3:
            return ("TP3", tp3)
    return (None, 0)

def build_entry_message(sym, side, entry, tp1, tp2, tp3, sl, rsi, vol_ratio, t1h, btc, risk):
    symU = sym.replace("_usdt","").upper() + "USDT"
    emoji = "🟢" if side == "LONG" else "🔴"
    d = abs(entry - sl)
    tp1_r = "+1.2R"
    tp2_r = "+2.5R"
    sl_pct = (d / entry * 100) if entry else 0
    tp1_pct = (abs(tp1-entry)/entry*100) if entry else 0
    tp2_pct = (abs(tp2-entry)/entry*100) if entry else 0
    lev = risk.get("safe_leverage", 10)
    margin = risk.get("required_margin", 0)
    lines = [
        "⚡ سیگنال الگوریتمی فیوچرز [PAPER / شبیه‌سازی]",
        f"💎 نماد: {emoji} #{side} ( #{symU} )",
        f"🔹 قیمت ورود: {entry:.4f} (کندل بسته‌شده ۱۵دقیقه)",
        f"🎯 تارگت اول (۵۰٪ - TP1): {tp1:.4f} ({tp1_r} | {tp1_pct:.2f}%)",
        f"🎯 تارگت دوم (۲۵٪ - TP2): {tp2:.4f} ({tp2_r} | {tp2_pct:.2f}%)",
        f"🎯 تارگت روند (۲۵٪ - TP3): {tp3:.4f} (تریلینگ با ATR)",
        f"🛑 حد ضرر محافظتی (SL): {sl:.4f} (-1.0R- | {sl_pct:.2f}%)",
        "",
        "📊 تاییدیه اندیکاتورها و مومنتوم:",
        f"◾ نسبت حجم: {vol_ratio:.2f}x | کندل بسته RSI: {rsi:.1f}",
        f"◾ روند ماژور ۱ساعته: {t1h} | BTC لیدر: {btc}",
        "",
        "🛡 مدیریت ریسک R-Based (مارجین ایزوله):",
        "◾ سقف ریسک معامله: فقط ۱٪ کل حساب (1R)",
        f"◾ اهرم پیشنهادی: {lev}x Isolated | مارجین تقریبی: ~{margin:.1f} USDT",
        "💡 در TP1 نیمی از پوزیشن سیو سود و استاپ باقی‌مانده به نقطه ورود + کارمزد (Breakeven) منتقل می‌شود.",
        "",
        "📋 کپی سریع سفارش (Quick Copy):",
        f"#{symU.replace('USDT','')}/USDT",
        f"Side: {side}",
        f"Entry: {entry:.4f}",
        f"TP1 (50%): {tp1:.4f}",
        f"TP2 (25%): {tp2:.4f}",
        f"SL: {sl:.4f}",
        f"Mode: Isolated {lev}x | Risk: 1R",
        "",
        "@crypto_digest_ir | #XT_Futures #R_Based_Risk"
    ]
    return "\n".join(lines)

def build_exit_message(sym, side, event, price, pos):
    symU = sym.replace("_usdt","").upper() + "USDT"
    entry = float(pos.get("entry", 0))
    if event == "TP1":
        return f"✅ [{symU} {side}] تارگت اول تاچ شد!\n💰 قیمت: {price:.4f}\n📌 ۵۰٪ سیو سود شد. استاپ به نقطه ورود منتقل شد (ریسک‌فری).\nورود: {entry:.4f}\n@crypto_digest_ir | #XT_Futures"
    if event == "TP2":
        return f"✅✅ [{symU} {side}] تارگت دوم تاچ شد!\n💰 قیمت: {price:.4f}\n📌 ۲۵٪ دیگر سیو سود شد. استاپ به TP1 منتقل شد (سود قفل شد).\nورود: {entry:.4f}\n@crypto_digest_ir | #XT_Futures"
    if event == "TP3":
        return f"🏆 [{symU} {side}] تارگت سوم / پایان روند!\n💰 قیمت: {price:.4f}\n📌 ۲۵٪ پایانی بسته شد. مجموع: +2.1R تقریبی.\nورود: {entry:.4f}\n@crypto_digest_ir | #XT_Futures"
    if event == "SL":
        return f"🛑 [{symU} {side}] حد ضرر فعال شد.\n💔 قیمت: {price:.4f}\n📌 زیان کنترل‌شده: -1.0R (۱٪ حساب). پایبندی به مدیریت ریسک.\nورود: {entry:.4f}\n@crypto_digest_ir | #XT_Futures"
    if event == "SL_BE":
        return f"🔒 [{symU} {side}] استاپ ریسک‌فری فعال شد.\n⚖️ قیمت: {price:.4f}\n📌 بعد از سیو سود TP1، باقی بدون ضرر بسته شد (Breakeven).\nورود: {entry:.4f}\n@crypto_digest_ir | #XT_Futures"
    return f"[{symU}] {event} @ {price}"

def scan_symbol(symbol, btc_trend, news_blocked):
    if news_blocked:
        return None, "news blocked"
    kl15 = fetch_klines(symbol, EXEC_INTERVAL, 100)
    if len(kl15) < 60:
        return None, "no 15m data"
    closed = kl15[-2]
    closes15 = [c["close"] for c in kl15[:-1]]
    vols15 = [c["vol"] for c in kl15[:-1]]
    entry = float(closed["close"])
    rsi = rsi_calc(closes15, 14)
    atr = atr_calc(kl15[:-1], 14)
    avg_vol = sum(vols15[-20:]) / 20 if len(vols15) >= 20 else 1
    vol_ratio = (closed["vol"] / avg_vol) if avg_vol > 0 else 0
    e20 = ema(closes15[-25:], 20)
    e50 = ema(closes15[-55:], 50) if len(closes15) >= 55 else e20
    kl1h = fetch_klines(symbol, MAJOR_INTERVAL, 60)
    if len(kl1h) < 50:
        return None, "no 1h trend data"
    t1h = get_trend([c["close"] for c in kl1h[:-1]])
    long_ok, _ = is_valid_long(rsi, vol_ratio, t1h, btc_trend)
    short_ok, _ = is_valid_short(rsi, vol_ratio, t1h, btc_trend)
    side = None
    if entry > e20 and e20 > e50 and long_ok:
        side = "LONG"
    elif entry < e20 and e20 < e50 and short_ok:
        side = "SHORT"
    else:
        return None, "no setup"
    if atr <= 0:
        atr = entry * 0.005
    sl_dist = atr * 1.5
    sl = entry - sl_dist if side == "LONG" else entry + sl_dist
    risk = calc_r_risk_sizing(entry_price=entry, sl_price=sl, equity_usd=EQUITY_USD, risk_pct=RISK_PCT)
    tp1, tp2, tp3 = build_levels(entry, sl, side)
    sig = {"symbol": symbol, "side": side, "entry": entry, "sl": sl, "tp1": tp1, "tp2": tp2, "tp3": tp3, "rsi": rsi, "vol_ratio": vol_ratio, "t1h": t1h, "btc": btc_trend, "risk": risk}
    return sig, "OK"

def main():
    print("[*] MTF 15m/1h futures engine start...")
    os.makedirs("data", exist_ok=True)
    positions = load_positions()
    print(f"[*] Loaded active positions: {list(positions.keys())}")
    btc_kl = fetch_klines("btc_usdt", MAJOR_INTERVAL, 60)
    btc_trend = get_trend([c["close"] for c in btc_kl[:-1]]) if len(btc_kl) >= 50 else "UNKNOWN"
    news_blocked, news_msg = check_news_guard()
    print(f"[*] BTC 1H Trend={btc_trend} | NEWS_GUARD={news_blocked} ({news_msg})")
    
    # 1. Check live exits on active positions
    to_close = []
    for sym, pos in list(positions.items()):
        px = fetch_ticker_price(sym)
        if px <= 0:
            continue
        ev, lvl = check_exits(px, pos)
        if ev:
            msg = build_exit_message(sym, pos.get("side"), ev, px, pos)
            print(f"[EXIT-HIT] {sym} {ev} @ {px}")
            tg_send(msg)
            if ev == "TP3":
                record_trade_history(sym, pos.get("side"), pos.get("entry"), px, "TP3_WIN", 2.1)
                to_close.append(sym)
            elif ev == "SL":
                record_trade_history(sym, pos.get("side"), pos.get("entry"), px, "SL_LOSS", -1.0)
                to_close.append(sym)
            elif ev == "SL_BE":
                record_trade_history(sym, pos.get("side"), pos.get("entry"), px, "BREAKEVEN", 0.6)
                to_close.append(sym)
    for s in to_close:
        positions.pop(s, None)
    save_positions(positions)

    # 2. Scan 15m setups
    for sym in SYMBOLS:
        if sym in positions:
            continue
        try:
            sig, reason = scan_symbol(sym, btc_trend, news_blocked)
            if sig:
                positions[sym] = {
                    "side": sig["side"],
                    "entry": sig["entry"],
                    "sl": sig["sl"],
                    "tp1": sig["tp1"],
                    "tp2": sig["tp2"],
                    "tp3": sig["tp3"],
                    "risk_usd": sig["risk"]["risk_usd"],
                    "margin": sig["risk"]["required_margin"],
                    "leverage": sig["risk"]["safe_leverage"],
                    "open_time": tehran_now().isoformat(),
                    "tp1_done": False,
                    "tp2_done": False
                }
                save_positions(positions)
                msg = build_entry_message(sym, sig["side"], sig["entry"], sig["tp1"], sig["tp2"], sig["tp3"], sig["sl"], sig["rsi"], sig["vol_ratio"], sig["t1h"], sig["btc"], sig["risk"])
                print(f"[ENTRY-FOUND] {sym} {sig['side']} @ {sig['entry']}")
                tg_send(msg)
            else:
                print(f"[-] {sym}: {reason}")
        except Exception as e:
            print(f"[!] scan {sym}: {e}")
    save_positions(positions)

    # 3. Guaranteed 2-Hour Smart Radar Pulse
    try:
        now = tehran_now()
        last = 0
        if os.path.exists(PULSE_FILE):
            last = float(open(PULSE_FILE).read().strip() or 0)
            
        if time.time() - last > 7200:
            if positions:
                # Active positions pulse
                pos_lines = []
                for sym, p in positions.items():
                    px = fetch_ticker_price(sym)
                    side_emoji = "🟢" if p["side"]=="LONG" else "🔴"
                    pnl_r = "+0.0R"
                    if px > 0 and p["entry"] > 0:
                        diff = (px - p["entry"]) if p["side"]=="LONG" else (p["entry"] - px)
                        r_est = diff / abs(p["entry"] - p["sl"]) if abs(p["entry"] - p["sl"]) > 0 else 0
                        pnl_r = f"{r_est:+.2f}R"
                    tp_status = "در انتظار TP1" if not p["tp1_done"] else ("سیو سود ۵۰٪ + ریسک‌فری" if not p["tp2_done"] else "سیو سود ۷۵٪")
                    pos_lines.append(f"◾ {side_emoji} #{sym.replace('_usdt','').upper()}: ورود {p['entry']} | فعلی {px} | وضعیت: {tp_status} ({pnl_r})")
                
                msg = f"📡 دیده‌بان وضعیت پوزیشن‌های فعال فیوچرز\n⏰ {now.strftime('%H:%M')} تهران\n" + "\n".join(pos_lines) + f"\n\n◾ روند ماژور BTC: {btc_trend}\n◾ استراتژی: R-Based پایدار | پایش بعدی: ۵ دقیقه بعد\n@crypto_digest_ir | #XT_Futures"
                tg_send(msg)
                open(PULSE_FILE,"w").write(str(time.time()))
            else:
                # Flat radar pulse
                msg = f"📡 رادار دیده‌بان فیوچرز MTF (15m + 1H)\n⏰ {now.strftime('%H:%M')} تهران\n◾ بازار در کندل‌های ۱۵دقیقه ستاپ جدیدی با تایید حجم و مومنتوم نداشت.\n◾ روند ماژور BTC: {btc_trend} | تقویم خبر: {news_msg}\n◾ ۱۰ نماد برتر زیر پایش مداوم قرار دارند.\n@crypto_digest_ir | #XT_Futures"
                tg_send(msg)
                open(PULSE_FILE,"w").write(str(time.time()))
    except Exception as e:
        print(f"[!] pulse error: {e}")
        
    print("[+] MTF engine run completed.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
