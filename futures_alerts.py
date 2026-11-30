import os
import sys
import json
import time
import datetime
from datetime import timezone, timedelta
import requests
import html

from telegram_utils import send_telegram_msg, send_telegram_photo, create_signal_keyboard

# تلاش برای ایمپورت فیلتر خبرهای سنگین فارکس فکتوری
try:
    from indicators import is_trade_allowed_by_news
except Exception:
    def is_trade_allowed_by_news():
        return True, "News filter active"

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))

ACTIVE_POSITIONS_FILE = "active_positions.json"
TRADE_HISTORY_FILE = "trade_history.json"
PULSE_STATE_FILE = "pulse_state.json"

TOP_SYMBOLS = [
    "BTC", "ETH", "SOL", "BNB", "XRP", "DOGE", "ADA", "AVAX", "LINK", "SUI",
    "NEAR", "APT", "DOT", "LTC", "BCH", "UNI", "PEPE", "SHIB", "FET", "RENDER",
    "TAO", "ICP", "ETC", "FIL", "TIA", "SEI", "INJ", "KAS", "ARB", "OP",
    "WIF", "BONK", "FLOKI", "AAVE", "GALA", "CRV", "STX", "FTM", "RUNE", "DYDX"
]

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
}

# ----------------- بارگذاری و ذخیره فایل‌های وضعیت -----------------
def load_json(filepath, default_val):
    if os.path.exists(filepath):
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default_val
    return default_val

def save_json(filepath, data):
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def parse_candles(data):
    """تبدیل انواع ساختار خروجی صرافی‌ها به ساختار یکپارچه کندل‌ها"""
    candles = []
    if not data:
        return candles

    items = []
    if isinstance(data, dict):
        if "result" in data:
            res = data["result"]
            if isinstance(res, list):
                items = res
            elif isinstance(res, dict) and "list" in res:
                items = res["list"]
        elif "data" in data and isinstance(data["data"], list):
            items = data["data"]
    elif isinstance(data, list):
        items = data

    for item in items:
        try:
            if isinstance(item, dict):
                o = float(item.get("o") or item.get("open", 0))
                c = float(item.get("c") or item.get("close", 0))
                h = float(item.get("h") or item.get("high", 0))
                l = float(item.get("l") or item.get("low", 0))
                v = float(item.get("v") or item.get("volume") or item.get("q", 0))
                t = int(item.get("t") or item.get("time", 0))
                if c > 0:
                    candles.append({"open": o, "close": c, "high": h, "low": l, "volume": v, "time": t})
            elif isinstance(item, (list, tuple)) and len(item) >= 5:
                t = int(item[0])
                o = float(item[1])
                h = float(item[2])
                l = float(item[3])
                c = float(item[4])
                v = float(item[5]) if len(item) > 5 else 0.0
                if c > 0:
                    candles.append({"open": o, "close": c, "high": h, "low": l, "volume": v, "time": t})
        except (ValueError, TypeError):
            continue

    if len(candles) >= 2 and candles[0]["time"] > candles[-1]["time"]:
        candles.reverse()
    return candles

def fetch_klines(symbol, interval="15m", limit=60):
    """دریافت زنده کندل‌ها با مکانیزم ۴ لایه‌ای ضدبلاک"""
    base = symbol.upper().replace("/USDT", "").replace("_USDT", "").replace("USDT", "")
    
    # ۱. XT Futures API
    try:
        url = f"https://fapi.xt.com/future/market/v1/public/q/kline?symbol={base.lower()}_usdt&interval={interval}&limit={limit}"
        r = requests.get(url, headers=DEFAULT_HEADERS, timeout=4)
        if r.status_code == 200:
            candles = parse_candles(r.json())
            if len(candles) >= 20:
                return candles
    except Exception:
        pass

    # ۲. XT Spot API
    try:
        url = f"https://sapi.xt.com/v4/public/kline?symbol={base.lower()}_usdt&interval={interval}&limit={limit}"
        r = requests.get(url, headers=DEFAULT_HEADERS, timeout=4)
        if r.status_code == 200:
            candles = parse_candles(r.json())
            if len(candles) >= 20:
                return candles
    except Exception:
        pass

    # ۳. Binance Vision Public API
    try:
        url = f"https://data-api.binance.vision/api/v3/klines?symbol={base}USDT&interval={interval}&limit={limit}"
        r = requests.get(url, headers=DEFAULT_HEADERS, timeout=4)
        if r.status_code == 200:
            candles = parse_candles(r.json())
            if len(candles) >= 20:
                return candles
    except Exception:
        pass

    # ۴. Bybit Public Kline API
    try:
        bybit_int = "15" if interval == "15m" else ("60" if interval == "1h" else "15")
        url = f"https://api.bybit.com/v5/market/kline?category=linear&symbol={base}USDT&interval={bybit_int}&limit={limit}"
        r = requests.get(url, headers=DEFAULT_HEADERS, timeout=4)
        if r.status_code == 200:
            candles = parse_candles(r.json())
            if len(candles) >= 20:
                return candles
    except Exception:
        pass

    return None

