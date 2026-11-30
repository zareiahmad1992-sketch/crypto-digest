import os
import json
import requests
import time
from datetime import datetime, timezone, timedelta
from telegram_utils import send_telegram_msg, create_signal_keyboard
from indicators import get_economic_calendar

ACTIVE_FILE = "data/active_positions.json"
HISTORY_FILE = "data/futures_history.json"
STATE_FILE = "data/pulse_state.json"

TOP_40_SYMBOLS = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT", "AVAXUSDT",
    "SUIUSDT", "LINKUSDT", "NEARUSDT", "TONUSDT", "APTUSDT", "SHIBUSDT", "PEPEUSDT", "WIFUSDT",
    "DOTUSDT", "LTCUSDT", "BCHUSDT", "UNIUSDT", "AAVEUSDT", "INJUSDT", "FETUSDT", "RENDERUSDT",
    "TIAUSDT", "SEIUSDT", "ARBUSDT", "OPUSDT", "POLUSDT", "FTMUSDT", "ICPUSDT", "XLMUSDT",
    "TRXUSDT", "ETCUSDT", "STXUSDT", "FILUSDT", "ATOMUSDT", "ONDOUSDT", "GALAUSDT", "PENDLEUSDT"
]

def load_state() -> dict:
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"last_pulse_ts": 0, "last_scoreboard_date": ""}

def save_state(state: dict):
    os.makedirs("data", exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)

def load_active_positions() -> dict:
    if not os.path.exists(ACTIVE_FILE):
        return {}
    try:
        with open(ACTIVE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                if "positions" in data and isinstance(data["positions"], list):
                    return {p["symbol"]: p for p in data["positions"] if "symbol" in p}
                return data
            elif isinstance(data, list):
                return {p["symbol"]: p for p in data if "symbol" in p}
    except Exception as e:
        print(f"[POSITIONS] Load error: {e}")
    return {}

def save_active_positions(positions: dict):
    os.makedirs("data", exist_ok=True)
    with open(ACTIVE_FILE, "w", encoding="utf-8") as f:
        json.dump(positions, f, indent=2, ensure_ascii=False)

def append_history(trade_record: dict):
    os.makedirs("data", exist_ok=True)
    history = []
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    history = data
                elif isinstance(data, dict):
                    history = data.get("trades", data.get("history", []))
        except Exception:
            history = []
    history.append(trade_record)
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, indent=2, ensure_ascii=False)

def get_xt_klines(symbol: str, interval="15m", limit=60) -> list:
    base = symbol.lower().replace("usdt", "")
    url = f"https://fapi.xt.com/future/market/v1/public/q/kline?symbol={base}_usdt&interval={interval}&limit={limit}"
    try:
        r = requests.get(url, timeout=10).json()
        if r.get("rc") == 0 and r.get("result"):
            return r["result"]
    except Exception as e:
        print(f"[XT API] Kline error for {symbol}: {e}")
    return []

def get_xt_price(symbol: str) -> float:
    klines = get_xt_klines(symbol, interval="1m", limit=1)
    if klines:
        return float(klines[-1]["c"])
    return 0.0

def calculate_ema(prices: list, period: int) -> float:
    if len(prices) < period:
        return 0.0
    multiplier = 2 / (period + 1)
    ema = sum(prices[:period]) / period
    for p in prices[period:]:
        ema = (p - ema) * multiplier + ema
    return ema

def calculate_rsi(prices: list, period=14) -> float:
    if len(prices) <= period:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(prices)):
        diff = prices[i] - prices[i - 1]
        if diff >= 0:
            gains.append(diff)
            losses.append(0.0)
        else:
            gains.append(0.0)
            losses.append(abs(diff))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))

def get_btc_trend() -> str:
    klines = get_xt_klines("BTCUSDT", interval="1h", limit=55)
    if not klines or len(klines) < 50:
        return "NEUTRAL"
    closes = [float(k["c"]) for k in klines]
    ema50 = calculate_ema(closes, 50)
    current_p = closes[-1]
    if current_p > ema50 * 1.002:
        return "BULLISH"
    elif current_p < ema50 * 0.998:
        return "BEARISH"
    return "NEUTRAL"

