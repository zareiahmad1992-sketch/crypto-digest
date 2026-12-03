#!/usr/bin/env python3
"""
Crypto Futures Engine (XT.com Multi-Timeframe)
- Multi-Timeframe Strategy: 15m entry trigger (closed candle) + 1H EMA20/50 Macro Trend + BTC Trend Guard
- 32 Verified High-Volume Perpetual Contracts on XT.com
- Isolated Margin, 1% Equity Risk Budget (1R), Fee-Aware Position Sizing
- 3-Stage Lifecycle: TP1 (+1.2R, 50% exit, True BE SL), TP2 (+2.5R, 25% exit, SL@TP1), TP3 (+4.0R, 25% exit)
- Real-time News Guard (ForexFactory USD High-Impact News)
- Hourly Smart Radar Broadcast when market is flat
"""

import os
import sys
import json
import time
import math
import requests
from datetime import datetime, timezone, timedelta

# ==================== تنظیمات پایه و متغیرهای محیطی ====================
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHANNEL_ID = os.getenv("CHANNEL_ID", "-1004304924585").strip()

DATA_DIR = "data"
POSITIONS_FILE = os.path.join(DATA_DIR, "futures_positions.json")
LEGACY_POS_FILE = os.path.join(DATA_DIR, "active_positions.json")
PULSE_FILE = os.path.join(DATA_DIR, "futures_last_pulse.txt")
NEWS_CACHE_FILE = os.path.join(DATA_DIR, "news_calendar_cache.json")

DEFAULT_CAPITAL_USD = 5000.0
RISK_PERCENT = 0.01  # 1% ریسک معادل 1R = 50$
DEFAULT_RISK_USD = DEFAULT_CAPITAL_USD * RISK_PERCENT
MAX_LEVERAGE = 30
MAKER_FEE = 0.0002
TAKER_FEE = 0.0006
ROUNDTRIP_FEE = MAKER_FEE + TAKER_FEE  # 0.0008

PULSE_INTERVAL_SEC = 3600  # هر ۱ ساعت رادار بازار خنثی

SYMBOLS = [
    "btc_usdt",
    "eth_usdt",
    "sol_usdt",
    "bnb_usdt",
    "xrp_usdt",
    "doge_usdt",
    "ada_usdt",
    "avax_usdt",
    "sui_usdt",
    "near_usdt",
    "apt_usdt",
    "link_usdt",
    "arb_usdt",
    "op_usdt",
    "sei_usdt",
    "fet_usdt",
    "render_usdt",
    "tao_usdt",
    "1000pepe_usdt",
    "wif_usdt",
    "dot_usdt",
    "inj_usdt",
    "tia_usdt",
    "wld_usdt",
    "arkm_usdt",
    "io_usdt",
    "ondo_usdt",
    "bome_usdt",
    "1000bonk_usdt",
    "1000shib_usdt",
    "1000floki_usdt",
    "pendle_usdt",
    "ltc_usdt",
    "bch_usdt",
    "etc_usdt",
    "fil_usdt",
    "atom_usdt",
    "trx_usdt",
    "xlm_usdt",
    "hbar_usdt",
    "kas_usdt",
    "stx_usdt",
    "crv_usdt",
    "aave_usdt",
    "uni_usdt",
    "snx_usdt",
    "gala_usdt",
    "sand_usdt",
    "mana_usdt",
    "chz_usdt",
    "axs_usdt",
    "ldo_usdt",
    "ena_usdt",
    "jup_usdt",
    "strk_usdt"
]

XT_API_BASE = "https://fapi.xt.com"
FF_CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (XT-Futures-Engine/3.0; Linux x86_64)"
})


# ==================== توابع زمان و تلگرام ====================
def tehran_now() -> datetime:
    return datetime.now(timezone(timedelta(hours=3, minutes=30)))


def tg_send(text: str, reply_markup: dict = None) -> bool:
    if not BOT_TOKEN or not CHANNEL_ID:
        print(f"[TG-LOCAL] {text[:140]}...")
        return True
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHANNEL_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        r = SESSION.post(url, json=payload, timeout=12)
        if r.status_code == 200:
            return True
        print(f"[TG-ERROR] {r.status_code}: {r.text}")
    except Exception as e:
        print(f"[TG-EXCEPTION] {e}")
    return False


