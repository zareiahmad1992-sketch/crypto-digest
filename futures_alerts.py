#!/usr/bin/env python3
"""
Crypto Futures Engine (XT.com Multi-Timeframe) - v5
- 8 Confirmation Filters
- 3-Stage TP with locked profit
- Trade history with legs
"""

import os, sys, json, time, math, requests
from datetime import datetime, timezone, timedelta
from typing import Optional, Tuple, List, Dict, Any

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHANNEL_ID = os.getenv("CHANNEL_ID", "").strip()
DATA_DIR = "data"
POSITIONS_FILE = os.path.join(DATA_DIR, "futures_positions.json")
LEGACY_POS_FILE = os.path.join(DATA_DIR, "active_positions.json")
PULSE_FILE = os.path.join(DATA_DIR, "futures_last_pulse.txt")
NEWS_CACHE_FILE = os.path.join(DATA_DIR, "news_calendar_cache.json")
HISTORY_FILE = os.path.join(DATA_DIR, "trade_history.json")

DEFAULT_CAPITAL_USD = 5000.0
RISK_PERCENT = 0.01
DEFAULT_RISK_USD = DEFAULT_CAPITAL_USD * RISK_PERCENT
MAX_LEVERAGE = 30
MAKER_FEE = 0.0002
TAKER_FEE = 0.0006
ROUNDTRIP_FEE = MAKER_FEE + TAKER_FEE
PULSE_INTERVAL_SEC = 3600

VOL_MULT = 1.2
RSI_LONG = (52.0, 78.0)
RSI_SHORT = (22.0, 48.0)
MAX_EXT_ATR = 1.0
MAX_SL_ATR = 3.0
MAX_OPEN_POSITIONS = 5
MAX_NEW_PER_RUN = 2
DAILY_LOSS_LIMIT_R = -3.0
COOLDOWN_AFTER_SL_MIN = 180
COOLDOWN_AFTER_OTHER_MIN = 60
MAX_HOLD_HOURS = 48

SYMBOLS = [
    "btc_usdt", "eth_usdt", "sol_usdt", "bnb_usdt", "xrp_usdt",
    "doge_usdt", "ada_usdt", "avax_usdt", "sui_usdt", "near_usdt",
    "apt_usdt", "link_usdt", "arb_usdt", "op_usdt", "sei_usdt",
    "fet_usdt", "render_usdt", "tao_usdt", "1000pepe_usdt", "wif_usdt",
    "dot_usdt", "inj_usdt", "tia_usdt", "wld_usdt", "arkm_usdt",
    "io_usdt", "ondo_usdt", "bome_usdt", "1000bonk_usdt", "1000shib_usdt",
    "1000floki_usdt", "pendle_usdt", "ltc_usdt", "bch_usdt", "etc_usdt",
    "fil_usdt", "atom_usdt", "trx_usdt", "xlm_usdt", "hbar_usdt",
    "kas_usdt", "stx_usdt", "crv_usdt", "aave_usdt", "uni_usdt",
    "snx_usdt", "gala_usdt", "sand_usdt", "mana_usdt", "chz_usdt",
    "axs_usdt", "ldo_usdt", "ena_usdt", "jup_usdt", "strk_usdt"
]

XT_API_BASE = "https://fapi.xt.com"
FF_CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "XT-Futures-Engine/5.0"})
TELEGRAM_DRY_RUN = os.getenv("TELEGRAM_DRY_RUN", "").lower() in ("1", "true", "yes")

def tehran_now():
    return datetime.now(timezone(timedelta(hours=3, minutes=30)))

def tehran_str(ts_ms=None):
    if ts_ms is None:
        return tehran_now().strftime("%Y-%m-%d %H:%M")
    return datetime.fromtimestamp(ts_ms / 1000, timezone(timedelta(hours=3, minutes=30))).strftime("%Y-%m-%d %H:%M")

def safe_float(val, default=0.0):
    try: return float(val)
    except: return default

def safe_int(val, default=0):
    try: return int(val)
    except: return default