def manage_open_positions(active: dict):
    updated_active = {}
    now_utc = datetime.now(timezone.utc).isoformat()
    
    for sym, pos in active.items():
        curr_p = get_xt_price(sym)
        if curr_p <= 0:
            updated_active[sym] = pos
            continue
            
        side = pos["side"]
        entry = float(pos["entry"])
        tp1 = float(pos["tp1"])
        tp2 = float(pos["tp2"])
        sl = float(pos["sl"])
        stage = pos.get("stage", 1)
        
        closed = False
        outcome = ""
        pnl = 0.0
        
        if side == "LONG":
            if stage == 1 and curr_p >= tp1:
                pos["stage"] = 2
                pos["sl"] = entry
                send_telegram_msg(
                    f"🎯 <b>تارگت اول تاچ شد: #{sym}</b>\n"
                    f"🟢 <b>سود مرحله اول:</b> +{((tp1 - entry)/entry)*100:.2f}%\n"
                    f"🛡 <b>اقدام هوشمند:</b> ۵۰٪ سیو سود شد و استاپ به نقطه ورود منتقل شد (Risk-Free)."
                )
                updated_active[sym] = pos
                continue
            elif stage == 2 and curr_p >= tp2:
                closed = True
                outcome = "WIN_TP2"
                pnl = ((tp2 - entry) / entry) * 100
                send_telegram_msg(
                    f"🔥 <b>تارگت نهایی تاچ شد: #{sym}</b>\n"
                    f"🏆 <b>سود کل معامله:</b> <b>+{pnl:.2f}%</b> (بدون اهرم)\n"
                    f"🏁 پوزیشن با موفقیت کامل بسته شد."
                )
            elif curr_p <= sl:
                closed = True
                if stage == 2:
                    outcome = "RISK_FREE"
                    pnl = 0.0
                    send_telegram_msg(f"🛡 <b>خروج در نقطه سر‌به‌سر: #{sym}</b>\nمابقی پوزیشن در نقطه ورود بسته شد.")
                else:
                    outcome = "LOSS"
                    pnl = ((sl - entry) / entry) * 100
                    send_telegram_msg(f"🛑 <b>استاپ‌لاس فعال شد: #{sym}</b>\nدرصد نتیجه: <b>{pnl:.2f}%</b>")
                    
        elif side == "SHORT":
            if stage == 1 and curr_p <= tp1:
                pos["stage"] = 2
                pos["sl"] = entry
                send_telegram_msg(
                    f"🎯 <b>تارگت اول تاچ شد: #{sym}</b>\n"
                    f"🟢 <b>سود مرحله اول:</b> +{((entry - tp1)/entry)*100:.2f}%\n"
                    f"🛡 <b>اقدام هوشمند:</b> ۵۰٪ سیو سود شد و استاپ به نقطه ورود منتقل شد."
                )
                updated_active[sym] = pos
                continue
            elif stage == 2 and curr_p <= tp2:
                closed = True
                outcome = "WIN_TP2"
                pnl = ((entry - tp2) / entry) * 100
                send_telegram_msg(
                    f"🔥 <b>تارگت نهایی تاچ شد: #{sym}</b>\n"
                    f"🏆 <b>سود کل معامله:</b> <b>+{pnl:.2f}%</b>\n"
                    f"🏁 پوزیشن با موفقیت کامل بسته شد."
                )
            elif curr_p >= sl:
                closed = True
                if stage == 2:
                    outcome = "RISK_FREE"
                    pnl = 0.0
                    send_telegram_msg(f"🛡 <b>خروج در نقطه سر‌به‌سر: #{sym}</b>\nمابقی معامله در نقطه ورود بسته شد.")
                else:
                    outcome = "LOSS"
                    pnl = ((entry - sl) / entry) * 100
                    send_telegram_msg(f"🛑 <b>استاپ‌لاس فعال شد: #{sym}</b>\nدرصد نتیجه: <b>{pnl:.2f}%</b>")

        if closed:
            pos["exit_price"] = curr_p
            pos["exit_time"] = now_utc
            pos["outcome"] = outcome
            pos["pnl_pct"] = round(pnl, 2)
            append_history(pos)
        else:
            updated_active[sym] = pos

    save_active_positions(updated_active)