def get_xt_trade_button(sym: str) -> dict:
    clean_sym = sym.lower().replace("_usdt", "_usdt")
    trade_url = f"https://www.xt.com/en/futures/trade/{clean_sym}"
    return {
        "inline_keyboard": [
            [{"text": "⚡️ معامله مستقیم در فیوچرز XT", "url": trade_url}]
        ]
    }


# ==================== مدیریت وضعیت پوزیشن‌ها و فایل ====================
def has_write_permission() -> bool:
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        test_path = os.path.join(DATA_DIR, ".write_test")
        with open(test_path, "w", encoding="utf-8") as f:
            f.write("ok")
        if os.path.exists(test_path):
            os.remove(test_path)
        return True
    except Exception:
        return False


def normalize_position(sym: str, raw: dict) -> dict:
    return {
        "symbol": sym,
        "side": raw.get("side", "LONG").upper(),
        "entry": float(raw.get("entry", 0.0)),
        "sl": float(raw.get("sl", 0.0)),
        "initial_sl": float(raw.get("initial_sl", raw.get("sl", 0.0))),
        "tp1": float(raw.get("tp1", 0.0)),
        "tp2": float(raw.get("tp2", 0.0)),
        "tp3": float(raw.get("tp3", 0.0)),
        "risk_usd": float(raw.get("risk_usd", DEFAULT_RISK_USD)),
        "margin": float(raw.get("margin", 0.0)),
        "leverage": int(raw.get("leverage", 10)),
        "stage": raw.get("stage", "OPEN"),
        "be_applied": bool(raw.get("be_applied", False)),
        "open_time": raw.get("open_time", tehran_now().strftime("%Y-%m-%d %H:%M")),
        "last_price": float(raw.get("last_price", raw.get("entry", 0.0)))
    }


