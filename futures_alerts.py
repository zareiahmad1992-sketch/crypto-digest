from xt_auto_trader import execute_auto_trade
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

def get_current_price(symbol: str) -> float:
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

    # Spot Fallback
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
                return {
                    "open": opens,
                    "high": highs,
                    "low": lows,
                    "close": closes,
                    "volume": volumes
                }
    except Exception:
        pass
    return None

def get_btc_trend() -> str:
    kl = fetch_klines("BTC", interval="15m", limit=60)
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

def scan_and_alert():
    btc_trend = get_btc_trend()
    active_positions = load_json(POSITIONS_FILE)
    history = load_json(HISTORY_FILE)
    if not isinstance(history, list):
        history = []

    # 1. مدیریت پوزیشن‌های باز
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

        # محاسبه سود زنده
        pnl_pct = ((curr_p - entry) / entry * 100) if direction == "LONG" else ((entry - curr_p) / entry * 100)

        # بررسی تارگت ۲
        if (direction == "LONG" and curr_p >= tp2) or (direction == "SHORT" and curr_p <= tp2):
            msg = (
                f"🎯🎯 <b>تارگت نهایی (TP2) با موفقیت تاچ شد!</b>\n\n"
                f"💎 نماد: <b>#{sym_key}USDT</b> ({direction})\n"
                f"▫️ قیمت ورود: <code>{entry:,.4f}</code>\n"
                f"▫️ قیمت خروج نهایی: <code>{curr_p:,.4f}</code>\n"
                f"🔥 <b>سود کل معامله: %{pnl_pct:+.2f}</b>\n\n"
                f"✅ <i>پوزیشن با سود ۱۰۰٪ کامل بسته و ذخیره شد.</i>\n"
                f"🆔 @crypto_digest_ir | #XT_Futures #تارگت۲"
            )
            send_message(msg)
            history.append({**pos, "exit": curr_p, "exit_pnl": pnl_pct, "status": "TP2_WIN", "closed_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M")})
            to_delete.append(sym_key)
            continue

        # بررسی تارگت ۱
        if not tp1_hit and ((direction == "LONG" and curr_p >= tp1) or (direction == "SHORT" and curr_p <= tp1)):
            pos["tp1_hit"] = True
            pos["sl"] = entry  # ریسک فری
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

        # بررسی حد ضرر / خروج ریسک فری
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
            history.append({**pos, "exit": curr_p, "exit_pnl": pnl_pct, "status": status, "closed_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M")})
            to_delete.append(sym_key)

    for k in to_delete:
        if k in active_positions:
            del active_positions[k]

    save_json(POSITIONS_FILE, active_positions)
            execute_auto_trade(sym_clean, signal, curr_p, tp1, tp2, sl)
    save_json(HISTORY_FILE, history)

    # 2. اسکن نمادهای جدید (بدون سقف ۴ پوزیشن)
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
        # استراتژی پولبک لانگ
        if btc_trend in ["BULLISH", "NEUTRAL"] and curr_p > ema50 and 32 <= rsi <= 48 and curr_p >= ema20 * 0.985 and vol_ratio >= 0.75:
            signal = "LONG"
            tp1 = curr_p + (1.5 * atr)
            tp2 = curr_p + (3.0 * atr)
            sl = curr_p - (1.2 * atr)

        # استراتژی پولبک شورت
        elif btc_trend in ["BEARISH", "NEUTRAL"] and curr_p < ema50 and 52 <= rsi <= 68 and curr_p <= ema20 * 1.015 and vol_ratio >= 0.75:
            signal = "SHORT"
            tp1 = curr_p - (1.5 * atr)
            tp2 = curr_p - (3.0 * atr)
            sl = curr_p + (1.2 * atr)

        if signal:
            active_positions[sym_clean] = {
                "symbol": sym_clean,
                "direction": signal,
                "entry": curr_p,
                "tp1": tp1,
                "tp2": tp2,
                "sl": sl,
                "tp1_hit": False,
                "time": datetime.utcnow().strftime("%Y-%m-%d %H:%M")
            }
            save_json(POSITIONS_FILE, active_positions)
            execute_auto_trade(sym_clean, signal, curr_p, tp1, tp2, sl)

            emoji = "🟢 #LONG" if signal == "LONG" else "🔴 #SHORT"
            msg = (
                f"⚡️ <b>سیگنال جدید فیوچرز (صرافی XT)</b>\n\n"
                f"💎 نماد: <b>#{sym_clean}USDT</b> ({emoji})\n"
                f"▫️ قیمت ورود: <code>{curr_p:,.4f}</code>\n"
                f"🎯 تارگت اول (TP1): <code>{tp1:,.4f}</code>\n"
                f"🎯 تارگت نهایی (TP2): <code>{tp2:,.4f}</code>\n"
                f"🛑 حد ضرر اولیه (SL): <code>{sl:,.4f}</code>\n"
                f"📊 شاخص RSI: <code>{rsi:.1f}</code> | روند بیت‌کوین: <code>{btc_trend}</code>\n\n"
                f"💡 <i>مدیریت استراتژی: در TP1 نیمی از پوزیشن سیو سود شده و استاپ ریسک‌فری می‌شود.</i>\n"
                f"🆔 @crypto_digest_ir | #XT_Signals"
            )
            send_message(msg)

    # 3. پالس ۲ ساعته وضعیت پوزیشن‌ها
    now_ts = time.time()
    pulse_state = load_json(PULSE_FILE)
    last_pulse = pulse_state.get("last_pulse_ts", 0)

    if (now_ts - last_pulse) >= 7200 and active_positions:
        lines = []
        for sym_k, pos in active_positions.items():
            curr = get_current_price(sym_k)
            if curr:
                pnl = ((curr - pos["entry"]) / pos["entry"] * 100) if pos["direction"] == "LONG" else ((pos["entry"] - curr) / pos["entry"] * 100)
                icon = "🟢" if pnl >= 0 else "🔴"
                lines.append(f"▫️ <b>#{sym_k}</b> ({pos['direction']}): ورود <code>{pos['entry']:,.4f}</code> | زنده <code>{curr:,.4f}</code> ({icon} <b>%{pnl:+.2f}</b>)")

        if lines:
            pulse_msg = (
                f"📡 <b>دیده‌بان زنده پوزیشن‌های فعال (پالس ۲ ساعته)</b>\n\n"
                + "\n".join(lines) + "\n\n"
                f"📊 روند کلی بیت‌کوین: <code>{btc_trend}</code>\n"
                f"🆔 @crypto_digest_ir | #دیده‌بان_فیوچرز"
            )
            send_message(pulse_msg)
            pulse_state["last_pulse_ts"] = now_ts
            save_json(PULSE_FILE, pulse_state)

    print(f"[SCANNER] Scanned {scanned_count} symbols on XT. Trend: {btc_trend}. Active: {len(active_positions)}")
    return True

if __name__ == "__main__":
    scan_and_alert()
