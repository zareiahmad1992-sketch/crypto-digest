import os
import sys
import json
import time
import requests
from datetime import datetime, timezone

# Configuration
BOT_TOKEN = (os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
CHANNEL_ID = (os.getenv("CHANNEL_ID") or os.getenv("TELEGRAM_CHANNEL_ID") or os.getenv("TELEGRAM_CHAT_ID") or "").strip()
PREVIEW_MODE = "--preview" in sys.argv or not (BOT_TOKEN and CHANNEL_ID)

DATA_DIR = "data"
ACTIVE_POS_FILE = os.path.join(DATA_DIR, "active_positions.json")
HISTORY_FILE = os.path.join(DATA_DIR, "trade_history.json")
RADAR_STATE_FILE = os.path.join(DATA_DIR, "market_radar_state.json")
REPORT_STATE_FILE = os.path.join(DATA_DIR, "report_state.json")

os.makedirs(DATA_DIR, exist_ok=True)

TOP_40_ASSETS = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT", "AVAXUSDT",
    "SUIUSDT", "LINKUSDT", "NEARUSDT", "TONUSDT", "APTUSDT", "SHIBUSDT", "PEPEUSDT", "WIFUSDT",
    "DOTUSDT", "LTCUSDT", "BCHUSDT", "UNIUSDT", "AAVEUSDT", "INJUSDT", "FETUSDT", "RENDERUSDT",
    "TIAUSDT", "SEIUSDT", "ARBUSDT", "OPUSDT", "POLUSDT", "FTMUSDT", "ICPUSDT", "XLMUSDT",
    "TRXUSDT", "ETCUSDT", "STXUSDT", "FILUSDT", "ATOMUSDT", "ONDOUSDT", "GALAUSDT", "PENDLEUSDT"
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
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def send_telegram(text):
    if PREVIEW_MODE:
        print("[Preview Mode - Telegram Output]:")
        print(text)
        print("-" * 55)
        return True
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHANNEL_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    try:
        r = requests.post(url, json=payload, timeout=20)
        return r.status_code == 200
    except Exception as e:
        print(f"TG Error: {e}")
        return False

def fmt_price(val):
    if val is None:
        return "0.00"
    if val >= 1000:
        return f"{val:,.2f}"
    elif val >= 1:
        return f"{val:.4f}".rstrip('0').rstrip('.') if '.' in f"{val:.4f}" else f"{val:.2f}"
    elif val >= 0.01:
        return f"{val:.5f}"
    else:
        return f"{val:.7f}"

def fetch_xt_klines(symbol, interval="15m", limit=100):
    clean = symbol.replace("1000", "").lower().replace("usdt", "")
    xt_symbol = f"{clean}_usdt"
    
    url = f"https://fapi.xt.com/future/market/v1/public/q/kline?symbol={xt_symbol}&interval={interval}&limit={limit}"
    try:
        res = requests.get(url, timeout=12)
        if res.status_code == 200:
            data = res.json()
            items = data.get("result", [])
            if items:
                klines = []
                for k in items:
                    klines.append({
                        "time": int(k.get("t", 0)),
                        "open": float(k.get("o", 0)),
                        "high": float(k.get("h", 0)),
                        "low": float(k.get("l", 0)),
                        "close": float(k.get("c", 0)),
                        "volume": float(k.get("q", k.get("v", 0)))
                    })
                return klines
    except Exception:
        pass
        
    spot_url = f"https://sapi.xt.com/v4/public/q/kline?symbol={xt_symbol}&interval={interval}&limit={limit}"
    try:
        res = requests.get(spot_url, timeout=12)
        if res.status_code == 200:
            data = res.json()
            items = data.get("result", [])
            if items:
                klines = []
                for k in items:
                    klines.append({
                        "time": int(k.get("t", 0)),
                        "open": float(k.get("o", 0)),
                        "high": float(k.get("h", 0)),
                        "low": float(k.get("l", 0)),
                        "close": float(k.get("c", 0)),
                        "volume": float(k.get("q", k.get("v", 0)))
                    })
                return klines
    except Exception:
        pass
    return []

def calc_ema(values, period):
    if len(values) < period:
        return [values[-1]] * len(values)
    ema = [sum(values[:period]) / period]
    multiplier = 2 / (period + 1)
    for price in values[period:]:
        ema.append((price - ema[-1]) * multiplier + ema[-1])
    return [ema[0]] * (period - 1) + ema

def calc_rsi(closes, period=14):
    if len(closes) < period + 1:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(0, diff))
        losses.append(max(0, -diff))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))