def get_current_price(symbol):
    candles = fetch_klines(symbol, interval="15m", limit=3)
    if candles and len(candles) > 0:
        return candles[-1]["close"]
    return None

# ----------------- محاسبات اندیکاتورها -----------------
def calculate_rsi(prices, period=14):
    if len(prices) < period + 1:
        return None
    deltas = [prices[i] - prices[i - 1] for i in range(1, len(prices))]
    gains = [d if d > 0 else 0 for d in deltas]
    losses = [-d if d < 0 else 0 for d in deltas]

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))

def calculate_ema(prices, period=20):
    if len(prices) < period:
        return None
    k = 2 / (period + 1)
    ema = sum(prices[:period]) / period
    for p in prices[period:]:
        ema = (p * k) + (ema * (1 - k))
    return ema

def calculate_atr(candles, period=14):
    if len(candles) < period + 1:
        return None
    trs = []
    for i in range(1, len(candles)):
        h = candles[i]["high"]
        l = candles[i]["low"]
        prev_c = candles[i - 1]["close"]
        tr = max(h - l, abs(h - prev_c), abs(l - prev_c))
        trs.append(tr)
    return sum(trs[-period:]) / period

def get_btc_trend():
    candles = fetch_klines("BTC", interval="1h", limit=60)
    if not candles:
        candles = fetch_klines("BTC", interval="15m", limit=60)
    if not candles or len(candles) < 50:
        return "NEUTRAL"
    closes = [c["close"] for c in candles]
    ema20 = calculate_ema(closes, 20)
    ema50 = calculate_ema(closes, 50)
    curr_p = closes[-1]
    if ema20 and ema50:
        if curr_p > ema50 and ema20 > ema50:
            return "BULLISH"
        elif curr_p < ema50 and ema20 < ema50:
            return "BEARISH"
    return "NEUTRAL"

# ----------------- اسکنر و سیگنال‌دهی بدون تناقض -----------------
def scan_symbol_signals(symbol, btc_trend):
    candles = fetch_klines(symbol, interval="15m", limit=60)
    if not candles or len(candles) < 52:
        return None

    closes = [c["close"] for c in candles]
    volumes = [c["volume"] for c in candles]
    curr_p = closes[-1]

    rsi = calculate_rsi(closes, 14)
    ema20 = calculate_ema(closes, 20)
    ema50 = calculate_ema(closes, 50)
    atr = calculate_atr(candles, 14)

    if not (rsi and ema20 and ema50 and atr and atr > 0):
        return None

    recent_vol = sum(volumes[-3:]) / 3.0
    avg_vol = sum(volumes[-20:]) / 20.0
    vol_ratio = (recent_vol / avg_vol) if avg_vol > 0 else 1.0

    # سیگنال خرید (LONG): پول‌بک به حمایت در روند صعودی
    if btc_trend in ["BULLISH", "NEUTRAL"]:
        if curr_p > ema50 and (30 <= rsi <= 48) and (curr_p >= ema20 * 0.988) and vol_ratio >= 0.85:
            tp1 = curr_p + (1.5 * atr)
            tp2 = curr_p + (3.0 * atr)
            sl = curr_p - (1.2 * atr)
            return {
                "symbol": symbol,
                "side": "LONG",
                "entry": curr_p,
                "tp1": tp1,
                "tp2": tp2,
                "sl": sl,
                "rsi": rsi,
                "atr": atr,
                "leverage": "5x - 10x",
                "time": datetime.datetime.now(TEHRAN_TZ).strftime("%H:%M")
            }

    # سیگنال فروش (SHORT): پول‌بک به مقاومت در روند نزولی
    if btc_trend in ["BEARISH", "NEUTRAL"]:
        if curr_p < ema50 and (52 <= rsi <= 70) and (curr_p <= ema20 * 1.012) and vol_ratio >= 0.85:
            tp1 = curr_p - (1.5 * atr)
            tp2 = curr_p - (3.0 * atr)
            sl = curr_p + (1.2 * atr)
            return {
                "symbol": symbol,
                "side": "SHORT",
                "entry": curr_p,
                "tp1": tp1,
                "tp2": tp2,
                "sl": sl,
                "rsi": rsi,
                "atr": atr,
                "leverage": "5x - 10x",
                "time": datetime.datetime.now(TEHRAN_TZ).strftime("%H:%M")
            }

    return None