def tg_send(text, reply_markup=None):
    if TELEGRAM_DRY_RUN:
        print(f"[TG-DRY] {text[:200]}...")
        return True
    if not BOT_TOKEN or not CHANNEL_ID:
        print(f"[TG-LOCAL] {text[:140]}...")
        return False
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {"chat_id": CHANNEL_ID, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    for attempt in range(3):
        try:
            r = SESSION.post(url, json=payload, timeout=12)
            if r.status_code == 200: return True
            elif r.status_code == 429:
                time.sleep(r.json().get("parameters", {}).get("retry_after", 5))
                continue
            else:
                print(f"[TG-ERROR] {r.status_code}: {r.text[:200]}")
        except Exception as e:
            print(f"[TG-EXCEPTION] {e}")
        time.sleep(2 ** attempt)
    return False

def get_xt_trade_button(sym):
    clean_sym = sym.lower().replace("_usdt", "_usdt")
    return {"inline_keyboard": [[{"text": "⚡️ معامله مستقیم در فیوچرز XT", "url": f"https://www.xt.com/en/futures/trade/{clean_sym}"}]]}

def has_write_permission():
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        test_path = os.path.join(DATA_DIR, ".write_test")
        with open(test_path, "w") as f: f.write("ok")
        if os.path.exists(test_path): os.remove(test_path)
        return True
    except: return False

def load_json(filepath, default):
    try:
        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f: return json.load(f)
    except Exception as e: print(f"[WARN] load {filepath}: {e}")
    return default

def save_json(filepath, data):
    try:
        os.makedirs(os.path.dirname(filepath) or ".", exist_ok=True)
        with open(filepath, "w", encoding="utf-8") as f: json.dump(data, f, indent=2, ensure_ascii=False)
        return True
    except Exception as e: print(f"[WARN] save {filepath}: {e}"); return False

def normalize_position(sym, raw):
    return {
        "symbol": sym, "side": raw.get("side", "LONG").upper(),
        "entry": safe_float(raw.get("entry", 0.0)), "sl": safe_float(raw.get("sl", 0.0)),
        "initial_sl": safe_float(raw.get("initial_sl", raw.get("sl", 0.0))),
        "tp1": safe_float(raw.get("tp1", 0.0)), "tp2": safe_float(raw.get("tp2", 0.0)), "tp3": safe_float(raw.get("tp3", 0.0)),
        "risk_usd": safe_float(raw.get("risk_usd", DEFAULT_RISK_USD)), "margin": safe_float(raw.get("margin", 0.0)),
        "leverage": safe_int(raw.get("leverage", 10)), "notional": safe_float(raw.get("notional", 0.0)),
        "stage": raw.get("stage", "OPEN"), "be_applied": bool(raw.get("be_applied", False)),
        "open_ms": safe_int(raw.get("open_ms", 0)), "open_time": raw.get("open_time", tehran_now().strftime("%Y-%m-%d %H:%M")),
        "last_price": safe_float(raw.get("last_price", raw.get("entry", 0.0))), "last_check_ms": safe_int(raw.get("last_check_ms", 0)),
        "remaining": safe_float(raw.get("remaining", 1.0)), "realized_r": safe_float(raw.get("realized_r", 0.0)),
        "legs": raw.get("legs", []), "features": raw.get("features", {}),
        "closed": bool(raw.get("closed", False)), "close_ms": safe_int(raw.get("close_ms", 0)),
        "exit_reason": raw.get("exit_reason", ""), "exit_price": safe_float(raw.get("exit_price", 0.0)),
    }

def load_positions():
    pos = {}
    for p_file in [POSITIONS_FILE, LEGACY_POS_FILE]:
        data = load_json(p_file, {})
        if isinstance(data, dict) and data:
            for k, v in data.items():
                if isinstance(v, dict): pos[k] = normalize_position(k, v)
            break
    return pos

def save_positions(positions):
    clean = {k: v for k, v in positions.items()}
    return save_json(POSITIONS_FILE, clean) or save_json(LEGACY_POS_FILE, clean)

def append_history(record):
    history = load_json(HISTORY_FILE, [])
    if not isinstance(history, list): history = []
    ids = {h.get("id") for h in history if isinstance(h, dict)}
    if record.get("id") in ids: return True
    history.append(record)
    return save_json(HISTORY_FILE, history)

def read_last_pulse():
    try:
        if os.path.exists(PULSE_FILE):
            with open(PULSE_FILE, "r") as f: return float(f.read().strip() or 0)
    except: pass
    return 0.0

def write_last_pulse(ts):
    try:
        os.makedirs(os.path.dirname(PULSE_FILE) or ".", exist_ok=True)
        with open(PULSE_FILE, "w") as f: f.write(str(int(ts)))
        return True
    except: return False

def get_klines(sym, interval="15m", limit=100):
    url = f"{XT_API_BASE}/future/market/v1/public/q/kline"
    params = {"symbol": sym.lower(), "interval": interval, "limit": limit}
    try:
        r = SESSION.get(url, params=params, timeout=10)
        if r.status_code == 200:
            res = r.json()
            if res.get("returnCode") == 0 and "result" in res:
                items = res["result"]
                klines = []
                for k in items:
                    klines.append({"time": safe_int(k.get("t", 0)), "open": safe_float(k.get("o", 0.0)),
                                   "high": safe_float(k.get("h", 0.0)), "low": safe_float(k.get("l", 0.0)),
                                   "close": safe_float(k.get("c", 0.0)), "volume": safe_float(k.get("v", 0.0))})
                klines.sort(key=lambda x: x["time"])
                return klines
    except Exception as e: print(f"[ERR] get_klines {sym} {interval}: {e}")
    return []

def get_live_price(sym):
    url = f"{XT_API_BASE}/future/market/v1/public/q/ticker"
    try:
        r = SESSION.get(url, params={"symbol": sym.lower()}, timeout=8)
        if r.status_code == 200:
            res = r.json()
            if res.get("returnCode") == 0 and "result" in res:
                return safe_float(res["result"].get("p", 0.0) or res["result"].get("c", 0.0))
    except: pass
    kl = get_klines(sym, "15m", 2)
    return kl[-1]["close"] if kl else 0.0

def calc_ema(values, period):
    if len(values) < period: return values[-1] if values else 0.0
    multiplier = 2.0 / (period + 1)
    ema = sum(values[:period]) / period
    for val in values[period:]: ema = (val - ema) * multiplier + ema
    return ema

def calc_atr(klines, period=14):
    if len(klines) < period + 1: return 0.0
    tr_list = []
    for i in range(1, len(klines)):
        h, l, pc = klines[i]["high"], klines[i]["low"], klines[i-1]["close"]
        tr_list.append(max(h - l, abs(h - pc), abs(l - pc)))
    if len(tr_list) < period: return 0.0
    atr = sum(tr_list[:period]) / period
    for tr in tr_list[period:]: atr = (atr * (period - 1) + tr) / period
    return atr

def calc_rsi(klines, period=14):
    if len(klines) < period + 1: return 50.0
    gains, losses = [], []
    for i in range(1, len(klines)):
        diff = klines[i]["close"] - klines[i-1]["close"]
        gains.append(max(0.0, diff)); losses.append(max(0.0, -diff))
    if len(gains) < period: return 50.0
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0.0: return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))

