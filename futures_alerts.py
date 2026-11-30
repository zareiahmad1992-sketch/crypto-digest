import os
import sys
import json
import time
import urllib.request
import urllib.parse
from datetime import datetime, timezone

# Configurations
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
CHANNEL_ID = os.environ.get("CHANNEL_ID", "")
POSITIONS_FILE = "data/active_positions.json"
HISTORY_FILE = "data/trade_history.json"
PULSE_FILE = "data/pulse_state.json"

TOP_SYMBOLS = [
    "btc", "eth", "sol", "xrp", "doge", "ada", "bnb", "link", "avax", "sui",
    "near", "apt", "trx", "ltc", "bch", "fil", "fet", "pepe", "shib", "render",
    "xlm", "hbar", "vet", "icp", "algo", "atom", "ftm", "arb", "op", "kas",
    "sei", "inj", "stx", "tia", "wif", "floki", "bonk", "ldo", "ondo", "crv"
]

def load_json(filepath, default):
    if os.path.exists(filepath):
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default
    return default

def save_json(filepath, data):
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def send_message(text, pin=False):
    if not BOT_TOKEN or not CHANNEL_ID:
        print("[TELEGRAM] BOT_TOKEN or CHANNEL_ID not set. Skipping send.")
        return None
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHANNEL_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"})
    try:
        res = urllib.request.urlopen(req, timeout=12)
        resp_data = json.loads(res.read().decode())
        if pin and resp_data.get("ok"):
            msg_id = resp_data["result"]["message_id"]
            pin_url = f"https://api.telegram.org/bot{BOT_TOKEN}/pinChatMessage"
            pin_payload = {"chat_id": CHANNEL_ID, "message_id": msg_id, "disable_notification": True}
            pin_req = urllib.request.Request(pin_url, data=json.dumps(pin_payload).encode("utf-8"), headers={"Content-Type": "application/json"})
            urllib.request.urlopen(pin_req, timeout=8)
        return resp_data
    except Exception as e:
        print(f"[TELEGRAM ERROR] {e}")
        return None

def parse_kline_item(k):
    """پارس ایمن کندل در هر دو فرمت لیستی و دیکشنری صرافی"""
    if isinstance(k, dict):
        o = float(k.get("o", k.get("open", 0)))
        h = float(k.get("h", k.get("high", 0)))
        l = float(k.get("l", k.get("low", 0)))
        c = float(k.get("c", k.get("close", k.get("p", 0))))
        v = float(k.get("v", k.get("vol", k.get("volume", k.get("a", 0)))))
        return {"open": o, "high": h, "low": l, "close": c, "vol": v}
    elif isinstance(k, (list, tuple)) and len(k) >= 5:
        return {"open": float(k[1]), "high": float(k[2]), "low": float(k[3]), "close": float(k[4]), "vol": float(k[5]) if len(k) > 5 else 0.0}
    return None

def get_klines(symbol, interval="15m", limit=35):
    sym = symbol.lower() + "_usdt"
    url = f"https://fapi.xt.com/future/market/v1/public/q/kline?symbol={sym}&interval={interval}&limit={limit}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        res = urllib.request.urlopen(req, timeout=8)
        data = json.loads(res.read().decode())
        if data.get("returnCode") == 0 and "result" in data:
            raw_list = data["result"]
            parsed = [parse_kline_item(x) for x in raw_list]
            return [x for x in parsed if x is not None and x["close"] > 0]
    except Exception:
        pass
    return None

def get_btc_trend():
    klines = get_klines("btc", "15m", 30)
    if not klines or len(klines) < 15:
        return "NEUTRAL"
    closes = [k["close"] for k in klines]
    ema_len = min(20, len(closes))
    ema20 = sum(closes[-ema_len:]) / ema_len
    curr = closes[-1]
    if curr > ema20 * 1.002:
        return "BULLISH"
    elif curr < ema20 * 0.998:
        return "BEARISH"
    return "NEUTRAL"

def get_symbol_1h_trend(symbol):
    klines = get_klines(symbol, "1h", 25)
    if not klines or len(klines) < 15:
        return "NEUTRAL"
    closes = [k["close"] for k in klines]
    ema_len = min(20, len(closes))
    ema20 = sum(closes[-ema_len:]) / ema_len
    curr = closes[-1]
    if curr > ema20 * 1.003:
        return "BULLISH"
    elif curr < ema20 * 0.997:
        return "BEARISH"
    return "NEUTRAL"

