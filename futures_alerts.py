import os
import json
import time
import requests
from datetime import datetime
from indicators import calc_rsi, calc_ema, calc_atr
from telegram_utils import send_message

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
POSITIONS_FILE = os.path.join(DATA_DIR, "active_positions.json")
HISTORY_FILE = os.path.join(DATA_DIR, "trade_history.json")
PULSE_FILE = os.path.join(DATA_DIR, "pulse_state.json")

TOP_SYMBOLS = [
    "BTC", "ETH", "SOL", "BNB", "XRP", "ADA", "AVAX", "DOGE", "LINK", "DOT",
    "MATIC", "NEAR", "LTC", "BCH", "UNI", "ICP", "APT", "FIL", "ARB", "OP",
    "SUI", "SEI", "INJ", "TIA", "FTM", "RUNE", "AAVE", "MKR", "GRT", "STX",
    "RENDER", "FET", "GALA", "SAND", "MANA", "AXS", "CRV", "DYDX", "ATOM", "ALGO"
]

def load_json(filepath):
    if os.path.exists(filepath):
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_json(filepath, data):
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def get_current_price(symbol: str):
    base = symbol.upper().replace("USDT", "").lower()
    url = f"https://fapi.xt.com/future/market/v1/public/q/ticker?symbol={base}_usdt"
    try:
        r = requests.get(url, timeout=5)
        if r.status_code == 200:
            res = r.json().get("result", {})
            p = res.get("p") or res.get("price") or res.get("c") or res.get("lastPrice")
            if p:
                return float(p)
    except Exception:
        pass
    try:
        s_url = f"https://sapi.xt.com/v4/public/ticker/price?symbol={base}_usdt"
        r = requests.get(s_url, timeout=5)
        if r.status_code == 200:
            p = r.json().get("result", {}).get("price")
            if p:
                return float(p)
    except Exception:
        pass
    return None

def fetch_klines(symbol: str, interval: str = "15m", limit: int = 60):
    base = symbol.upper().replace("USDT", "").lower()
    url = f"https://fapi.xt.com/future/market/v1/public/q/kline?symbol={base}_usdt&interval={interval}&limit={limit}"
    try:
        r = requests.get(url, timeout=6)
        if r.status_code == 200:
            res = r.json().get("result", [])
            if isinstance(res, list) and len(res) >= 20:
                opens, highs, lows, closes, volumes = [], [], [], [], []
                for item in res:
                    if isinstance(item, dict):
                        opens.append(float(item.get("o", 0)))
                        highs.append(float(item.get("h", 0)))
                        lows.append(float(item.get("l", 0)))
                        closes.append(float(item.get("c", 0)))
                        volumes.append(float(item.get("v", 0)))
                    elif isinstance(item, list) and len(item) >= 6:
                        opens.append(float(item[1]))
                        highs.append(float(item[2]))
                        lows.append(float(item[3]))
                        closes.append(float(item[4]))
                        volumes.append(float(item[5]))
                return {"open": opens, "high": highs, "low": lows, "close": closes, "volume": volumes}
    except Exception:
        pass
    return None

def trend_from_klines(kl) -> str:
    if not kl:
        return "NEUTRAL"
    closes = kl["close"]
    ema20 = calc_ema(closes, 20)
    ema50 = calc_ema(closes, 50)
    curr = closes[-1]
    if curr > ema20 > ema50:
        return "BULLISH"
    elif curr < ema20 < ema50:
        return "BEARISH"
    return "NEUTRAL"

def get_btc_trend() -> str:
    return trend_from_klines(fetch_klines("BTC", interval="15m", limit=60))

def get_symbol_1h_trend(symbol: str) -> str:
    return trend_from_klines(fetch_klines(symbol, interval="1h", limit=60))