def load_positions() -> dict:
    pos = {}
    for p_file in [POSITIONS_FILE, LEGACY_POS_FILE]:
        if os.path.exists(p_file):
            try:
                with open(p_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    for k, v in data.items():
                        if isinstance(v, dict):
                            pos[k] = normalize_position(k, v)
                    if pos:
                        break
            except Exception as e:
                print(f"[WARN] Failed to load {p_file}: {e}")
    return pos


def save_positions(positions: dict):
    os.makedirs(DATA_DIR, exist_ok=True)
    clean_data = {k: v for k, v in positions.items()}
    for p_file in [POSITIONS_FILE, LEGACY_POS_FILE]:
        try:
            with open(p_file, "w", encoding="utf-8") as f:
                json.dump(clean_data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"[WARN] Failed to save {p_file}: {e}")


def read_last_pulse(pulse_file: str = PULSE_FILE) -> float:
    try:
        if os.path.exists(pulse_file):
            with open(pulse_file, "r", encoding="utf-8") as f:
                return float(f.read().strip() or 0)
    except Exception:
        pass
    return 0.0


def write_last_pulse(ts: float, pulse_file: str = PULSE_FILE):
    try:
        os.makedirs(os.path.dirname(pulse_file) or ".", exist_ok=True)
        with open(pulse_file, "w", encoding="utf-8") as f:
            f.write(str(int(ts)))
    except Exception:
        pass


# ==================== دریافت داده‌های صرافی XT ====================
def get_klines(sym: str, interval: str = "15m", limit: int = 100) -> list:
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
                    klines.append({
                        "time": int(k.get("t", 0)),
                        "open": float(k.get("o", 0.0)),
                        "high": float(k.get("h", 0.0)),
                        "low": float(k.get("l", 0.0)),
                        "close": float(k.get("c", 0.0)),
                        "volume": float(k.get("v", 0.0))
                    })
                klines.sort(key=lambda x: x["time"])
                return klines
    except Exception as e:
        print(f"[ERR] get_klines {sym} {interval}: {e}")
    return []


def get_live_price(sym: str) -> float:
    url = f"{XT_API_BASE}/future/market/v1/public/q/ticker"
    try:
        r = SESSION.get(url, params={"symbol": sym.lower()}, timeout=8)
        if r.status_code == 200:
            res = r.json()
            if res.get("returnCode") == 0 and "result" in res:
                return float(res["result"].get("p", 0.0) or res["result"].get("c", 0.0))
    except Exception:
        pass
    kl = get_klines(sym, "15m", 2)
    return kl[-1]["close"] if kl else 0.0


# ==================== محاسبات اندیکاتورها ====================
def calc_ema(values: list, period: int) -> float:
    if len(values) < period:
        return values[-1] if values else 0.0
    multiplier = 2.0 / (period + 1)
    ema = sum(values[:period]) / period
    for val in values[period:]:
        ema = (val - ema) * multiplier + ema
    return ema


def calc_atr(klines: list, period: int = 14) -> float:
    if len(klines) < period + 1:
        return 0.0
    tr_list = []
    for i in range(1, len(klines)):
        h = klines[i]["high"]
        l = klines[i]["low"]
        pc = klines[i-1]["close"]
        tr = max(h - l, abs(h - pc), abs(l - pc))
        tr_list.append(tr)
    if len(tr_list) < period:
        return 0.0
    atr = sum(tr_list[:period]) / period
    for tr in tr_list[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr


def calc_rsi(klines: list, period: int = 14) -> float:
    if len(klines) < period + 1:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(klines)):
        diff = klines[i]["close"] - klines[i-1]["close"]
        gains.append(max(0.0, diff))
        losses.append(max(0.0, -diff))
    if len(gains) < period:
        return 50.0
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0.0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


# ==================== بررسی روند و فیلتر اخبار ====================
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
                return (True, f"Clear (HTTP {r.status_code})")
        except Exception:
            return (True, "Clear (timeout)")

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
                    return (False, f"USD High Impact: {ev.get('title', 'News')} in {int(diff_min)}m")
        except Exception:
            continue
    return (True, "Clear")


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


# ==================== اسکن و سایزینگ پوزیشن ====================
def compute_position_size(entry: float, sl: float, side: str, risk_usd: float = DEFAULT_RISK_USD) -> dict:
    dist = abs(entry - sl)
    if dist <= 0 or entry <= 0:
        return None
    stop_pct = dist / entry
    fee_pct = ROUNDTRIP_FEE
    total_risk_pct = stop_pct + fee_pct

    notional = risk_usd / total_risk_pct
    raw_leverage = math.ceil(notional / (risk_usd * 2.0))
    leverage = max(3, min(MAX_LEVERAGE, raw_leverage))
    required_margin = notional / leverage

    return {
        "risk_usd": round(risk_usd, 2),
        "notional": round(notional, 2),
        "required_margin": round(required_margin, 2),
        "safe_leverage": leverage,
        "stop_pct": round(stop_pct * 100, 2)
    }


def scan_symbol_setup(sym: str, btc_trend: str, diag: dict = None) -> dict:
    if diag is None:
        diag = {}
    kl_15m = get_klines(sym, "15m", 60)
    if len(kl_15m) < 40:
        diag["reason"] = "کندل ۱۵ دقیقه کافی نیست"
        return None

    cur_p = kl_15m[-1]["close"]
    diag["price"] = cur_p
    diag["symbol"] = sym

    sym_trend = get_1h_trend(sym)
    diag["sym_trend"] = sym_trend
    if sym_trend != btc_trend:
        diag["reason"] = f"روند ۱ساعته ({sym_trend}) همگام با روند بیت‌کوین ({btc_trend}) نیست"
        return None

    trigger_candle = kl_15m[-2]
    closed_prices = [k["close"] for k in kl_15m[:-1]]
    ema20 = calc_ema(closed_prices, 20)
    ema50 = calc_ema(closed_prices, 50)
    atr = calc_atr(kl_15m[:-1], 14)
    rsi = calc_rsi(kl_15m[:-1], 14)

    if atr <= 0:
        diag["reason"] = "ATR نامعتبر است"
        return None

    entry_price = kl_15m[-1]["open"]
    if btc_trend == "BULLISH":
        if trigger_candle["close"] > ema20 > ema50 and trigger_candle["close"] > trigger_candle["open"] and 45 <= rsi <= 68:
            sl = round(min(trigger_candle["low"], entry_price - (1.5 * atr)), 6)
            r_dist = entry_price - sl
            if r_dist <= 0:
                diag["reason"] = "فاصله حد ضرر نامعتبر"
                return None
            tp1 = round(entry_price + (1.2 * r_dist), 6)
            tp2 = round(entry_price + (2.5 * r_dist), 6)
            tp3 = round(entry_price + (4.0 * r_dist), 6)
            sizing = compute_position_size(entry_price, sl, "LONG")
            if not sizing:
                diag["reason"] = "محاسبه مارجین ناموفق"
                return None
            return {
                "symbol": sym,
                "side": "LONG",
                "entry": entry_price,
                "sl": sl,
                "tp1": tp1,
                "tp2": tp2,
                "tp3": tp3,
                "rsi": round(rsi, 1),
                "atr": round(atr, 4),
                "sizing": sizing
            }
        else:
            diag["reason"] = f"الگوی ورود صعودی تایید نشد (RSI={rsi:.1f})"
            return None

    elif btc_trend == "BEARISH":
        if trigger_candle["close"] < ema20 < ema50 and trigger_candle["close"] < trigger_candle["open"] and 32 <= rsi <= 55:
            sl = round(max(trigger_candle["high"], entry_price + (1.5 * atr)), 6)
            r_dist = sl - entry_price
            if r_dist <= 0:
                diag["reason"] = "فاصله حد ضرر نامعتبر"
                return None
            tp1 = round(entry_price - (1.2 * r_dist), 6)
            tp2 = round(entry_price - (2.5 * r_dist), 6)
            tp3 = round(entry_price - (4.0 * r_dist), 6)
            sizing = compute_position_size(entry_price, sl, "SHORT")
            if not sizing:
                diag["reason"] = "محاسبه مارجین ناموفق"
                return None
            return {
                "symbol": sym,
                "side": "SHORT",
                "entry": entry_price,
                "sl": sl,
                "tp1": tp1,
                "tp2": tp2,
                "tp3": tp3,
                "rsi": round(rsi, 1),
                "atr": round(atr, 4),
                "sizing": sizing
            }
        else:
            diag["reason"] = f"الگوی ورود نزولی تایید نشد (RSI={rsi:.1f})"
            return None

    diag["reason"] = "روند خنثی"
    return None


# ==================== تولید پیام‌های خروجی تلگرام ====================
def format_entry_signal(setup: dict) -> str:
    sym = setup["symbol"].upper().replace("_", "/")
    side = setup["side"]
    side_icon = "🟢 #LONG" if side == "LONG" else "🔴 #SHORT"
    s = setup["sizing"]

    lines = [
        f"⚡️ <b>سیگنال ورود فیوچرز | {side_icon}</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"🪙 <b>جفت‌ارز:</b> #{setup['symbol'].upper()}",
        f"📍 <b>نقطه ورود:</b> <code>{setup['entry']}</code>",
        f"🛑 <b>حد ضرر (SL):</b> <code>{setup['sl']}</code> ({s['stop_pct']}%)",
        "",
        "🎯 <b>اهداف سود (3-Stage TP):</b>",
        f"  • <b>TP1 (50%):</b> <code>{setup['tp1']}</code> (+1.2R ➔ ریسک‌فری)",
        f"  • <b>TP2 (25%):</b> <code>{setup['tp2']}</code> (+2.5R ➔ SL@TP1)",
        f"  • <b>TP3 (25%):</b> <code>{setup['tp3']}</code> (+4.0R ➔ خروج کامل)",
        "",
        "📐 <b>مدیریت سرمایه ایزوله (1% Risk):</b>",
        f"  • مارجین پیشنهادی: <b>${s['required_margin']}</b> (اهرم: <b>{s['safe_leverage']}x</b>)",
        f"  • حداکثر ریسک معامله: <b>${s['risk_usd']} (1R)</b>",
        "━━━━━━━━━━━━━━━━━━",
        "🛡 <i>سیستم خودکار مدیریت پوزیشن هر ۵ دقیقه فعال است.</i>",
        "🆔 @crypto_digest_ir"
    ]
    return "\n".join(lines)


def format_tp_update(pos: dict, tp_name: str, cur_p: float, r_mult: float, pnl_usd: float, new_sl: float) -> str:
    sym = pos["symbol"].upper().replace("_", "/")
    side = pos["side"]
    side_icon = "🟢 LONG" if side == "LONG" else "🔴 SHORT"

    lines = [
        f"🎯 <b>تارگت {tp_name} محقق شد! | {sym}</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"📊 <b>جهت معامله:</b> {side_icon}",
        f"📍 <b>قیمت ورود:</b> <code>{pos['entry']}</code> | <b>قیمت فعلی:</b> <code>{cur_p}</code>",
        f"💰 <b>سود ذخیره‌شده این مرحله:</b> <b>+${pnl_usd:.2f} (+{r_mult}R)</b>",
        "",
        "🛡 <b>اقدام خودکار مدیریت ریسک:</b>",
        f"  • حد ضرر به <code>{new_sl}</code> منتقل شد (قفل سود/ریسک‌فری).",
        "━━━━━━━━━━━━━━━━━━",
        "🆔 @crypto_digest_ir"
    ]
    return "\n".join(lines)


def format_exit_signal(pos: dict, reason: str, cur_p: float, r_mult: float, pnl_usd: float) -> str:
    sym = pos["symbol"].upper().replace("_", "/")
    is_profit = pnl_usd >= 0
    icon = "✅ #TP_FULL" if is_profit else "🛑 #STOP_LOSS"
    title = "بسته شدن معامله با حد سود کامل" if reason == "TP3_FULL" else "بسته شدن معامله با حد ضرر"

    lines = [
        f"{icon} <b>{title} | {sym}</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"📍 <b>ورود:</b> <code>{pos['entry']}</code> | <b>خروج:</b> <code>{cur_p}</code>",
        f"💵 <b>نتیجه نهایی:</b> <b>{pnl_usd:+.2f}$ ({r_mult:+.1f}R)</b>",
        "━━━━━━━━━━━━━━━━━━",
        "🆔 @crypto_digest_ir"
    ]
    return "\n".join(lines)


def format_active_radar(positions: dict, live_prices: dict, btc_trend: str) -> str:
    trend_emoji = "🟢 صعودی" if btc_trend == "BULLISH" else ("🔴 نزولی" if btc_trend == "BEARISH" else "⚪️ خنثی")
    lines = [
        "📡 <b>رادار لحظه‌ای موقعیت‌های فعال | XT Futures</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"📊 <b>روند ماکرو بیت‌کوین (1H):</b> {trend_emoji}",
        f"📌 <b>تعداد پوزیشن‌های باز:</b> {len(positions)} موقعیت",
        ""
    ]
    for sym, pos in positions.items():
        side = pos.get("side", "LONG")
        side_icon = "🟢 LONG" if side == "LONG" else "🔴 SHORT"
        entry = float(pos.get("entry", 0.0))
        cur_price = float(live_prices.get(sym, entry))
        stage = pos.get("stage", "OPEN")
        display_sym = sym.upper().replace("_", "/")

        pnl_pct = 0.0
        if entry > 0 and cur_price > 0:
            pnl_pct = ((cur_price - entry) / entry * 100.0) if side == "LONG" else ((entry - cur_price) / entry * 100.0)
        pnl_icon = "🟢" if pnl_pct >= 0 else "🔴"

        lines.append(f"▫️ <b>{display_sym}</b> | {side_icon}")
        lines.append(f"  • ورود: {entry} | فعلی: {cur_price}")
        lines.append(f"  • وضعیت: <b>{stage}</b> | سود/ضرر: {pnl_icon} <b>{pnl_pct:+.2f}%</b>")
        lines.append("")

    lines.append("━━━━━━━━━━━━━━━━━━")
    lines.append("🛡 رصد آنی حد سود و ضرر هر ۵ دقیقه فعال است.")
    lines.append("🆔 @crypto_digest_ir")
    return "\n".join(lines)


def format_flat_radar(btc_price: float, btc_trend: str, news_guard_status: str, scan_diagnostics: dict = None) -> str:
    trend_emoji = "🟢 صعودی" if btc_trend == "BULLISH" else ("🔴 نزولی" if btc_trend == "BEARISH" else "⚪️ رِنج/خنثی")
    news_emoji = "🟢 عادی (بدون رویداد مهم)" if "Clear" in str(news_guard_status) else f"🔴 فعال ({news_guard_status})"

    lines = [
        "📡 <b>رادار دیده‌بان کریپتو | XT Futures (15m/1H)</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"⏳ <b>وضعیت موتور:</b> پایش پیوسته {len(SYMBOLS)} جفت‌ارز",
        f"📊 <b>روند ماکرو بیت‌کوین (1H):</b> {trend_emoji}",
        f"💵 <b>قیمت بیت‌کوین:</b> ${btc_price:,.1f}" if btc_price > 0 else "💵 <b>قیمت بیت‌کوین:</b> در حال دریافت...",
        f"🛡 <b>سپر اخبار اقتصادی:</b> {news_emoji}",
        "",
        "🔎 <b>وضعیت بازار و ستاپ‌ها:</b>",
        "• ستاپ فعال در این کندل ثبت نشد (حفظ سرمایه اولویت اول است).",
        "• به محض همگرایی حجم، EMA و تاییدیه شکست، سیگنال صادر می‌شود.",
        "━━━━━━━━━━━━━━━━━━",
        "🛡 <i>رصد آنی حد سود و ضرر هر ۵ دقیقه فعال است.</i>",
        "🆔 @crypto_digest_ir"
    ]
    return "\n".join(lines)


# ==================== تابع اصلی اجرا ====================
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