def closed_only(klines, interval):
    if not klines: return klines
    now_ms = int(time.time() * 1000)
    interval_ms = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000}.get(interval, 900_000)
    return [k for k in klines if k["time"] + interval_ms <= now_ms]

def check_news_guard():
    events = None
    now_ts = time.time()
    cache = load_json(NEWS_CACHE_FILE, {})
    if isinstance(cache, dict) and now_ts - float(cache.get("ts", 0)) < 21600:
        events = cache.get("events", [])
    if events is None:
        try:
            r = SESSION.get(FF_CALENDAR_URL, timeout=10)
            if r.status_code == 200:
                events = r.json()
                save_json(NEWS_CACHE_FILE, {"ts": now_ts, "events": events})
            else:
                return (False, f"Calendar unavailable (HTTP {r.status_code})")
        except Exception:
            return (False, "Calendar unavailable (timeout)")
    now_utc = datetime.now(timezone.utc)
    for ev in events or []:
        try:
            if ev.get("country") == "USD" and ev.get("impact") == "High":
                dt_str = ev.get("date", "")
                ev_dt = datetime.fromisoformat(dt_str)
                if ev_dt.tzinfo is None: ev_dt = ev_dt.replace(tzinfo=timezone.utc)
                diff_min = abs((ev_dt - now_utc).total_seconds()) / 60.0
                if diff_min <= 45.0: return (False, f"USD High Impact: {ev.get('title', 'News')} in {int(diff_min)}m")
        except: continue
    return (True, "Clear")

