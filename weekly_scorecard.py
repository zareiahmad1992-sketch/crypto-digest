import json
import os
from datetime import datetime, timezone, timedelta
from telegram_utils import send_telegram_msg

HISTORY_FILE = "data/futures_history.json"

def generate_weekly_report():
    tehran_tz = timezone(timedelta(hours=3, minutes=30))
    now_tehran = datetime.now(tehran_tz)
    
    trades = []
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    trades = data
                elif isinstance(data, dict):
                    trades = data.get("trades", data.get("history", []))
        except Exception as e:
            print(f"[WEEKLY] Error loading history: {e}")

    # تفکیک معاملات ۷ روز اخیر
    seven_days_ago = datetime.now(timezone.utc) - timedelta(days=7)
    recent_trades = []
    
    for t in trades:
        exit_time_str = t.get("exit_time") or t.get("timestamp") or t.get("entry_time")
        if exit_time_str:
            try:
                dt = datetime.fromisoformat(exit_time_str)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                if dt >= seven_days_ago:
                    recent_trades.append(t)
            except Exception:
                recent_trades.append(t)
        else:
            recent_trades.append(t)

    total_signals = len(recent_trades)
    tp1_hits = 0
    tp2_hits = 0
    sl_hits = 0
    be_hits = 0
    total_pnl = 0.0
    best_trade = None
    max_pnl = -999.0

    for t in recent_trades:
        outcome = str(t.get("outcome", t.get("result", ""))).upper()
        pnl = float(t.get("pnl_pct", t.get("pnl", 0.0)))
        total_pnl += pnl

        if "TP2" in outcome or outcome == "WIN_TP2":
            tp2_hits += 1
        elif "TP1" in outcome or outcome == "WIN_TP1":
            tp1_hits += 1
        elif "SL" in outcome or outcome == "LOSS":
            sl_hits += 1
        elif "BE" in outcome or "BREAKEVEN" in outcome or outcome == "RISK_FREE":
            be_hits += 1

        if pnl > max_pnl:
            max_pnl = pnl
            best_trade = t

    win_count = tp1_hits + tp2_hits
    completed = win_count + sl_hits + be_hits
    win_rate = (win_count / completed * 100) if completed > 0 else 0.0

    pnl_emoji = "🟢" if total_pnl >= 0 else "🔴"
    best_sym = best_trade.get("symbol", "N/A") if best_trade else "N/A"
    best_gain = f"+{max_pnl:.2f}%" if max_pnl > 0 else f"{max_pnl:.2f}%"

    report = (
        f"📊 <b>کارنامه تجمیعی عملکرد هفتگی کانال</b>\n"
        f"🗓 <i>هفته منتهی به {now_tehran.strftime('%Y/%m/%d')} — ساعت ۲۲:۳۰</i>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🔢 <b>آمار کل موقعیت‌های صادرشده:</b> {total_signals} سیگنال\n"
        f"🎯 <b>تارگت‌های نهایی تاچ‌شده (TP2):</b> {tp2_hits} معامله\n"
        f"⚡️ <b>تارگت‌های اول تاچ‌شده (TP1):</b> {tp1_hits} معامله\n"
        f"🛡 <b>خروج در نقطه سر‌به‌سر (Risk-Free):</b> {be_hits} معامله\n"
        f"🛑 <b>استاپ‌لاس‌های فعال‌شده:</b> {sl_hits} معامله\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🏆 <b>نرخ برد معاملات (Win Rate):</b> <b>{win_rate:.1f}%</b>\n"
        f"{pnl_emoji} <b>بازدهی خالص هفتگی:</b> <b>{total_pnl:+.2f}%</b> (بدون احتساب اهرم)\n"
        f"💎 <b>بهترین ترید هفته:</b> #{best_sym} با بازدهی <b>{best_gain}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"💡 <i>تمامی سیگنال‌ها بر اساس داده‌های لایو صرافی XT.com و با مدیریت ریسک دقیق ثبت شده‌اند.</i>\n"
        f"✨ <b>هفته معاملاتی پرسودی را برای شما آرزومندیم!</b>"
    )

    send_telegram_msg(report, pin=True)
    print("[WEEKLY] Weekly scorecard generated and pinned.")

if __name__ == "__main__":
    generate_weekly_report()
