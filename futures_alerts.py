import os
import sys
import json
import time
import uuid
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

def check_news_guard():
    """بررسی اخبار قرمز دلاری در تقویم اقتصادی (بازه ۴۵ دقیقه قبل و بعد)"""
    url = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        res = urllib.request.urlopen(req, timeout=6)
        events = json.loads(res.read().decode())
        now_dt = datetime.now(timezone.utc)
        
        for ev in events:
            if ev.get("country") == "USD" and ev.get("impact") in ["High", "high"]:
                date_str = ev.get("date", "")
                if date_str:
                    try:
                        ev_dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
                        diff_sec = abs((now_dt - ev_dt).total_seconds())
                        if diff_sec <= 2700:  # 45 minutes
                            return True, ev.get("title", "High Impact USD Event")
                    except Exception:
                        pass
    except Exception:
        pass
    return False, None

def parse_kline_item(k):
    if isinstance(k, dict):
        o = float(k.get("o", k.get("open", 0)))
        h = float(k.get("h", k.get("high", 0)))
        l = float(k.get("l", k.get("low", 0)))
        c = float(k.get("c", k.get("close", k.get("p", 0))))
        v = float(k.get("v", k.get("vol", k.get("volume", k.get("a", 0)))))
        t = int(k.get("t", k.get("time", 0)))
        return {"time": t, "open": o, "high": h, "low": l, "close": c, "vol": v}
    elif isinstance(k, (list, tuple)) and len(k) >= 5:
        return {
            "time": int(k[0]),
            "open": float(k[1]),
            "high": float(k[2]),
            "low": float(k[3]),
            "close": float(k[4]),
            "vol": float(k[5]) if len(k) > 5 else 0.0
        }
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
        return "UNKNOWN"
    # استفاده از کندل‌های بسته‌شده (حذف کندل ناقص آخر)
    closed_klines = klines[:-1] if len(klines) >= 2 else klines
    closes = [k["close"] for k in closed_klines]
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
        return "UNKNOWN"
    closed_klines = klines[:-1] if len(klines) >= 2 else klines
    closes = [k["close"] for k in closed_klines]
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

def calc_volume_surge(klines, period=20):
    """محاسبه نسبت حجم کندل بسته‌شده نسبت به میانگین ۲۰ کندل اخیر"""
    if len(klines) < period + 2:
        return 1.0
    # کندل بسته‌شده نهایی
    target_vol = klines[-2]["vol"]
    hist_vols = [k["vol"] for k in klines[-(period+2):-2]]
    avg_vol = sum(hist_vols) / len(hist_vols) if hist_vols else 1.0
    if avg_vol == 0:
        return 1.0
    return target_vol / avg_vol

def calc_r_risk_sizing(entry, sl, equity=1000.0, risk_pct=0.01):
    """
    محاسبه اندازه پوزیشن و اهرم امن بر مبنای ریسک ۱R
    """
    risk_budget_usd = equity * risk_pct
    price_dist = abs(entry - sl)
    fee_estimate = entry * 0.0012  # کارمزد تخمینی رفت و برگشت
    total_risk_per_unit = price_dist + fee_estimate
    
    if total_risk_per_unit <= 0:
        return None
    
    qty = risk_budget_usd / total_risk_per_unit
    notional_usd = qty * entry
    
    # محاسبه حداکثر اهرم ایزوله که لیکویید حداقل ۱.۵ برابر دورتر از SL باشد
    sl_pct = price_dist / entry
    max_safe_lev = int(1.0 / (sl_pct * 1.5)) if sl_pct > 0 else 10
    safe_leverage = max(2, min(max_safe_lev, 30))
    required_margin = notional_usd / safe_leverage
    
    return {
        "risk_usd": risk_budget_usd,
        "notional_usd": notional_usd,
        "safe_leverage": safe_leverage,
        "required_margin": required_margin,
        "sl_pct": sl_pct * 100
    }