def scan_and_generate_signals(active: dict):
    _, is_freeze, freeze_reason = get_economic_calendar()
    if is_freeze:
        print(f"[NEWS FILTER] Trading frozen due to high impact news: {freeze_reason}")
        return

    btc_trend = get_btc_trend()
    print(f"[SCANNER] Current BTC Trend: {btc_trend}")
    
    scanned_count = 0
    for sym in TOP_40_SYMBOLS:
        if sym in active:
            continue
            
        klines = get_xt_klines(sym, interval="15m", limit=55)
        if not klines or len(klines) < 50:
            continue
            
        scanned_count += 1
        closes = [float(k["c"]) for k in klines]
        rsi = calculate_rsi(closes, 14)
        ema50 = calculate_ema(closes, 50)
        curr_p = closes[-1]
        
        signal = None
        # استراتژی پولبک و مومنتوم در جهت روند ماکرو
        if btc_trend in ["BULLISH", "NEUTRAL"] and curr_p > ema50 * 0.998 and 30 <= rsi <= 45:
            entry = curr_p
            sl = entry * 0.982
            tp1 = entry * 1.018
            tp2 = entry * 1.036
            signal = {"symbol": sym, "side": "LONG", "entry": entry, "tp1": tp1, "tp2": tp2, "sl": sl}
            
        elif btc_trend in ["BEARISH", "NEUTRAL"] and curr_p < ema50 * 1.002 and 55 <= rsi <= 70:
            entry = curr_p
            sl = entry * 1.018
            tp1 = entry * 0.982
            tp2 = entry * 0.964
            signal = {"symbol": sym, "side": "SHORT", "entry": entry, "tp1": tp1, "tp2": tp2, "sl": sl}
            
        if signal:
            side_fa = "خرید (LONG 🟢)" if signal["side"] == "LONG" else "فروش (SHORT 🔴)"
            post = (
                f"⚡️ <b>سیگنال جدید فیوچرز XT.com</b>\n"
                f"💎 <b>ارز:</b> #{signal['symbol']}\n"
                f"🧭 <b>جهت:</b> <b>{side_fa}</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"📥 <b>نقطه ورود:</b> <code>${signal['entry']:,.4f}</code>\n"
                f"🎯 <b>تارگت اول (TP1):</b> <code>${signal['tp1']:,.4f}</code> (+1.8%)\n"
                f"🔥 <b>تارگت دوم (TP2):</b> <code>${signal['tp2']:,.4f}</code> (+3.6%)\n"
                f"🛑 <b>حد ضرر (SL):</b> <code>${signal['sl']:,.4f}</code> (-1.8%)\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"⚖️ <b>اهرم پیشنهادی:</b> کراس 5X تا 10X\n"
                f"💡 <i>با تاچ تارگت اول، ۵۰٪ حجم بسته و استاپ به نقطه ورود منتقل می‌شود.</i>"
            )
            kb = create_signal_keyboard(signal["symbol"])
            send_telegram_msg(post, reply_markup=kb)
            
            signal["entry_time"] = datetime.now(timezone.utc).isoformat()
            signal["stage"] = 1
            active[sym] = signal
            save_active_positions(active)
            print(f"[SIGNAL] Emitted: {signal['symbol']} {signal['side']}")

    print(f"[SCANNER] Successfully scanned {scanned_count} symbols.")

def send_2hour_pulse_report(active: dict, is_manual: bool = False):
    tehran_tz = timezone(timedelta(hours=3, minutes=30))
    now = datetime.now(tehran_tz)
    
    pos_lines = []
    for sym, pos in active.items():
        curr_p = get_xt_price(sym)
        entry = float(pos["entry"])
        side = pos["side"]
        if curr_p > 0:
            diff = ((curr_p - entry)/entry)*100 if side == "LONG" else ((entry - curr_p)/entry)*100
            em = "🟢" if diff >= 0 else "🔴"
            pos_lines.append(f"• #{sym} ({side}): ${curr_p:,.4f} ({em} <b>{diff:+.2f}%</b>)")

    if pos_lines:
        status_text = "📊 <b>سود/زیان شناور معاملات زنده:</b>\n" + "\n".join(pos_lines)
    else:
        btc_p = get_xt_price("BTCUSDT")
        eth_p = get_xt_price("ETHUSDT")
        sol_p = get_xt_price("SOLUSDT")
        status_text = (
            f"📊 <b>وضعیت لحظه‌ای ارزهای اصلی (XT):</b>\n"
            f"• <b>BTC/USDT:</b> ${btc_p:,.2f}\n"
            f"• <b>ETH/USDT:</b> ${eth_p:,.2f}\n"
            f"• <b>SOL/USDT:</b> ${sol_p:,.2f}\n"
            f"• <i>در حال حاضر موقعیت باز فعالی نیست (اسکنر هر ۱۰ دقیقه فعال است).</i>"
        )
    
    title = "⚡️ <b>گزارش لایو پایش بازار فیوچرز</b>" if is_manual else "⏱ <b>گزارش نبض ۲ ساعته بازار فیوچرز</b>"
    
    pulse_msg = (
        f"{title}\n"
        f"🗓 <i>ساعت {now.strftime('%H:%M')} به وقت تهران</i>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"{status_text}\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🛡 <i>سیستم مدیریت ریسک خودکار و فیلتر روند فعال هستند.</i>"
    )
    send_telegram_msg(pulse_msg)