def calc_rsi(closes, period=14):
    if len(closes) < period + 1:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        if diff >= 0:
            gains.append(diff)
            losses.append(0.0)
        else:
            gains.append(0.0)
            losses.append(abs(diff))
    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))

def calc_atr(klines, period=14):
    if len(klines) < 2:
        return klines[-1]["close"] * 0.015 if klines else 1.0
    trs = []
    for i in range(1, len(klines)):
        h = klines[i]["high"]
        l = klines[i]["low"]
        prev_c = klines[i - 1]["close"]
        tr = max(h - l, abs(h - prev_c), abs(l - prev_c))
        trs.append(tr)
    period = min(period, len(trs))
    return sum(trs[-period:]) / period

def build_signal_text(symbol, direction, entry, tp1, tp2, sl, rsi_val, btc_trend, trend_1h):
    icon_dir = "🟢 #LONG" if direction == "LONG" else "🔴 #SHORT"
    tp1_pct = abs((tp1 - entry) / entry * 100)
    tp2_pct = abs((tp2 - entry) / entry * 100)
    
    r20_tp1 = tp1_pct * 20
    r20_tp2 = tp2_pct * 20
    r50_tp1 = tp1_pct * 50
    r50_tp2 = tp2_pct * 50
    r100_tp1 = tp1_pct * 100
    r100_tp2 = tp2_pct * 100
    
    return (
        f"⚡️ <b>سیگنال جدید فیوچرز (صرافی XT)</b>\n"
        f"💎 نماد: <b>#{symbol}USDT</b> ({icon_dir})\n"
        f"▫️ قیمت ورود: <code>{entry:,.4f}</code>\n"
        f"🎯 تارگت اول (TP1): <code>{tp1:,.4f}</code> (حرکت خام: %{tp1_pct:.2f})\n"
        f"🎯 تارگت نهایی (TP2): <code>{tp2:,.4f}</code> (حرکت خام: %{tp2_pct:.2f})\n"
        f"🛑 حد ضرر (SL): <code>{sl:,.4f}</code>\n"
        f"📊 RSI ۱۵ دقیقه: <code>{rsi_val:.1f}</code> | روند BTC: <code>{btc_trend}</code>\n"
        f"🧭 فیلتر تایم‌فریم ۱ ساعته: <code>{trend_1h}</code> ✅\n\n"
        f"📈 <b>بازدهی تخمینی روی مارجین (با اهرم):</b>\n"
        f"▫️ اهرم ۲۰x: TP1 ⬅️ <b>%+ {r20_tp1:.1f}</b> | TP2 ⬅️ <b>%+ {r20_tp2:.1f}</b>\n"
        f"▫️ اهرم ۵۰x: TP1 ⬅️ <b>%+ {r50_tp1:.1f}</b> | TP2 ⬅️ <b>%+ {r50_tp2:.1f}</b>\n"
        f"▫️ اهرم ۱۰۰x: TP1 ⬅️ <b>%+ {r100_tp1:.1f}</b> | TP2 ⬅️ <b>%+ {r100_tp2:.1f}</b>\n\n"
        f"⚙️ <b>مدیریت سرمایه:</b> اهرم Cross حداکثر ممکن | مارجین فقط ۱٪ تا ۲٪ از موجودی (USDT)\n"
        f"💡 <i>در TP1 نیمی از پوزیشن سیو سود و استاپ به نقطه ورود (ریسک‌فری) منتقل می‌شود.</i>\n\n"
        f"📋 <b>کپی سریع سفارش (Quick Copy):</b>\n"
        f"<pre>#{symbol}/USDT\n"
        f"Side: {direction}\n"
        f"Entry: {entry:,.4f}\n"
        f"TP1: {tp1:,.4f}\n"
        f"TP2: {tp2:,.4f}\n"
        f"SL: {sl:,.4f}\n"
        f"Lev: Cross Max | Margin: 1-2%</pre>\n"
        f"🆔 @crypto_digest_ir | #XT_Signals #Max_Leverage"
    )