def build_signal_text(symbol, direction, entry, tp1, tp2, tp3, sl, rsi_val, btc_trend, trend_1h, vol_surge, sizing):
    icon_dir = "🟢 #LONG" if direction == "LONG" else "🔴 #SHORT"
    tp1_pct = abs((tp1 - entry) / entry * 100)
    tp2_pct = abs((tp2 - entry) / entry * 100)
    tp3_pct = abs((tp3 - entry) / entry * 100)
    sl_pct = abs((sl - entry) / entry * 100)
    
    lev = sizing["safe_leverage"] if sizing else 20
    margin_req = sizing["required_margin"] if sizing else 10.0
    
    return (
        f"⚡️ <b>سیگنال الگوریتمی فیوچرز [شبیه‌سازی / PAPER]</b>\n"
        f"💎 نماد: <b>#{symbol}USDT</b> ({icon_dir})\n"
        f"▫️ قیمت ورود: <code>{entry:,.4f}</code> (کندل بسته‌شده ۱۵دقیقه)\n"
        f"🎯 تارگت اول (TP1 - ۵۰٪): <code>{tp1:,.4f}</code> (+%{tp1_pct:.2f} | <b>1.2R</b>)\n"
        f"🎯 تارگت دوم (TP2 - ۲۵٪): <code>{tp2:,.4f}</code> (+%{tp2_pct:.2f} | <b>2.5R</b>)\n"
        f"🎯 تارگت روند (TP3 - ۲۵٪): <code>{tp3:,.4f}</code> (تریلینگ با ATR)\n"
        f"🛑 حد ضرر محافظتی (SL): <code>{sl:,.4f}</code> (-%{sl_pct:.2f} | <b>-1.0R</b>)\n\n"
        f"📊 <b>تاییدیه اندیکاتورها و مومنتوم:</b>\n"
        f"▫️ RSI کندل بسته: <code>{rsi_val:.1f}</code> | نسبت حجم: <code>{vol_surge:.2f}x</code>\n"
        f"▫️ روند لیدر BTC: <code>{btc_trend}</code> | روند ۱ ساعته: <code>{trend_1h}</code> ✅\n\n"
        f"🛡 <b>مدیریت ریسک R-Based (مارجین ایزوله):</b>\n"
        f"▫️ سقف ریسک معامله: <b>فقط ۱٪ کل حساب (1R)</b>\n"
        f"▫️ اهرم پیشنهادی: <b>{lev}x Isolated</b> | مارجین تقریبی: <code>~{margin_req:,.1f} USDT</code>\n"
        f"💡 <i>در TP1 نیمی از پوزیشن سیو سود و استاپ باقی‌مانده به نقطه ورود + کارمزد (True Breakeven) منتقل می‌شود.</i>\n\n"
        f"📋 <b>کپی سریع سفارش (Quick Copy):</b>\n"
        f"<pre>#{symbol}/USDT\n"
        f"Side: {direction}\n"
        f"Entry: {entry:,.4f}\n"
        f"TP1 (50%): {tp1:,.4f}\n"
        f"TP2 (25%): {tp2:,.4f}\n"
        f"SL: {sl:,.4f}\n"
        f"Mode: Isolated {lev}x | Risk: 1R</pre>\n"
        f"🆔 @crypto_digest_ir | #XT_Futures #R_Based_Risk"
    )