def get_1h_trend(sym):
    kl = get_klines(sym, "1h", 70)
    if len(kl) < 55: return "UNKNOWN"
    closed = [k["close"] for k in kl[:-1]]
    ema20 = calc_ema(closed, 20)
    ema50 = calc_ema(closed, 50)
    if ema20 > ema50 * 1.0005: return "BULLISH"
    if ema20 < ema50 * 0.9995: return "BEARISH"
    return "NEUTRAL"

def compute_position_size(entry, sl, side, risk_usd=DEFAULT_RISK_USD):
    dist = abs(entry - sl)
    if dist <= 0 or entry <= 0: return None
    stop_pct = dist / entry
    total_risk_pct = stop_pct + ROUNDTRIP_FEE
    notional = risk_usd / total_risk_pct
    raw_leverage = math.ceil(notional / (risk_usd * 2.0))
    leverage = max(3, min(MAX_LEVERAGE, raw_leverage))
    required_margin = notional / leverage
    return {"risk_usd": round(risk_usd, 2), "notional": round(notional, 2),
            "required_margin": round(required_margin, 2), "safe_leverage": leverage,
            "stop_pct": round(stop_pct * 100, 2)}

def advance_position(pos, candles):
    if pos.get("closed"): return True
    side = pos.get("side", "LONG")
    entry = pos.get("entry", 0.0)
    sl = pos.get("sl", 0.0)
    tp1, tp2, tp3 = pos.get("tp1", 0.0), pos.get("tp2", 0.0), pos.get("tp3", 0.0)
    stage = pos.get("stage", "OPEN")
    remaining = pos.get("remaining", 1.0)
    risk_usd = pos.get("risk_usd", DEFAULT_RISK_USD)
    for candle in candles:
        high, low = candle["high"], candle["low"]
        hit_sl = (low <= sl) if side == "LONG" else (high >= sl)
        if hit_sl:
            exit_price = sl
            if stage == "OPEN":
                r_mult = -1.0; pnl_usd = -risk_usd * remaining
            elif stage == "TP1_HIT":
                r_mult = 0.6; pnl_usd = risk_usd * 0.6 * (1.0 - remaining)
            elif stage == "TP2_HIT":
                r_mult = 1.5; pnl_usd = risk_usd * 1.5 * (1.0 - remaining)
            else:
                r_mult = 0.0; pnl_usd = 0.0
            pos["closed"] = True
            pos["exit_reason"] = "SL"
            pos["exit_price"] = exit_price
            pos["close_ms"] = candle["time"]
            pos["legs"].append({"type": "SL", "price": exit_price, "r": r_mult, "pnl_usd": pnl_usd, "time": candle["time"]})
            pos["realized_r"] = pos.get("realized_r", 0.0) + r_mult * remaining
            return True
        if stage == "OPEN":
            hit_tp1 = (high >= tp1) if side == "LONG" else (low <= tp1)
            if hit_tp1:
                exit_price = tp1; r_mult = 1.2; pnl_usd = risk_usd * 0.5 * 1.2
                pos["stage"] = "TP1_HIT"; pos["be_applied"] = True
                pos["sl"] = entry * 1.0015 if side == "LONG" else entry * 0.9985
                pos["remaining"] = 0.5
                pos["legs"].append({"type": "TP1", "price": exit_price, "r": r_mult, "pnl_usd": pnl_usd, "time": candle["time"]})
                pos["realized_r"] = pos.get("realized_r", 0.0) + 1.2 * 0.5
                sl = pos["sl"]; stage = "TP1_HIT"; remaining = 0.5
                continue
        if stage == "TP1_HIT":
            hit_tp2 = (high >= tp2) if side == "LONG" else (low <= tp2)
            if hit_tp2:
                exit_price = tp2; r_mult = 2.5; pnl_usd = risk_usd * 0.25 * 2.5
                pos["stage"] = "TP2_HIT"; pos["sl"] = tp1; pos["remaining"] = 0.25
                pos["legs"].append({"type": "TP2", "price": exit_price, "r": r_mult, "pnl_usd": pnl_usd, "time": candle["time"]})
                pos["realized_r"] = pos.get("realized_r", 0.0) + 2.5 * 0.25
                sl = pos["sl"]; stage = "TP2_HIT"; remaining = 0.25
                continue
        if stage == "TP2_HIT":
            hit_tp3 = (high >= tp3) if side == "LONG" else (low <= tp3)
            if hit_tp3:
                exit_price = tp3; r_mult = 4.0; pnl_usd = risk_usd * 0.25 * 4.0
                pos["closed"] = True; pos["exit_reason"] = "TP3"; pos["exit_price"] = exit_price; pos["close_ms"] = candle["time"]
                pos["legs"].append({"type": "TP3", "price": exit_price, "r": r_mult, "pnl_usd": pnl_usd, "time": candle["time"]})
                pos["realized_r"] = pos.get("realized_r", 0.0) + 4.0 * 0.25
                return True
    return False