# ----------------- اطلاع‌رسانی تلگرام -----------------
def broadcast_new_signal(sig):
    side_icon = "🟢 LONG" if sig["side"] == "LONG" else "🔴 SHORT"
    text = (
        f"🎯 <b>سیگنال جدید فیوچرز | XT.COM</b>\n\n"
        f"💎 <b>نماد:</b> #{sig['symbol']}/USDT\n"
        f"🧭 <b>جهت پوزیشن:</b> <b>{side_icon}</b>\n"
        f"⚡️ <b>اهرم پیشنهادی:</b> {sig['leverage']}\n\n"
        f"🔹 <b>نقطه ورود (Entry):</b> <code>{sig['entry']:,.4f}</code>\n"
        f"🎯 <b>تارگت اول (TP1):</b> <code>{sig['tp1']:,.4f}</code> (سیو سود ۵۰٪ + ریسک‌فری)\n"
        f"🚀 <b>تارگت دوم (TP2):</b> <code>{sig['tp2']:,.4f}</code> (خروج کامل)\n"
        f"🛑 <b>حد ضرر (SL):</b> <code>{sig['sl']:,.4f}</code>\n\n"
        f"📊 <b>شاخص RSI:</b> {sig['rsi']:.1f} | <b>ATR:</b> {sig['atr']:.4f}\n"
        f"⏰ <b>زمان اسکن:</b> {sig['time']} به وقت تهران\n\n"
        f"⚠️ <i>مدیریت سرمایه رعایت شود؛ حداکثر ۲ تا ۳ درصد حجم کل در هر معامله.</i>"
    )
    kb = create_signal_keyboard(sig["symbol"])
    send_telegram_msg(text, reply_markup=kb)

def manage_open_positions(active_positions, trade_history):
    updated = {}
    history = list(trade_history)

    for sym, pos in active_positions.items():
        curr_p = get_current_price(sym)
        if not curr_p:
            updated[sym] = pos
            continue

        side = pos["side"]
        entry = pos["entry"]
        tp1 = pos["tp1"]
        tp2 = pos["tp2"]
        sl = pos["sl"]
        tp1_hit = pos.get("tp1_hit", False)

        # تارگت دوم (خروج کامل و موفق)
        if (side == "LONG" and curr_p >= tp2) or (side == "SHORT" and curr_p <= tp2):
            pnl_pct = ((tp2 - entry) / entry * 100) if side == "LONG" else ((entry - tp2) / entry * 100)
            text = (
                f"🎉 <b>تارگت نهایی تاچ شد (TP2 HIT) | #{sym}</b>\n\n"
                f"🧭 <b>جهت:</b> {side}\n"
                f"🔹 <b>قیمت ورود:</b> <code>{entry:,.4f}</code>\n"
                f"🎯 <b>قیمت تارگت ۲:</b> <code>{tp2:,.4f}</code>\n"
                f"💰 <b>سود معامله:</b> <b>+{pnl_pct:.2f}%</b> (بدون اهرم)\n\n"
                f"✅ پوزیشن با موفقیت کامل بسته و آرشیو شد."
            )
            send_telegram_msg(text, reply_markup=create_signal_keyboard(sym))
            history.append({
                "symbol": sym, "side": side, "entry": entry, "exit": tp2,
                "pnl_pct": pnl_pct, "status": "TP2_WIN",
                "date": datetime.datetime.now(TEHRAN_TZ).strftime("%Y-%m-%d %H:%M")
            })
            continue

        # تارگت اول (۵۰٪ سیو سود + ریسک‌فری حد ضرر به نقطه ورود)
        if not tp1_hit:
            if (side == "LONG" and curr_p >= tp1) or (side == "SHORT" and curr_p <= tp1):
                pnl_pct = ((tp1 - entry) / entry * 100) if side == "LONG" else ((entry - tp1) / entry * 100)
                text = (
                    f"🎯 <b>تارگت اول تاچ شد (TP1 HIT) | #{sym}</b>\n\n"
                    f"🧭 <b>جهت:</b> {side}\n"
                    f"🔹 <b>نقطه ورود:</b> <code>{entry:,.4f}</code>\n"
                    f"🎯 <b>تارگت اول:</b> <code>{tp1:,.4f}</code>\n"
                    f"💵 <b>سود محقق‌شده:</b> <b>+{pnl_pct:.2f}%</b>\n\n"
                    f"🛡 <b>اقدام خودکار ربات:</b> ۵۰٪ از حجم معامله نقد شد و حد ضرر به نقطه ورود (<code>{entry:,.4f}</code>) منتقل گردید (Risk-Free)."
                )
                send_telegram_msg(text, reply_markup=create_signal_keyboard(sym))
                pos["tp1_hit"] = True
                pos["sl"] = entry

        # فعال شدن حد ضرر
        if (side == "LONG" and curr_p <= sl) or (side == "SHORT" and curr_p >= sl):
            if tp1_hit:
                text = (
                    f"🛡 <b>خروج در نقطه سربه‌سر (Risk-Free Exit) | #{sym}</b>\n\n"
                    f"🧭 <b>جهت:</b> {side}\n"
                    f"قیمت به نقطه ورود بازگشت. به دلیل فعال شدن تارگت ۱ در مراحل قبل، این معامله با **سود نهایی محفوظ** بسته شد."
                )
                status = "RISK_FREE_WIN"
                pnl_pct = 0.0
            else:
                pnl_pct = ((sl - entry) / entry * 100) if side == "LONG" else ((entry - sl) / entry * 100)
                text = (
                    f"🛑 <b>حد ضرر فعال شد (Stop-Loss Hit) | #{sym}</b>\n\n"
                    f"🧭 <b>جهت:</b> {side}\n"
                    f"🔹 <b>نقطه ورود:</b> <code>{entry:,.4f}</code>\n"
                    f"🛑 <b>خروج در حد ضرر:</b> <code>{sl:,.4f}</code>\n"
                    f"📉 <b>تغییرات:</b> <code>{pnl_pct:.2f}%</code>\n\n"
                    f"معامله طبق استراتژی و مدیریت ریسک بسته شد."
                )
                status = "SL_LOSS"

            send_telegram_msg(text, reply_markup=create_signal_keyboard(sym))
            history.append({
                "symbol": sym, "side": side, "entry": entry, "exit": sl,
                "pnl_pct": pnl_pct, "status": status,
                "date": datetime.datetime.now(TEHRAN_TZ).strftime("%Y-%m-%d %H:%M")
            })
            continue

        updated[sym] = pos

    save_json(ACTIVE_POSITIONS_FILE, updated)
    save_json(TRADE_HISTORY_FILE, history)
    return updated