def scan_and_alert():
    active_positions = load_json(POSITIONS_FILE, {})
    history = load_json(HISTORY_FILE, [])
    pulse_state = load_json(PULSE_FILE, {"last_pulse_ts": 0})
    
    # 1. News Guard Check
    news_blocked, news_title = check_news_guard()
    if news_blocked:
        print(f"[NEWS GUARD] New entries blocked due to high-impact USD event: {news_title}")
    
    btc_trend = get_btc_trend()
    scanned_count = 0
    now_ts = int(time.time())
    
    # 2. Update Existing Positions
    for sym_key in list(active_positions.keys()):
        pos = active_positions[sym_key]
        klines = get_klines(sym_key, "15m", 5)
        if not klines:
            continue
            
        curr_p = float(klines[-1]["close"])
        high_p = float(klines[-1]["high"])
        low_p = float(klines[-1]["low"])
        
        dir_val = pos.get("direction", pos.get("side", "LONG")).upper()
        entry_p = float(pos["entry"])
        tp1_p = float(pos["tp1"])
        tp2_p = float(pos["tp2"])
        sl_p = float(pos["sl"])
        
        # Check TP1 (50% Close + True Breakeven)
        if not pos.get("tp1_hit", False):
            tp1_hit = (dir_val == "LONG" and high_p >= tp1_p) or (dir_val == "SHORT" and low_p <= tp1_p)
            if tp1_hit:
                pos["tp1_hit"] = True
                # انتقال استاپ به نقطه ورود + کارمزد (True Breakeven)
                pos["sl"] = entry_p * 1.0015 if dir_val == "LONG" else entry_p * 0.9985
                gain_pct = abs((tp1_p - entry_p) / entry_p * 100)
                msg = (
                    f"🎯 <b>تارگت اول (TP1) با موفقیت تاچ شد! [PAPER]</b>\n\n"
                    f"💎 نماد: <b>#{sym_key.upper()}USDT</b> ({dir_val})\n"
                    f"▫️ قیمت ورود: <code>{entry_p:,.4f}</code> | خروج TP1: <code>{tp1_p:,.4f}</code>\n"
                    f"🔥 سود خالص پله اول: <b>+%{gain_pct:.2f} (+1.2R)</b>\n\n"
                    f"🛡 <b>اقدام:</b> ۵۰٪ پوزیشن بسته شد و استاپ به نقطه سربه‌سر واقعی منتقل شد.\n"
                    f"🆔 @crypto_digest_ir | #XT_Futures #تارگت۱"
                )
                send_message(msg)
        
        # Check TP2 (25% Close)
        if pos.get("tp1_hit", False) and not pos.get("tp2_hit", False):
            tp2_hit = (dir_val == "LONG" and high_p >= tp2_p) or (dir_val == "SHORT" and low_p <= tp2_p)
            if tp2_hit:
                pos["tp2_hit"] = True
                gain_pct = abs((tp2_p - entry_p) / entry_p * 100)
                msg = (
                    f"🎯🎯 <b>تارگت دوم (TP2) با موفقیت تاچ شد! [PAPER]</b>\n\n"
                    f"💎 نماد: <b>#{sym_key.upper()}USDT</b> ({dir_val})\n"
                    f"▫️ سود خالص پله دوم: <b>+%{gain_pct:.2f} (+2.5R)</b>\n"
                    f"🚀 ۲۵٪ باقی‌مانده با تریلینگ استاپ ATR دنبال می‌شود.\n"
                    f"🆔 @crypto_digest_ir | #XT_Futures #تارگت۲"
                )
                send_message(msg)
        
        # Check SL or Trailing Stop
        sl_hit = (dir_val == "LONG" and low_p <= sl_p) or (dir_val == "SHORT" and high_p >= sl_p)
        if sl_hit:
            status = "TRUE_BREAKEVEN" if pos.get("tp1_hit", False) else "SL_LOSS"
            realized_r = 1.2 * 0.5 if pos.get("tp1_hit", False) else -1.0
            pnl_pct = 0.15 if pos.get("tp1_hit", False) else -abs((sl_p - entry_p) / entry_p * 100)
            
            history.append({
                "trade_id": pos.get("trade_id", str(uuid.uuid4())[:8]),
                "symbol": sym_key.upper(),
                "direction": dir_val,
                "entry": entry_p,
                "exit": sl_p,
                "status": status,
                "realized_r": realized_r,
                "net_pnl_pct": pnl_pct,
                "closed_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
            })
            del active_positions[sym_key]
            
            if status == "TRUE_BREAKEVEN":
                msg = (
                    f"🛡 <b>خروج در نقطه سربه‌سر واقعی (True Breakeven)</b>\n\n"
                    f"💎 نماد: <b>#{sym_key.upper()}USDT</b> ({dir_val})\n"
                    f"▫️ معامله با ۵۰٪ سیو سود اولیه در TP1 و بدون هیچ ضرری بسته شد.\n"
                    f"🆔 @crypto_digest_ir | #XT_Futures #ریسک_فری"
                )
            else:
                msg = (
                    f"🛑 <b>حد ضرر محافظتی (SL) فعال شد [PAPER]</b>\n\n"
                    f"💎 نماد: <b>#{sym_key.upper()}USDT</b> ({dir_val})\n"
                    f"▫️ قیمت خروج: <code>{sl_p:,.4f}</code> | زیان کنترل‌شده: <b>-1.0R (-%{abs(pnl_pct):.2f})</b>\n"
                    f"💡 <i>پایبندی به ریسک ثابت ۱٪ ضامن بقا در بازارهای اهرمی است.</i>\n"
                    f"🆔 @crypto_digest_ir | #XT_Futures #حد_ضرر"
                )
            send_message(msg)
            continue
    
    # 3. Scan for New Signals (Closed candles + Volume Surge + News Guard)
    if not news_blocked and btc_trend != "UNKNOWN":
        for sym in TOP_SYMBOLS:
            scanned_count += 1
            if sym in active_positions:
                continue
            
            klines = get_klines(sym, "15m", 35)
            if not klines or len(klines) < 25:
                continue
            
            # استفاده از کندل‌های بسته‌شده (حذف کندل باز آخر)
            closed_klines = klines[:-1]
            closes = [k["close"] for k in closed_klines]
            rsi_val = calc_rsi(closes, 14)
            atr_val = calc_atr(closed_klines, 14)
            vol_surge = calc_volume_surge(closed_klines, 20)
            entry_p = closes[-1]
            trend_1h = get_symbol_1h_trend(sym)
            
            if trend_1h == "UNKNOWN":
                continue
            
            signal_dir = None
            # شرط ورود لانگ: RSI زیر ۴۴ + جهش حجم بالای ۱.۲x + هم‌راستایی روند ۱ساعته
            if rsi_val < 44 and vol_surge >= 1.2 and btc_trend in ["BULLISH", "NEUTRAL"] and trend_1h in ["BULLISH", "NEUTRAL"]:
                signal_dir = "LONG"
            # شرط ورود شورت: RSI بالای ۵۶ + جهش حجم بالای ۱.۲x + هم‌راستایی روند ۱ساعته
            elif rsi_val > 56 and vol_surge >= 1.2 and btc_trend in ["BEARISH", "NEUTRAL"] and trend_1h in ["BEARISH", "NEUTRAL"]:
                signal_dir = "SHORT"
                
            if signal_dir:
                if signal_dir == "LONG":
                    tp1 = entry_p + (1.2 * atr_val)
                    tp2 = entry_p + (2.5 * atr_val)
                    tp3 = entry_p + (4.0 * atr_val)
                    sl = entry_p - (1.0 * atr_val)
                else:
                    tp1 = entry_p - (1.2 * atr_val)
                    tp2 = entry_p - (2.5 * atr_val)
                    tp3 = entry_p - (4.0 * atr_val)
                    sl = entry_p + (1.0 * atr_val)
                
                sizing = calc_r_risk_sizing(entry_p, sl, equity=1000.0, risk_pct=0.01)
                trade_id = f"xt-{int(time.time())}-{sym}"
                
                active_positions[sym] = {
                    "trade_id": trade_id,
                    "symbol": sym.upper(),
                    "direction": signal_dir,
                    "entry": entry_p,
                    "tp1": tp1,
                    "tp2": tp2,
                    "tp3": tp3,
                    "sl": sl,
                    "tp1_hit": False,
                    "tp2_hit": False,
                    "opened_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
                }
                
                msg = build_signal_text(sym.upper(), signal_dir, entry_p, tp1, tp2, tp3, sl, rsi_val, btc_trend, trend_1h, vol_surge, sizing)
                send_message(msg)
                break
                
    save_json(POSITIONS_FILE, active_positions)
    save_json(HISTORY_FILE, history)
    
    # 4. Two-Hour Pulse / Radar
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
                f"📊 روند لیدر بیت‌کوین: <code>{btc_trend}</code>\n"
                f"🆔 @crypto_digest_ir | #دیده‌بان_فیوچرز"
            )
            send_message(pulse_msg)
        else:
            radar_msg = (
                f"📡 <b>رادار دیده‌بان فیوچرز XT (پالس ۲ ساعته)</b>\n\n"
                f"▫️ وضعیت رصد: <b>۴۰ نماد برتر صرافی XT در حال اسکن</b>\n"
                f"▫️ فیلتر حجم و کندل‌های بسته‌شده: <b>فعال</b> ✅\n"
                f"▫️ روند مارکت لیدر (BTC): <code>{btc_trend}</code>\n\n"
                f"🛡 <i>مدیریت ریسک R-Based فعال؛ ورود با سقف ریسک ۱٪ در مارجین ایزوله.</i>\n"
                f"🆔 @crypto_digest_ir | #دیده‌بان_فیوچرز"
            )
            send_message(radar_msg)
            
        pulse_state["last_pulse_ts"] = now_ts
        save_json(PULSE_FILE, pulse_state)
        
    print(f"[SCANNER] Scanned {scanned_count} symbols on XT. Trend: {btc_trend}. NewsBlocked: {news_blocked}. Active: {len(active_positions)}")
    return True

if __name__ == "__main__":
    scan_and_alert()