def build_signal_text(sym, direction, entry, tp1, tp2, sl, rsi, btc_trend, trend_1h):
    tp1_roi = abs((tp1 - entry) / entry) * 100.0
    tp2_roi = abs((tp2 - entry) / entry) * 100.0
    emoji = "🟢 #LONG" if direction == "LONG" else "🔴 #SHORT"
    copy_text = (
        f"#{sym}/USDT\n"
        f"Side: {direction}\n"
        f"Entry: {entry:.4f}\n"
        f"TP1: {tp1:.4f}\n"
        f"TP2: {tp2:.4f}\n"
        f"SL: {sl:.4f}\n"
        f"Lev: Cross Max | Margin: 1-2%"
    )
    return (
        f"⚡️ <b>سیگنال جدید فیوچرز (صرافی XT)</b>\n\n"
        f"💎 نماد: <b>#{sym}USDT</b> ({emoji})\n"
        f"▫️ قیمت ورود: <code>{entry:,.4f}</code>\n"
        f"🎯 تارگت اول (TP1): <code>{tp1:,.4f}</code> (حرکت خام: %{tp1_roi:.2f})\n"
        f"🎯 تارگت نهایی (TP2): <code>{tp2:,.4f}</code> (حرکت خام: %{tp2_roi:.2f})\n"
        f"🛑 حد ضرر (SL): <code>{sl:,.4f}</code>\n"
        f"📊 RSI ۱۵ دقیقه: <code>{rsi:.1f}</code> | روند BTC: <code>{btc_trend}</code>\n"
        f"🧭 فیلتر تایم‌فریم ۱ ساعته: <code>{trend_1h}</code> ✅\n\n"
        f"📈 <b>بازدهی تخمینی روی مارجین (با اهرم):</b>\n"
        f"▫️ اهرم ۲۰x: TP1 ⬅️ <b>%{tp1_roi*20:+.1f}</b> | TP2 ⬅️ <b>%{tp2_roi*20:+.1f}</b>\n"
        f"▫️ اهرم ۵۰x: TP1 ⬅️ <b>%{tp1_roi*50:+.1f}</b> | TP2 ⬅️ <b>%{tp2_roi*50:+.1f}</b>\n"
        f"▫️ اهرم ۱۰۰x: TP1 ⬅️ <b>%{tp1_roi*100:+.1f}</b> | TP2 ⬅️ <b>%{tp2_roi*100:+.1f}</b>\n\n"
        f"⚙️ <b>مدیریت سرمایه:</b> اهرم Cross حداکثر ممکن | مارجین فقط ۱٪ تا ۲٪ از موجودی (USDT)\n"
        f"💡 <i>در TP1 نیمی از پوزیشن سیو سود و استاپ به نقطه ورود (ریسک‌فری) منتقل می‌شود.</i>\n\n"
        f"📋 <b>کپی سریع سفارش (Quick Copy):</b>\n"
        f"<pre>{copy_text}</pre>\n\n"
        f"🆔 @crypto_digest_ir | #XT_Signals #Max_Leverage"
    )