def force_close(pos, price, reason, ts_ms):
    pos["closed"] = True; pos["exit_reason"] = reason; pos["exit_price"] = price; pos["close_ms"] = ts_ms
    pos["legs"].append({"type": reason, "price": price, "r": 0.0, "pnl_usd": 0.0, "time": ts_ms})

def build_trade_record(pos):
    total_r = sum(leg.get("r", 0.0) for leg in pos.get("legs", []))
    total_pnl = sum(leg.get("pnl_usd", 0.0) for leg in pos.get("legs", []))
    return {"id": pos.get("id", f"T{pos.get('open_ms', 0)}"), "symbol": pos.get("symbol", ""),
            "side": pos.get("side", ""), "entry": pos.get("entry", 0.0), "exit_price": pos.get("exit_price", 0.0),
            "open_ms": pos.get("open_ms", 0), "close_ms": pos.get("close_ms", 0),
            "exit_reason": pos.get("exit_reason", ""), "r_net": round(total_r, 4), "pnl_usd": round(total_pnl, 2),
            "legs": pos.get("legs", []), "features": pos.get("features", {}), "open_time": pos.get("open_time", ""),
            "duration_hours": round((pos.get("close_ms", 0) - pos.get("open_ms", 0)) / 3_600_000, 2) if pos.get("close_ms") else 0}