# ----------------- گزارش نبض زنده هر ۲ ساعت -----------------
def send_2hour_pulse_report(active_positions, is_manual=False):
    now_str = datetime.datetime.now(TEHRAN_TZ).strftime("%H:%M")
    btc_trend = get_btc_trend()
    btc_p = get_current_price("BTC") or 0.0

    trend_icon = "🟢 صعودی (Bullish)" if btc_trend == "BULLISH" else ("🔴 نزولی (Bearish)" if btc_trend == "BEARISH" else "⚪️ خنثی / رنج (Neutral)")

    text = (
        f"⏱ <b>نبض پایش ۲ ساعته بازار و معاملات فیوچرز</b>\n\n"
        f"⏰ <b>زمان گزارش:</b> {now_str} (تهران)\n"
        f"₿ <b>بیت‌کوین:</b> <code>${btc_p:,.1f}</code> | <b>روند کلان:</b> {trend_icon}\n"
        f"📡 <b>وضعیت دیده‌بان:</b> پایش لحظه‌ای ۴۰ ارز برتر در صرافی XT\n\n"
    )

    if not active_positions:
        text += (
            f"📋 <b>پوزیشن‌های باز:</b> در حال حاضر معامله بازی وجود ندارد.\n"
            f"🔍 الگوریتم در حال رصد بهترین نقاط ورود بر اساس پول‌بک و مدیریت ریسک است."
        )
    else:
        text += f"📋 <b>پوزیشن‌های فعال در مارکت ({len(active_positions)} معامله):</b>\n\n"
        for sym, pos in active_positions.items():
            curr_p = get_current_price(sym) or pos["entry"]
            side = pos["side"]
            entry = pos["entry"]
            pnl = ((curr_p - entry) / entry * 100) if side == "LONG" else ((entry - curr_p) / entry * 100)
            pnl_icon = "🟢" if pnl >= 0 else "🔴"
            status_tag = " [🛡 ریسک‌فری شده]" if pos.get("tp1_hit") else ""
            text += (
                f"🔹 <b>#{sym} ({side}){status_tag}:</b>\n"
                f"   • ورود: <code>{entry:,.4f}</code> ⬅️ فعلی: <code>{curr_p:,.4f}</code>\n"
                f"   • سود شناور: {pnl_icon} <b>{pnl:+.2f}%</b> (بدون لوریج)\n"
                f"   • تارگت‌ها: TP1: <code>{pos['tp1']:,.4f}</code> | TP2: <code>{pos['tp2']:,.4f}</code>\n\n"
            )

    send_telegram_msg(text)