def scan_and_alert():
    btc_trend = get_btc_trend()
    active_positions = load_json(POSITIONS_FILE)
    history = load_json(HISTORY_FILE)
    if not isinstance(history, list):
        history = []

    to_delete = []
    for sym_key, pos in list(active_positions.items()):
        curr_p = get_current_price(sym_key)
        if not curr_p:
            continue
        direction = pos.get("direction", "LONG")
        entry = pos["entry"]
        tp1 = pos["tp1"]
        tp2 = pos["tp2"]
        sl = pos["sl"]
        tp1_hit = pos.get("tp1_hit", False)
        pnl_pct = ((curr_p - entry) / entry * 100) if direction == "LONG" else ((entry - curr_p) / entry * 100)

        if (direction == "LONG" and curr_p >= tp2) or (direction == "SHORT" and curr_p <= tp2):
            msg = (
                f"🎯🎯 <b>تارگت نهایی (TP2) با موفقیت تاچ شد!</b>\n\n"
                f"💎 نماد: <b>#{sym_key}USDT</b> ({direction})\n"
                f"▫️ قیمت ورود: <code>{entry:,.4f}</code>\n"
                f"▫️ قیمت خروج نهایی: <code>{curr_p:,.4f}</code>\n"
                f"🔥 <b>سود کل معامله: %{pnl_pct:+.2f}</b>\n\n"
                f"✅ <i>پوزیشن با سود ۱۰۰٪ کامل بسته شد.</i>\n"
                f"🆔 @crypto_digest_ir | #XT_Futures #تارگت۲"
            )
            send_message(msg)
            history.append({**pos, "exit": curr_p, "exit_pnl": pnl_pct, "status": "TP2_WIN", "closed_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")})
            to_delete.append(sym_key)
            continue

        if not tp1_hit and ((direction == "LONG" and curr_p >= tp1) or (direction == "SHORT" and curr_p <= tp1)):
            pos["tp1_hit"] = True
            pos["sl"] = entry
            msg = (
                f"🎯 <b>تارگت اول (TP1) تاچ شد + سیو سود ۵۰٪</b>\n\n"
                f"💎 نماد: <b>#{sym_key}USDT</b> ({direction})\n"
                f"▫️ قیمت ورود: <code>{entry:,.4f}</code>\n"
                f"▫️ قیمت فعلی: <code>{curr_p:,.4f}</code>\n"
                f"▫️ حد ضرر جدید (ریسک‌فری): <code>{entry:,.4f}</code>\n"
                f"📈 سود تارگت ۱: <b>%{pnl_pct:+.2f}</b>\n\n"
                f"🛡 <i>۵۰٪ از حجم بسته شد و استاپ به نقطه ورود منتقل گردید.</i>\n"
                f"🆔 @crypto_digest_ir | #سیو_سود #ریسک_فری"
            )
            send_message(msg)
            active_positions[sym_key] = pos
            continue

        if (direction == "LONG" and curr_p <= sl) or (direction == "SHORT" and curr_p >= sl):
            status = "RISK_FREE_EXIT" if tp1_hit else "SL_LOSS"
            status_fa = "خروج ریسک‌فری (بدون ضرر)" if tp1_hit else "حد ضرر فعال شد"
            msg = (
                f"🛑 <b>گزارش بسته‌شدن معامله ({status_fa})</b>\n\n"
                f"💎 نماد: <b>#{sym_key}USDT</b> ({direction})\n"
                f"▫️ ورود: <code>{entry:,.4f}</code> | خروج: <code>{curr_p:,.4f}</code>\n"
                f"▫️ بازدهی معامله: <b>%{pnl_pct:+.2f}</b>\n\n"
                f"🆔 @crypto_digest_ir | #مدیریت_ریسک"
            )
            send_message(msg)
            history.append({**pos, "exit": curr_p, "exit_pnl": pnl_pct, "status": status, "closed_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")})
            to_delete.append(sym_key)

    for k in to_delete:
        active_positions.pop(k, None)

    save_json(POSITIONS_FILE, active_positions)
    save_json(HISTORY_FILE, history)

    scanned_count = 0
    for sym in TOP_SYMBOLS:
        sym_clean = sym.upper().replace("USDT", "")
        if sym_clean in active_positions:
            continue
        kl = fetch_klines(sym_clean, interval="15m", limit=50)
        if not kl:
            continue
        scanned_count += 1

        closes = kl["close"]
        highs = kl["high"]
        lows = kl["low"]
        vols = kl["volume"]
        curr_p = closes[-1]
        ema20 = calc_ema(closes, 20)
        ema50 = calc_ema(closes, 50)
        rsi = calc_rsi(closes, 14)
        atr = calc_atr(highs, lows, closes, 14)
        if not (ema20 and ema50 and rsi and atr):
            continue
        avg_vol = sum(vols[-20:]) / 20.0 if len(vols) >= 20 else vols[-1]
        vol_ratio = vols[-1] / avg_vol if avg_vol > 0 else 1.0

        signal = None
        tp1 = tp2 = sl = None
        if btc_trend in ["BULLISH", "NEUTRAL"] and curr_p > ema50 and 32 <= rsi <= 48 and curr_p >= ema20 * 0.985 and vol_ratio >= 0.75:
            signal = "LONG"
            tp1 = curr_p + (1.5 * atr)
            tp2 = curr_p + (3.0 * atr)
            sl = curr_p - (1.2 * atr)
        elif btc_trend in ["BEARISH", "NEUTRAL"] and curr_p < ema50 and 52 <= rsi <= 68 and curr_p <= ema20 * 1.015 and vol_ratio >= 0.75:
            signal = "SHORT"
            tp1 = curr_p - (1.5 * atr)
            tp2 = curr_p - (3.0 * atr)
            sl = curr_p + (1.2 * atr)

        if not signal:
            continue

        trend_1h = get_symbol_1h_trend(sym_clean)
        if signal == "LONG" and trend_1h not in ["BULLISH", "NEUTRAL"]:
            print(f"[MTF-FILTER] Skipped LONG {sym_clean}: 1H trend={trend_1h}")
            continue
        if signal == "SHORT" and trend_1h not in ["BEARISH", "NEUTRAL"]:
            print(f"[MTF-FILTER] Skipped SHORT {sym_clean}: 1H trend={trend_1h}")
            continue

        active_positions[sym_clean] = {
            "symbol": sym_clean,
            "direction": signal,
            "entry": curr_p,
            "tp1": tp1,
            "tp2": tp2,
            "sl": sl,
            "tp1_hit": False,
            "time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
        }
        save_json(POSITIONS_FILE, active_positions)

        msg = build_signal_text(sym_clean, signal, curr_p, tp1, tp2, sl, rsi, btc_trend, trend_1h)
        send_message(msg)

    now_ts = time.time()
    pulse_state = load_json(PULSE_FILE)
    last_pulse = pulse_state.get("last_pulse_ts", 0)
    if (now_ts - last_pulse) >= 7200 and active_positions:
        lines = []
        for sym_k, pos in active_positions.items():
            curr = get_current_price(sym_k)
            if curr:
                pnl = ((curr - pos["entry"]) / pos["entry"] * 100) if pos.get("direction", pos.get("side", "LONG")) == "LONG" else ((pos["entry"] - curr) / pos["entry"] * 100)
                icon = "🟢" if pnl >= 0 else "🔴"
                lines.append(f"▫️ <b>#{sym_k}</b> ({pos.get('direction', pos.get('side', 'LONG'))}): ورود <code>{pos['entry']:,.4f}</code> | زنده <code>{curr:,.4f}</code> ({icon} <b>%{pnl:+.2f}</b>)")
                if lines:
            pulse_msg = (
                f"📡 <b>دیده‌بان زنده پوزیشن‌های فعال (پالس ۲ ساعته)</b>

"
                + "
".join(lines) + "

"
                f"📊 روند کلی بیت‌کوین: <code>{btc_trend}</code>
"
                f"🆔 @crypto_digest_ir | #دیده‌بان_فیوچرز"
            )
            send_message(pulse_msg)
            pulse_state["last_pulse_ts"] = now_ts
            save_json(PULSE_FILE, pulse_state)
        else:
            # ارسال گزارش رادار در صورت نبود پوزیشن فعال
            radar_msg = (
                f"📡 <b>رادار دیده‌بان فیوچرز XT (پالس ۲ ساعته)</b>

"
                f"▫️ وضعیت رصد: <b>۴۰ نماد برتر صرافی XT در حال اسکن</b>
"
                f"▫️ روند مارکت لیدر (BTC): <code>{btc_trend}</code>
"
                f"▫️ استراتژی: حفظ سرمایه در نوسانات رِنج و شکار موقعیت‌های پرپتانسیل

"
                f"⚙️ <i>سیستم آماده ورود با اهرم ماکسیمم و مارجین ۱-۲٪ به محض شکل‌گیری ستاپ.</i>
"
                f"🆔 @crypto_digest_ir | #دیده‌بان_فیوچرز"
            )
            send_message(radar_msg)
            pulse_state["last_pulse_ts"] = now_ts
            save_json(PULSE_FILE, pulse_state)

    print(f"[SCANNER] Scanned {scanned_count} symbols on XT. Trend: {btc_trend}. Active: {len(active_positions)}")
    return True

if __name__ == "__main__":
    scan_and_alert()