def evaluate_setup(sym, kl_15m, direction, price_fn, trend_fn, now_ms):
    if len(kl_15m) < 50: return None, "کندل ۱۵ دقیقه کافی نیست"
    trigger = kl_15m[-1]
    closes = [k["close"] for k in kl_15m[:-1]]
    vols = [k["volume"] for k in kl_15m[:-1]]
    ema20 = calc_ema(closes, 20); ema50 = calc_ema(closes, 50)
    atr = calc_atr(kl_15m[:-1], 14); rsi = calc_rsi(kl_15m[:-1], 14)
    if atr <= 0: return None, "ATR نامعتبر"
    entry = price_fn()
    if entry <= 0: return None, "قیمت نامعتبر"
    avg_vol = sum(vols[-20:]) / 20 if len(vols) >= 20 else 1.0
    vol_ratio = trigger["volume"] / avg_vol if avg_vol > 0 else 0.0
    if vol_ratio < VOL_MULT: return None, f"حجم کم ({vol_ratio:.2f}× < {VOL_MULT}×)"
    if direction == "BULLISH":
        if not (RSI_LONG[0] <= rsi <= RSI_LONG[1]): return None, f"RSI {rsi:.1f} خارج از بازه لانگ"
    else:
        if not (RSI_SHORT[0] <= rsi <= RSI_SHORT[1]): return None, f"RSI {rsi:.1f} خارج از بازه شورت"
    ext_atr = abs(trigger["close"] - ema20) / atr
    if ext_atr > MAX_EXT_ATR: return None, f"فاصله از EMA20 ({ext_atr:.2f} ATR > {MAX_EXT_ATR})"
    if direction == "BULLISH":
        if not (trigger["close"] > ema20 > ema50 and trigger["close"] > trigger["open"]): return None, "الگوی صعودی تایید نشد"
        sl = round(min(trigger["low"], entry - 1.5 * atr), 6)
        if entry - sl > MAX_SL_ATR * atr: return None, "SL خیلی دور"
        r_dist = entry - sl
        if r_dist <= 0: return None, "فاصله SL نامعتبر"
        tp1 = round(entry + 1.2 * r_dist, 6); tp2 = round(entry + 2.5 * r_dist, 6); tp3 = round(entry + 4.0 * r_dist, 6)
    else:
        if not (trigger["close"] < ema20 < ema50 and trigger["close"] < trigger["open"]): return None, "الگوی نزولی تایید نشد"
        sl = round(max(trigger["high"], entry + 1.5 * atr), 6)
        if sl - entry > MAX_SL_ATR * atr: return None, "SL خیلی دور"
        r_dist = sl - entry
        if r_dist <= 0: return None, "فاصله SL نامعتبر"
        tp1 = round(entry - 1.2 * r_dist, 6); tp2 = round(entry - 2.5 * r_dist, 6); tp3 = round(entry - 4.0 * r_dist, 6)
    sizing = compute_position_size(entry, sl, direction)
    if not sizing: return None, "محاسبه مارجین ناموفق"
    return {"symbol": sym, "side": "LONG" if direction == "BULLISH" else "SHORT", "entry": entry, "sl": sl,
            "tp1": tp1, "tp2": tp2, "tp3": tp3, "rsi": round(rsi, 1), "atr": round(atr, 4),
            "vol_ratio": round(vol_ratio, 2), "ext_atr": round(ext_atr, 2), "sizing": sizing,
            "trigger_time": trigger["time"], "features": {"rsi": rsi, "vol_ratio": vol_ratio, "ext_atr": ext_atr, "atr": atr}}, ""

def trend_from_closed_1h(kl_1h):
    if len(kl_1h) < 55: return "UNKNOWN"
    closes = [k["close"] for k in kl_1h[-55:]]
    ema20 = calc_ema(closes, 20); ema50 = calc_ema(closes, 50)
    if ema20 > ema50 * 1.0005: return "BULLISH"
    if ema20 < ema50 * 0.9995: return "BEARISH"
    return "NEUTRAL"

def fmt_price(p):
    if p >= 1000: return f"{p:,.2f}"
    elif p >= 1: return f"{p:.4f}"
    else: return f"{p:.6f}"