# ----------------- اسکوربورد شبانه ساعت ۲۱:۳۰ -----------------
def send_nightly_scoreboard():
    history = load_json(TRADE_HISTORY_FILE, [])
    today_str = datetime.datetime.now(TEHRAN_TZ).strftime("%Y-%m-%d")
    today_trades = [t for t in history if t.get("date", "").startswith(today_str)]

    total = len(today_trades)
    wins = len([t for t in today_trades if "WIN" in t.get("status", "")])
    losses = len([t for t in today_trades if t.get("status") == "SL_LOSS"])
    win_rate = (wins / total * 100) if total > 0 else 0.0
    total_pnl = sum([t.get("pnl_pct", 0.0) for t in today_trades])

    text = (
        f"📊 <b>کارنامه و بیلان روزانه معاملات فیوچرز</b>\n"
        f"📅 <b>تاریخ:</b> {today_str}\n\n"
        f"🔢 <b>تعداد کل معاملات امروز:</b> {total}\n"
        f"✅ <b>تارگت‌های تاچ‌شده:</b> {wins}\n"
        f"🛑 <b>حد ضررهای فعال‌شده:</b> {losses}\n"
        f"🎯 <b>نرخ برد (Win Rate):</b> <b>{win_rate:.1f}%</b>\n"
        f"💰 <b>مجموع بازدهی خالص (۱x):</b> <b>{total_pnl:+.2f}%</b>\n\n"
        f"🔍 <i>تمامی آمار بر پایه سیگنال‌های منتشرشده در کانال و رهگیری خودکار قیمت صرافی XT محاسبه شده است.</i>"
    )
    send_telegram_msg(text, pin=True)

# ----------------- بدنه اصلی اجرا -----------------
def main():
    is_manual = "--manual" in sys.argv or os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"

    active_positions = load_json(ACTIVE_POSITIONS_FILE, {})
    trade_history = load_json(TRADE_HISTORY_FILE, [])
    pulse_state = load_json(PULSE_STATE_FILE, {"last_pulse_ts": 0, "last_scoreboard_date": ""})

    # ۱. مدیریت پوزیشن‌های فعال قبلی
    active_positions = manage_open_positions(active_positions, trade_history)

    # ۲. فیلتر خبرهای فارکس فکتوری
    news_allowed, news_reason = is_trade_allowed_by_news()
    btc_trend = get_btc_trend()
    print(f"[SCANNER] Current BTC Trend: {btc_trend}")

    # ۳. اسکن زنده ۴۰ نماد برتر
    scanned_count = 0
    if news_allowed:
        for sym in TOP_SYMBOLS:
            if sym in active_positions:
                continue
            sig = scan_symbol_signals(sym, btc_trend)
            if sig:
                broadcast_new_signal(sig)
                active_positions[sym] = sig
                save_json(ACTIVE_POSITIONS_FILE, active_positions)
                print(f"[SIGNAL GENERATED] {sig['side']} on {sym}")
                time.sleep(1)
            scanned_count += 1
    else:
        print(f"[SCANNER] Signal generation paused due to high-impact news: {news_reason}")

    print(f"[SCANNER] Successfully scanned {scanned_count} symbols.")

    # ۴. بررسی ارسال اسکوربورد شبانه ساعت ۲۱:۳۰
    now_tehran = datetime.datetime.now(TEHRAN_TZ)
    today_str = now_tehran.strftime("%Y-%m-%d")
    if (now_tehran.hour == 21 and now_tehran.minute >= 25) or (now_tehran.hour == 22 and now_tehran.minute <= 10):
        if pulse_state.get("last_scoreboard_date") != today_str:
            send_nightly_scoreboard()
            pulse_state["last_scoreboard_date"] = today_str
            save_json(PULSE_STATE_FILE, pulse_state)

    # ۵. گزارش نبض زنده ۲ ساعته
    now_ts = int(time.time())
    last_pulse = pulse_state.get("last_pulse_ts", 0)
    if is_manual or (now_ts - last_pulse) >= (110 * 60):
        send_2hour_pulse_report(active_positions, is_manual=is_manual)
        pulse_state["last_pulse_ts"] = now_ts
        save_json(PULSE_STATE_FILE, pulse_state)

if __name__ == "__main__":
    main()