def scan_and_alert():
    active_positions = load_json(POSITIONS_FILE, {})
    history = load_json(HISTORY_FILE, [])
    pulse_state = load_json(PULSE_FILE, {"last_pulse_ts": 0})
    
    btc_trend = get_btc_trend()
    scanned_count = 0
    now_ts = int(time.time())
    
    # 1. Update Existing Positions
    for sym_key in list(active_positions.keys()):
        pos = active_positions[sym_key]
        klines = get_klines(sym_key, "15m", 5)
        if not klines:
            continue
        curr_p = float(klines[-1]["close"])
        dir_val = pos.get("direction", pos.get("side", "LONG")).upper()
        entry_p = float(pos["entry"])
        tp1_p = float(pos["tp1"])
        tp2_p = float(pos["tp2"])
        sl_p = float(pos["sl"])
        
        # Check TP1
        if not pos.get("tp1_hit", False):
            if (dir_val == "LONG" and curr_p >= tp1_p) or (dir_val == "SHORT" and curr_p <= tp1_p):
                pos["tp1_hit"] = True
                pos["sl"] = entry_p # Risk-free
                gain_pct = abs((tp1_p - entry_p) / entry_p * 100)
                msg = (
                    f"🎯 <b>تارگت اول (TP1) با موفقیت تاچ شد!</b>\n\n"
                    f"💎 نماد: <b>#{sym_key.upper()}USDT</b> ({dir_val})\n"
                    f"▫️ قیمت ورود: <code>{entry_p:,.4f}</code> | خروج TP1: <code>{tp1_p:,.4f}</code>\n"
                    f"🔥 سود خام: <b>%{gain_pct:.2f}</b> (با اهرم ۵۰x: <b>%{gain_pct*50:.1f}</b>)\n\n"
                    f"🛡 <b>اقدام:</b> ۵۰٪ معامله بسته شد و استاپ به نقطه ورود (ریسک‌فری) منتقل شد.\n"
                    f"🆔 @crypto_digest_ir | #XT_Futures #تارگت۱"
                )
                send_message(msg)
        
        # Check TP2
        if (dir_val == "LONG" and curr_p >= tp2_p) or (dir_val == "SHORT" and curr_p <= tp2_p):
            pnl_pct = abs((tp2_p - entry_p) / entry_p * 100)
            history.append({**pos, "exit": curr_p, "exit_pnl": pnl_pct, "status": "TP2_WIN", "closed_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")})
            del active_positions[sym_key]
            msg = (
                f"🎯🎯 <b>تارگت نهایی (TP2) با موفقیت تاچ شد!</b>\n\n"
                f"💎 نماد: <b>#{sym_key.upper()}USDT</b> ({dir_val})\n"
                f"▫️ قیمت ورود: <code>{entry_p:,.4f}</code> | خروج نهایی: <code>{curr_p:,.4f}</code>\n"
                f"🔥 سود کل معامله: <b>%{pnl_pct:.2f}</b> (با اهرم ۵۰x: <b>%{pnl_pct*50:.1f}</b>)\n\n"
                f"✅ پوزیشن با سود ۱۰۰٪ کامل بسته و ذخیره شد.\n"
                f"🆔 @crypto_digest_ir | #XT_Futures #تارگت۲"
            )
            send_message(msg)
            continue
            
        # Check SL
        if (dir_val == "LONG" and curr_p <= sl_p) or (dir_val == "SHORT" and curr_p >= sl_p):
            pnl_pct = -abs((sl_p - entry_p) / entry_p * 100) if not pos.get("tp1_hit", False) else 0.0
            status = "RISK_FREE_EXIT" if pos.get("tp1_hit", False) else "SL_LOSS"
            history.append({**pos, "exit": curr_p, "exit_pnl": pnl_pct, "status": status, "closed_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")})
            del active_positions[sym_key]
            if status == "RISK_FREE_EXIT":
                msg = (
                    f"🛡 <b>خروج در نقطه ورود (ریسک‌فری)</b>\n\n"
                    f"💎 نماد: <b>#{sym_key.upper()}USDT</b> ({dir_val})\n"
                    f"▫️ باقیمانده پوزیشن بدون هیچ ضرری در نقطه ورود بسته شد.\n"
                    f"🆔 @crypto_digest_ir | #XT_Futures #ریسک_فری"
                )
            else:
                msg = (
                    f"🛑 <b>حد ضرر (SL) فعال شد</b>\n\n"
                    f"💎 نماد: <b>#{sym_key.upper()}USDT</b> ({dir_val})\n"
                    f"▫️ قیمت خروج: <code>{sl_p:,.4f}</code> | زیان خام: <b>%{pnl_pct:.2f}</b>\n"
                    f"💡 <i>پایبندی به استاپ‌لاس ضامن بقا در بازارهای مالی است.</i>\n"
                    f"🆔 @crypto_digest_ir | #XT_Futures #حد_ضرر"
                )
            send_message(msg)
            continue
    
    # 2. Scan for New Signals (24/7 Enhanced sensitivity)
    for sym in TOP_SYMBOLS:
        scanned_count += 1
        if sym in active_positions:
            continue
        
        klines = get_klines(sym, "15m", 35)
        if not klines or len(klines) < 20:
            continue
            
        closes = [k["close"] for k in klines]
        rsi_val = calc_rsi(closes, 14)
        atr_val = calc_atr(klines, 14)
        curr_p = closes[-1]
        trend_1h = get_symbol_1h_trend(sym)
        
        signal_dir = None
        if rsi_val < 44 and btc_trend in ["BULLISH", "NEUTRAL"] and trend_1h in ["BULLISH", "NEUTRAL"]:
            signal_dir = "LONG"
        elif rsi_val > 56 and btc_trend in ["BEARISH", "NEUTRAL"] and trend_1h in ["BEARISH", "NEUTRAL"]:
            signal_dir = "SHORT"
            
        if signal_dir:
            if signal_dir == "LONG":
                tp1 = curr_p + (1.5 * atr_val)
                tp2 = curr_p + (3.0 * atr_val)
                sl = curr_p - (1.2 * atr_val)
            else:
                tp1 = curr_p - (1.5 * atr_val)
                tp2 = curr_p - (3.0 * atr_val)
                sl = curr_p + (1.2 * atr_val)
                
            active_positions[sym] = {
                "symbol": sym.upper(),
                "direction": signal_dir,
                "entry": curr_p,
                "tp1": tp1,
                "tp2": tp2,
                "sl": sl,
                "tp1_hit": False,
                "opened_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
            }
            msg = build_signal_text(sym.upper(), signal_dir, curr_p, tp1, tp2, sl, rsi_val, btc_trend, trend_1h)
            send_message(msg)
            break
            
    save_json(POSITIONS_FILE, active_positions)
    save_json(HISTORY_FILE, history)
    
    # 3. Two-Hour Pulse Report
    if (now_ts - pulse_state.get("last_pulse_ts", 0)) >= 7200:
        lines = []
        for sym_k, pos in active_positions.items():
            kl = get_klines(sym_k, "15m", 3)
            curr = float(kl[-1]["close"]) if kl else float(pos.get("entry", 0))
            d_val = pos.get("direction", pos.get("side", "LONG")).upper()
            entry = float(pos["entry"])
            pnl = ((curr - entry) / entry * 100) if d_val == "LONG" else ((entry - curr) / entry * 100)
            icon = "🟢" if pnl >= 0 else "🔴"
            lines.append(f"▫️ <b>#{sym_k.upper()}</b> ({d_val}): ورود <code>{entry:,.4f}</code> | زنده <code>{curr:,.4f}</code> ({icon} <b>%{pnl:+.2f}</b>)")
        
        if lines:
            pulse_msg = (
                f"📡 <b>دیده‌بان زنده پوزیشن‌های فعال (پالس ۲ ساعته)</b>\n\n"
                + "\n".join(lines) + "\n\n"
                f"📊 روند کلی بیت‌کوین: <code>{btc_trend}</code>\n"
                f"🆔 @crypto_digest_ir | #دیده‌بان_فیوچرز"
            )
            send_message(pulse_msg)
        else:
            radar_msg = (
                f"📡 <b>رادار دیده‌بان فیوچرز XT (پالس ۲ ساعته)</b>\n\n"
                f"▫️ وضعیت رصد: <b>۴۰ نماد برتر صرافی XT در حال اسکن</b>\n"
                f"▫️ روند مارکت لیدر (BTC): <code>{btc_trend}</code>\n"
                f"▫️ استراتژی: شکار ستاپ‌های پرپتانسیل با تاییدیه مولتی‌تایم‌فریم\n\n"
                f"⚙️ <i>سیستم آماده ورود با اهرم ماکسیمم و مارجین ۱-۲٪ تتر.</i>\n"
                f"🆔 @crypto_digest_ir | #دیده‌بان_فیوچرز"
            )
            send_message(radar_msg)
            
        pulse_state["last_pulse_ts"] = now_ts
        save_json(PULSE_FILE, pulse_state)
        
    print(f"[SCANNER] Scanned {scanned_count} symbols on XT. Trend: {btc_trend}. Active: {len(active_positions)}")
    return True

if __name__ == "__main__":
    scan_and_alert()