def format_entry_signal(setup):
    sym = setup["symbol"].upper().replace("_", "/")
    side = setup["side"]
    side_icon = "🟢 #LONG" if side == "LONG" else "🔴 #SHORT"
    s = setup["sizing"]
    lines = [
        f"⚡️ <b>سیگنال ورود فیوچرز | {side_icon}</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"🪙 <b>جفت‌ارز:</b> #{setup['symbol'].upper()}",
        f"📍 <b>نقطه ورود:</b> <code>{fmt_price(setup['entry'])}</code>",
        f"🛑 <b>حد ضرر (SL):</b> <code>{fmt_price(setup['sl'])}</code> ({s['stop_pct']}%)",
        "",
        "🎯 <b>اهداف سود (3-Stage TP):</b>",
        f"  • <b>TP1 (50%):</b> <code>{fmt_price(setup['tp1'])}</code> (+1.2R ➔ ریسک‌فری)",
        f"  • <b>TP2 (25%):</b> <code>{fmt_price(setup['tp2'])}</code> (+2.5R ➔ SL@TP1)",
        f"  • <b>TP3 (25%):</b> <code>{fmt_price(setup['tp3'])}</code> (+4.0R ➔ خروج کامل)",
        "",
        "📐 <b>مدیریت سرمایه ایزوله (1% Risk):</b>",
        f"  • مارجین پیشنهادی: <b>${s['required_margin']}</b> (اهرم: <b>{s['safe_leverage']}x</b>)",
        f"  • حداکثر ریسک معامله: <b>${s['risk_usd']} (1R)</b>",
        "━━━━━━━━━━━━━━━━━━",
        "🛡 <i>سیستم خودکار مدیریت پوزیشن هر ۵ دقیقه فعال است.</i>",
        "🆔 @crypto_digest_ir"
    ]
    return "\n".join(lines)

def format_tp_update(pos, tp_name, cur_p, r_mult, pnl_usd, new_sl):
    sym = pos["symbol"].upper().replace("_", "/")
    side = pos["side"]
    side_icon = "🟢 LONG" if side == "LONG" else "🔴 SHORT"
    lines = [
        f"🎯 <b>تارگت {tp_name} محقق شد! | {sym}</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"📊 <b>جهت معامله:</b> {side_icon}",
        f"📍 <b>قیمت ورود:</b> <code>{fmt_price(pos['entry'])}</code> | <b>قیمت فعلی:</b> <code>{fmt_price(cur_p)}</code>",
        f"💰 <b>سود ذخیره‌شده این مرحله:</b> <b>+${pnl_usd:.2f} (+{r_mult}R)</b>",
        "",
        "🛡 <b>اقدام خودکار مدیریت ریسک:</b>",
        f"  • حد ضرر به <code>{fmt_price(new_sl)}</code> منتقل شد.",
        "━━━━━━━━━━━━━━━━━━",
        "🆔 @crypto_digest_ir"
    ]
    return "\n".join(lines)

def format_exit_signal(pos, reason, cur_p, r_mult, pnl_usd):
    sym = pos["symbol"].upper().replace("_", "/")
    is_profit = pnl_usd >= 0
    icon = "✅ #TP_FULL" if is_profit else "🛑 #STOP_LOSS"
    title = "بسته شدن معامله با حد سود کامل" if reason == "TP3" else "بسته شدن معامله با حد ضرر"
    lines = [
        f"{icon} <b>{title} | {sym}</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"📊 <b>جهت:</b> {'🟢 LONG' if pos.get('side') == 'LONG' else '🔴 SHORT'}",
        f"📍 <b>ورود:</b> <code>{fmt_price(pos['entry'])}</code> | <b>خروج:</b> <code>{fmt_price(cur_p)}</code>",
        f"💵 <b>نتیجه نهایی:</b> <b>{pnl_usd:+.2f}$ ({r_mult:+.1f}R)</b>",
        "━━━━━━━━━━━━━━━━━━",
        "🆔 @crypto_digest_ir"
    ]
    return "\n".join(lines)

def format_active_radar(positions, live_prices, btc_trend):
    trend_emoji = "🟢 صعودی" if btc_trend == "BULLISH" else ("🔴 نزولی" if btc_trend == "BEARISH" else "⚪️ خنثی")
    lines = [
        "📡 <b>رادار لحظه‌ای موقعیت‌های فعال | XT Futures</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"📊 <b>روند ماکرو بیت‌کوین (1H):</b> {trend_emoji}",
        f"📌 <b>تعداد پوزیشن‌های باز:</b> {len(positions)} موقعیت",
        ""
    ]
    for sym, pos