def send_nightly_scoreboard():
    tehran_tz = timezone(timedelta(hours=3, minutes=30))
    now = datetime.now(tehran_tz)
    today_str = now.strftime("%Y-%m-%d")
    
    history = []
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                history = data if isinstance(data, list) else data.get("trades", [])
        except Exception:
            pass

    today_trades = [t for t in history if str(t.get("exit_time", "")).startswith(today_str)]
    total_pnl = sum(float(t.get("pnl_pct", 0.0)) for t in today_trades)
    wins = len([t for t in today_trades if "WIN" in str(t.get("outcome", ""))])
    losses = len([t for t in today_trades if "LOSS" in str(t.get("outcome", ""))])
    be = len([t for t in today_trades if "RISK_FREE" in str(t.get("outcome", ""))])
    
    pnl_em = "🟢" if total_pnl >= 0 else "🔴"
    
    board = (
        f"🏆 <b>کارنامه و بیلان شبانه معاملات فیوچرز</b>\n"
        f"🗓 <i>تاریخ: {now.strftime('%Y/%m/%d')} — ساعت ۲۱:۳۰</i>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🔢 <b>تعداد تریدهای بسته شده امروز:</b> {len(today_trades)}\n"
        f"🎯 <b>تارگت‌های موفق:</b> {wins}\n"
        f"🛡 <b>خروج ریسک‌فری (بدون ضرر):</b> {be}\n"
        f"🛑 <b>استاپ‌لاس‌ها:</b> {losses}\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"{pnl_em} <b>برایند سود/زیان امروز:</b> <b>{total_pnl:+.2f}%</b> (خالص بدون اهرم)\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"✨ <i>تمام معاملات بر اساس دیتای رسمی XT.com شفاف‌سازی شده‌اند.</i>"
    )
    send_telegram_msg(board, pin=True)
    print("[SCOREBOARD] Nightly scoreboard sent and pinned.")

def main():
    tehran_tz = timezone(timedelta(hours=3, minutes=30))
    now = datetime.now(tehran_tz)
    today_str = now.strftime("%Y-%m-%d")
    hour = now.hour
    now_ts = int(time.time())
    
    # تشخیص اجرای دستی
    event_name = os.getenv("GITHUB_EVENT_NAME", "")
    is_manual = (event_name == "workflow_dispatch")
    
    state = load_state()
    
    active = load_active_positions()
    manage_open_positions(active)
    active = load_active_positions()
    scan_and_generate_signals(active)
    
    # کارنامه شبانه ساعت ۲۱:۳۰ تا ۲۲:۳۰
    if (hour == 21 and now.minute >= 25) or (hour == 22 and now.minute <= 10):
        if state.get("last_scoreboard_date") != today_str:
            send_nightly_scoreboard()
            state["last_scoreboard_date"] = today_str
            save_state(state)
            
    # گزارش نبض (در اجرای دستی حتما ارسال می‌شود، در حالت خودکار هر ۲ ساعت)
    last_pulse = state.get("last_pulse_ts", 0)
    if is_manual or (now_ts - last_pulse) >= (110 * 60):
        send_2hour_pulse_report(active, is_manual=is_manual)
        state["last_pulse_ts"] = now_ts
        save_state(state)

if __name__ == "__main__":
    main()