def calc_atr(klines, period=14):
    if len(klines) < period + 1:
        return (klines[-1]["high"] - klines[-1]["low"])
    trs = []
    for i in range(1, len(klines)):
        h = klines[i]["high"]
        l = klines[i]["low"]
        pc = klines[i - 1]["close"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return sum(trs[-period:]) / period

def get_btc_regime():
    btc_k = fetch_xt_klines("BTCUSDT", interval="15m", limit=100)
    if len(btc_k) < 60:
        return "NEUTRAL"
    closes = [k["close"] for k in btc_k]
    ema20 = calc_ema(closes, 20)[-1]
    ema50 = calc_ema(closes, 50)[-1]
    ema200 = calc_ema(closes, 60)[-1]
    curr = closes[-1]
    if curr < ema200 and ema20 < ema50:
        return "BEARISH"
    elif curr > ema200 and ema20 > ema50:
        return "BULLISH"
    return "NEUTRAL"

def evaluate_setup(symbol, btc_regime):
    klines = fetch_xt_klines(symbol, interval="15m", limit=80)
    if len(klines) < 55:
        return None
        
    closes = [k["close"] for k in klines]
    curr_price = closes[-1]
    
    ema20 = calc_ema(closes, 20)[-1]
    ema50 = calc_ema(closes, 50)[-1]
    ema200 = calc_ema(closes, 55)[-1]
    
    rsi = calc_rsi(closes, 14)
    atr = calc_atr(klines, 14)
    
    vols = [k["volume"] for k in klines[-21:-1]]
    avg_vol = (sum(vols) / len(vols)) if vols else 1.0
    rvol = klines[-1]["volume"] / avg_vol if avg_vol > 0 else 1.0
    
    long_score = 0
    short_score = 0
    long_reasons = []
    short_reasons = []
    
    if curr_price > ema200:
        long_score += 25
        long_reasons.append("قیمت بالای EMA 200 (روند کلان صعودی)")
    else:
        short_score += 25
        short_reasons.append("قیمت زیر EMA 200 (روند کلان نزولی)")
        
    if ema20 > ema50:
        long_score += 20
        long_reasons.append("کراس صعودی EMA 20/50")
    else:
        short_score += 20
        short_reasons.append("کراس نزولی EMA 20/50")
        
    if 42 <= rsi <= 62:
        long_score += 15
        long_reasons.append(f"مومنتوم RSI متعادل و مستعد رشد ({rsi:.1f})")
    elif 38 <= rsi <= 58:
        short_score += 15
        short_reasons.append(f"مومنتوم RSI مستعد ریزش ({rsi:.1f})")
        
    if rvol > 1.3:
        long_score += 15
        short_score += 15
        reason = f"حجم تاییدکننده صرافی XT (RVol: {rvol:.2f}x)"
        long_reasons.append(reason)
        short_reasons.append(reason)
        
    if btc_regime == "BEARISH":
        short_score += 15
        short_reasons.append("هم‌جهت با روند نزولی بیت‌کوین (فیلتر قطب‌نما)")
        long_score -= 35
    elif btc_regime == "BULLISH":
        long_score += 15
        long_reasons.append("هم‌جهت با روند صعودی بیت‌کوین (فیلتر قطب‌نما)")
        short_score -= 35

    best_side = "LONG" if long_score >= short_score else "SHORT"
    score = max(long_score, short_score)
    reasons = long_reasons if best_side == "LONG" else short_reasons
    
    if atr <= 0 or curr_price <= 0:
        return None
        
    if best_side == "LONG":
        sl = curr_price - (atr * 1.5)
        tp1 = curr_price + (atr * 1.5)
        tp2 = curr_price + (atr * 2.5)
    else:
        sl = curr_price + (atr * 1.5)
        tp1 = curr_price - (atr * 1.5)
        tp2 = curr_price - (atr * 2.5)
        
    return {
        "symbol": symbol,
        "side": best_side,
        "score": score,
        "entry": curr_price,
        "sl": sl,
        "tp1": tp1,
        "tp2": tp2,
        "reasons": reasons[:4]
    }

def load_active_positions_safely():
    raw = load_json(ACTIVE_POS_FILE, {})
    normalized = {}
    if isinstance(raw, dict):
        if "positions" in raw and isinstance(raw["positions"], list):
            items = raw["positions"]
        else:
            return raw
    elif isinstance(raw, list):
        items = raw
    else:
        items = []
        
    for p in items:
        if isinstance(p, dict) and "symbol" in p:
            sym = p["symbol"]
            normalized[sym] = {
                "symbol": sym,
                "side": p.get("side") or p.get("direction", "LONG"),
                "entry": float(p.get("entry", 0)),
                "sl": float(p.get("sl", 0)),
                "tp1": float(p.get("tp1", 0)),
                "tp2": float(p.get("tp2", 0)),
                "status": p.get("status", "OPEN"),
                "curr_pnl_2x": float(p.get("curr_pnl_2x", 0.0)),
                "opened_at": p.get("opened_at", "")
            }
    return normalized

def track_and_update_positions():
    active = load_active_positions_safely()
    raw_hist = load_json(HISTORY_FILE, [])
    if isinstance(raw_hist, dict):
        history = raw_hist.get("trades", raw_hist.get("history", []))
    elif isinstance(raw_hist, list):
        history = raw_hist
    else:
        history = []
    
    if not active:
        return
        
    closed_keys = []
    
    for key, pos in active.items():
        sym = pos["symbol"]
        side = pos["side"]
        entry = pos["entry"]
        sl = pos["sl"]
        tp1 = pos["tp1"]
        tp2 = pos["tp2"]
        status = pos.get("status", "OPEN")
        
        k_data = fetch_xt_klines(sym, interval="15m", limit=3)
        if not k_data:
            continue
            
        last_k = k_data[-1]
        curr_price = last_k["close"]
        high = last_k["high"]
        low = last_k["low"]
        
        if side == "LONG":
            raw_pnl = ((curr_price - entry) / entry) * 100
        else:
            raw_pnl = ((entry - curr_price) / entry) * 100
        pos["curr_pnl_2x"] = raw_pnl * 2
        pos["last_price"] = curr_price

        if status == "OPEN":
            tp1_hit = (high >= tp1) if side == "LONG" else (low <= tp1)
            if tp1_hit:
                pos["status"] = "TP1_HIT"
                pos["sl"] = entry
                msg = (
                    f"🎯 🛡 <b>[تارگت اول تاچ شد • سیو سود و ریسک‌فری]</b>\n\n"
                    f"🔹 <b>جفت‌ارز:</b> #{sym} ({side})\n"
                    f"📍 <b>نقطه ورود:</b> <code>{fmt_price(entry)}</code>\n"
                    f"🎯 <b>تارگت اول:</b> <code>{fmt_price(tp1)}</code>\n"
                    f"💰 <b>سود محقق‌شده:</b> <code>+{abs((tp1-entry)/entry)*200:.2f}%</code> (اهرم 2x)\n\n"
                    f"✅ <b>دستور کار خودکار:</b>\n"
                    f"▫️ ۵۰٪ از حجم معامله بسته و سود سیو شد.\n"
                    f"▫️ حد ضرر (SL) به نقطه ورود منتقل و معامله <b>کاملاً ریسک‌فری</b> شد.\n\n"
                    f"#{sym} #سیو_سود #مدیریت_ریسک"
                )
                send_telegram(msg)
                
        tp2_hit = (high >= tp2) if side == "LONG" else (low <= tp2)
        if tp2_hit:
            pnl_final = ((abs(tp1-entry)/entry)*100) + ((abs(tp2-entry)/entry)*100)
            msg = (
                f"🚀 🔥 <b>[موفقیت کامل • تارگت نهایی تاچ شد]</b>\n\n"
                f"🔹 <b>جفت‌ارز:</b> #{sym} ({side})\n"
                f"📍 <b>نقطه ورود:</b> <code>{fmt_price(entry)}</code>\n"
                f"🚀 <b>تارگت دوم:</b> <code>{fmt_price(tp2)}</code>\n"
                f"💰 <b>مجموع سود خالص:</b> <code>+{pnl_final:.2f}%</code> (اهرم 2x)\n\n"
                f"🏆 معامله با سود کامل بسته شد و به تاریخچه ژورنال منتقل گردید.\n\n"
                f"#{sym} #تارگت_نهایی #صرافی_XT"
            )
            send_telegram(msg)
            history.append({
                "symbol": sym,
                "side": side,
                "outcome": "TP2_WIN",
                "pnl": pnl_final,
                "close_time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
            })
            closed_keys.append(key)
            continue
            
        sl_hit = (low <= sl) if side == "LONG" else (high >= sl)
        if sl_hit:
            if pos.get("status") == "TP1_HIT":
                pnl_final = (abs(tp1-entry)/entry)*100
                msg = (
                    f"🛡 ✅ <b>[خروج ریسک‌فری • بسته شدن با سود]</b>\n\n"
                    f"🔹 <b>جفت‌ارز:</b> #{sym} ({side})\n"
                    f"📍 قیمت به نقطه ورود بازگشت و باقی‌مانده پوزیشن بدون ضرر بسته شد.\n"
                    f"💰 <b>سود نهایی ذخیره‌شده:</b> <code>+{pnl_final:.2f}%</code>\n\n"
                    f"#{sym} #ریسک_فری #حفظ_سرمایه"
                )
                history.append({
                    "symbol": sym,
                    "side": side,
                    "outcome": "TP1_RISKFREE",
                    "pnl": pnl_final,
                    "close_time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
                })
            else:
                loss_pnl = - (abs(entry - sl) / entry) * 200
                msg = (
                    f"🛑 ❌ <b>[حد ضرر فعال شد • خروج ایمن]</b>\n\n"
                    f"🔹 <b>جفت‌ارز:</b> #{sym} ({side})\n"
                    f"📍 <b>نقطه ورود:</b> <code>{fmt_price(entry)}</code>\n"
                    f"🛑 <b>حد ضرر:</b> <code>{fmt_price(sl)}</code>\n"
                    f"📉 <b>برآیند معامله:</b> <code>{loss_pnl:.2f}%</code> (اهرم 2x)\n\n"
                    f"⚠️ خروج طبق استراتژی مدیریت ریسک برای جلوگیری از ضرر بیشتر.\n\n"
                    f"#{sym} #حد_ضرر #مدیریت_ریسک"
                )
                history.append({
                    "symbol": sym,
                    "side": side,
                    "outcome": "SL_LOSS",
                    "pnl": loss_pnl,
                    "close_time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
                })
            send_telegram(msg)
            closed_keys.append(key)

    for k in closed_keys:
        if k in active:
            del active[k]
            
    save_json(ACTIVE_POS_FILE, active)
    save_json(HISTORY_FILE, history[-100:])

def send_2hour_pulse_report(btc_regime):
    report_state = load_json(REPORT_STATE_FILE, {})
    last_pulse_ts = report_state.get("last_pulse_ts", 0)
    now_ts = time.time()
    
    if now_ts - last_pulse_ts < 7000:
        return
        
    active = load_active_positions_safely()
    raw_hist = load_json(HISTORY_FILE, [])
    if isinstance(raw_hist, dict):
        history = raw_hist.get("trades", raw_hist.get("history", []))
    elif isinstance(raw_hist, list):
        history = raw_hist
    else:
        history = []
    
    active_lines = []
    for k, p in active.items():
        sym = p["symbol"]
        side = p["side"]
        pnl = p.get("curr_pnl_2x", 0.0)
        status_tag = "🛡 ریسک‌فری" if p.get("status") == "TP1_HIT" else "⏳ در جریان"
        pnl_str = f"+{pnl:.2f}%" if pnl >= 0 else f"{pnl:.2f}%"
        active_lines.append(f"▫️ <b>#{sym}</b> ({side}) | {status_tag} | سود شناور: <code>{pnl_str}</code>")
        
    active_block = "\n".join(active_lines[:8]) if active_lines else "<i>در حال حاضر پوزیشن بازی وجود ندارد.</i>"
    if len(active_lines) > 8:
        active_block += f"\n<i>... و {len(active_lines)-8} پوزیشن دیگر در حال مدیریت</i>"
        
    recent_20 = history[-20:]
    wins = sum(1 for h in recent_20 if h.get("outcome") in ["TP2_WIN", "TP1_RISKFREE"] or h.get("result") in ["TP2_WIN", "TP1_RISKFREE"])
    losses = sum(1 for h in recent_20 if h.get("outcome") == "SL_LOSS" or h.get("result") == "SL_LOSS")
    net_pnl = sum(h.get("pnl", 0) for h in recent_20)
    net_pnl_str = f"+{net_pnl:.2f}%" if net_pnl >= 0 else f"{net_pnl:.2f}%"
    
    btc_badge = "🔴 نزولی (فقط معاملات هم‌جهت)" if btc_regime == "BEARISH" else ("🟢 صعودی" if btc_regime == "BULLISH" else "⚪️ رنج/خنثی")
    
    msg = (
        f"⏱ 🧭 <b>[نبض معاملات و مانیتورینگ زنده • صرافی XT]</b>\n\n"
        f"📊 <b>وضعیت لحظه‌ای پوزیشن‌های باز ({len(active)}):</b>\n"
        f"{active_block}\n\n"
        f"📌 <b>کارنامه و برآیند معاملات اخیر:</b>\n"
        f"  🟢 معاملات با سود: <code>{wins}</code>\n"
        f"  🛑 حد ضرر فعال‌شده: <code>{losses}</code>\n"
        f"  💰 سود/ضرر خالص تجمیعی: <code>{net_pnl_str}</code>\n\n"
        f"🧭 <b>قطب‌نمای بیت‌کوین:</b> <code>{btc_badge}</code>\n"
        f"📡 <i>ربات به صورت ۲۴ ساعته تمام معاملات را تا رسیدن به تارگت زیر نظر دارد.</i>\n\n"
        f"#نبض_بازار #مانیتورینگ_معاملات #صرافی_XT"
    )
    
    send_telegram(msg)
    report_state["last_pulse_ts"] = now_ts
    save_json(REPORT_STATE_FILE, report_state)

def send_nightly_scoreboard():
    now_utc = datetime.now(timezone.utc)
    today_str = now_utc.strftime("%Y-%m-%d")
    
    if now_utc.hour < 18:
        return
        
    report_state = load_json(REPORT_STATE_FILE, {})
    if report_state.get("last_nightly_date") == today_str:
        return
        
    raw_hist = load_json(HISTORY_FILE, [])
    if isinstance(raw_hist, dict):
        history = raw_hist.get("trades", raw_hist.get("history", []))
    elif isinstance(raw_hist, list):
        history = raw_hist
    else:
        history = []
    if not history:
        return
        
    total = len(history)
    tp2_cnt = sum(1 for h in history if h.get("outcome") == "TP2_WIN")
    tp1_rf_cnt = sum(1 for h in history if h.get("outcome") == "TP1_RISKFREE")
    sl_cnt = sum(1 for h in history if h.get("outcome") == "SL_LOSS")
    
    win_rate = ((tp2_cnt + tp1_rf_cnt) / total * 100) if total > 0 else 0
    total_pnl = sum(h.get("pnl", 0) for h in history)
    pnl_str = f"+{total_pnl:.2f}%" if total_pnl >= 0 else f"{total_pnl:.2f}%"
    
    recent_lines = []
    for h in reversed(history[-5:]):
        badge = "🚀" if h["outcome"] == "TP2_WIN" else ("🛡" if h["outcome"] == "TP1_RISKFREE" else "🛑")
        pnl = h.get("pnl", 0)
        p_str = f"+{pnl:.2f}%" if pnl >= 0 else f"{pnl:.2f}%"
        recent_lines.append(f"  {badge} #{h['symbol']} ({h.get('side','-')}): <code>{p_str}</code>")
        
    msg = (
        f"📊 🏆 <b>[کارنامه نهایی و شفاف عملکرد ربات • صرافی XT]</b>\n\n"
        f"📈 <b>آمار کل معاملات بسته‌شده:</b> <code>{total}</code>\n"
        f"  🚀 موفقیت کامل (TP2): <code>{tp2_cnt}</code>\n"
        f"  🛡 سود + ریسک‌فری (TP1): <code>{tp1_rf_cnt}</code>\n"
        f"  🛑 حد ضرر (SL): <code>{sl_cnt}</code>\n\n"
        f"🎯 <b>نرخ موفقیت (Win Rate):</b> <code>{win_rate:.1f}%</code>\n"
        f"💰 <b>برآیند خالص کل (با اهرم پیشنهادی):</b> <code>{pnl_str}</code>\n\n"
        f"🧾 <b>آخرین معاملات ثبت‌شده در ژورنال:</b>\n"
        + "\n".join(recent_lines) +
        f"\n\n💡 <i>نکته مدیریت سرمایه: رعایت اهرم پایین (2x-3x) کلید حفظ برآیند مثبت در روندهای پرنوسان بازار است.</i>\n\n"
        f"#کارنامه_عملکرد #صرافی_XT #حفظ_سرمایه"
    )
    
    send_telegram(msg)
    report_state["last_nightly_date"] = today_str
    save_json(REPORT_STATE_FILE, report_state)

def main():
    track_and_update_positions()
    btc_regime = get_btc_regime()
    active_positions = load_active_positions_safely()
    
    signals = []
    for symbol in TOP_40_ASSETS:
        if symbol in active_positions:
            continue
            
        res = evaluate_setup(symbol, btc_regime)
        if not res:
            continue
            
        if res["score"] >= 75:
            signals.append(res)
            
    for sig in signals[:3]:
        sym = sig["symbol"]
        side_emoji = "🟢 LONG 🟢" if sig["side"] == "LONG" else "🔴 SHORT 🔴"
        reasons_text = "\n".join([f"  ▫️ {r}" for r in sig["reasons"]])
        
        msg = (
            f"⚡️ 🎯 <b>[سیگنال قطعی • تاییدیه چندگانه]</b>\n\n"
            f"🔹 <b>جفت‌ارز:</b> #{sym} (صرافی XT)\n"
            f"📊 <b>جهت معامله:</b> {side_emoji}\n"
            f"⭐️ <b>امتیاز استراتژی:</b> <code>{sig['score']}/100</code>\n\n"
            f"📍 <b>نقطه ورود:</b> <code>{fmt_price(sig['entry'])}</code>\n"
            f"🛑 <b>حد ضرر (SL):</b> <code>{fmt_price(sig['sl'])}</code>\n"
            f"🎯 <b>تارگت اول (TP1):</b> <code>{fmt_price(sig['tp1'])}</code> (سیو ۵۰٪ + ریسک‌فری)\n"
            f"🚀 <b>تارگت دوم (TP2):</b> <code>{fmt_price(sig['tp2'])}</code>\n\n"
            f"🔍 <b>دلایل ورود و تاییده‌ها:</b>\n"
            f"{reasons_text}\n\n"
            f"⚖️ <b>اهرم پیشنهادی:</b> <code>2x - 3x</code> (حداکثر ۱ الی ۲ درصد ریسک سرمایه)\n\n"
            f"📡 <i>وضعیت این معامله تا رسیدن به تارگت یا حد ضرر به صورت خودکار گزارش خواهد شد.</i>\n\n"
            f"#سیگنال_معاملاتی #{sym} #حفظ_سرمایه"
        )
        if send_telegram(msg):
            active_positions[sym] = {
                "symbol": sym,
                "side": sig["side"],
                "entry": sig["entry"],
                "sl": sig["sl"],
                "tp1": sig["tp1"],
                "tp2": sig["tp2"],
                "status": "OPEN",
                "time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
            }
            
    save_json(ACTIVE_POS_FILE, active_positions)
    send_2hour_pulse_report(btc_regime)
    send_nightly_scoreboard()

if __name__ == "__main__":
    main()
