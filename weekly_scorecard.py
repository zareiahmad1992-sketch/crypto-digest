#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Bulletproof Performance Scoreboard Engine
Daily Nightly Summary (23:45 Tehran) & Weekly Friday Scorecard (22:30 Tehran)
"""

import os, sys, json, time, re, requests
from datetime import datetime, timedelta

BOT_TOKEN = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN", "")
CHANNEL_ID = os.getenv("CHANNEL_ID") or os.getenv("TELEGRAM_CHANNEL_ID", "")
TRADE_HIST_FILE = "data/trade_history.json"
POSITIONS_FILE = "data/futures_positions.json"

def load_trade_history() -> list:
    """Safely load trade history list with corruption fallback."""
    if os.path.exists(TRADE_HIST_FILE):
        try:
            with open(TRADE_HIST_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
                if isinstance(d, list):
                    return d
        except Exception:
            pass
    return []

def load_active_positions() -> dict:
    """Safely load active open positions."""
    if os.path.exists(POSITIONS_FILE):
        try:
            with open(POSITIONS_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
                if isinstance(d, dict):
                    return {k: v for k, v in d.items() if not k.startswith("_")}
        except Exception:
            pass
    return {}

def send_telegram(text: str, pin: bool = False) -> bool:
    """Bulletproof Telegram sender with HTML sanitization, fallback and pin support."""
    if not BOT_TOKEN or not CHANNEL_ID:
        print("[TG-LOCAL-SCOREBOARD] (pin=" + str(pin) + ")
" + text + "
")
        return False
    
    url = "https://api.telegram.org/bot" + BOT_TOKEN + "/sendMessage"
    payload = {
        "chat_id": CHANNEL_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    
    for attempt in range(1, 4):
        try:
            r = requests.post(url, json=payload, timeout=12)
            if r.status_code == 200:
                msg_id = r.json().get("result", {}).get("message_id")
                if pin and msg_id:
                    pin_url = "https://api.telegram.org/bot" + BOT_TOKEN + "/pinChatMessage"
                    requests.post(pin_url, json={"chat_id": CHANNEL_ID, "message_id": msg_id, "disable_notification": True}, timeout=10)
                return True
            # Fallback to plain text if HTML parsing fails
            if "can't parse entities" in r.text or r.status_code == 400:
                payload.pop("parse_mode", None)
                payload["text"] = re.sub(r'<[^>]+>', '', text)
                r_fb = requests.post(url, json=payload, timeout=12)
                if r_fb.status_code == 200:
                    return True
            time.sleep(1.5 * attempt)
        except Exception:
            time.sleep(1.5 * attempt)
    return False

def generate_daily_report(target_date: str = None) -> str:
    """Generate daily night scoreboard for a specific date (default: today)."""
    if not target_date:
        target_date = datetime.now().strftime("%Y-%m-%d")
    
    trades = load_trade_history()
    daily_trades = [t for t in trades if isinstance(t, dict) and (t.get("date") == target_date or str(t.get("closed_at", "")).startswith(target_date))]
    active_pos = load_active_positions()
    
    total = len(daily_trades)
    wins = [t for t in daily_trades if float(t.get("r_multiple", 0.0)) > 0]
    losses = [t for t in daily_trades if float(t.get("r_multiple", 0.0)) < 0]
    bes = [t for t in daily_trades if float(t.get("r_multiple", 0.0)) == 0]
    
    net_r = sum(float(t.get("r_multiple", 0.0)) for t in daily_trades)
    win_rate = (len(wins) / total * 100.0) if total > 0 else 0.0
    r_emoji = "🟢" if net_r >= 0 else "🔴"
    
    msg = (
        "📊 <b>گزارش عملکرد روزانه پوزیشن‌های فیوچرز</b>
"
        "📅 تاریخ: <code>" + target_date + "</code> | بازه: ۲۴ ساعت گذشته
"
        "━━━━━━━━━━━━━━━━━━━━━
"
        "🔹 <b>تعداد کل معاملات بسته شده:</b> " + str(total) + "
"
        "✅ <b>معاملات موفق (TP):</b> " + str(len(wins)) + "
"
        "❌ <b>معاملات حد ضرر (SL):</b> " + str(len(losses)) + "
"
        "⚪️ <b>سر‌به‌سر (Breakeven):</b> " + str(len(bes)) + "
"
        "🎯 <b>وین‌ریت روزانه:</b> <code>" + f"{win_rate:.1f}%" + "</code>
"
        + r_emoji + " <b>برآیند خالص روز:</b> <code>" + f"{net_r:+.2f}R" + "</code> "
        "<i>(" + f"{net_r:+.2f}%" + " رشد حساب با ریسک ۱٪)</i>
"
        "━━━━━━━━━━━━━━━━━━━━━
"
    )
    
    if daily_trades:
        msg += "📋 <b>ریز معاملات ثبت‌شده امروز:</b>
"
        for t in daily_trades[-8:]:
            sym = str(t.get("symbol", "")).replace("_usdt", "").upper()
            side = "🟢 #LONG" if str(t.get("side", "")).upper() == "LONG" else "🔴 #SHORT"
            r_val = float(t.get("r_multiple", 0.0))
            status = "✅ +" + f"{r_val:.1f}R" if r_val > 0 else ("❌ " + f"{r_val:.1f}R" if r_val < 0 else "⚪️ BE")
            msg += "◾ " + side + " ( #" + sym + " ) ➔ " + status + " | خروج: <code>" + str(t.get("exit_type", "EXIT")) + "</code>
"
    else:
        msg += "ℹ️ <i>امروز معامله بسته‌شده‌ای ثبت نشد (پوزیشن‌ها باز و در حال مدیریت هستند).</i>
"
        
    if active_pos:
        msg += "
📡 <b>پوزیشن‌های باز در حال انتقال به فردا:</b> " + str(len(active_pos)) + " پوزیشن
"
        for sym, p in active_pos.items():
            s_name = str(sym).replace("_usdt", "").upper()
            s_side = "🟢 LONG" if str(p.get("side", "")).upper() == "LONG" else "🔴 SHORT"
            msg += "• #" + s_name + " (" + s_side + ") | ورود: <code>" + str(p.get("entry_price", p.get("entry", 0.0))) + "</code>
"
            
    msg += (
        "━━━━━━━━━━━━━━━━━━━━━
"
        "🛡 <i>مدیریت سرمایه: ریسک ثابت ۱٪ (1R) در هر معامله | مارجین ایزوله</i>
"
        "🆔 @crypto_digest_ir"
    )
    return msg

def generate_weekly_report() -> str:
    """Generate weekly performance scorecard (past 7 days)."""
    trades = load_trade_history()
    seven_days_ago = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
    weekly_trades = [t for t in trades if isinstance(t, dict) and (str(t.get("date", t.get("closed_at", ""))) >= seven_days_ago)]
    
    total = len(weekly_trades)
    wins = [t for t in weekly_trades if float(t.get("r_multiple", 0.0)) > 0]
    losses = [t for t in weekly_trades if float(t.get("r_multiple", 0.0)) < 0]
    bes = [t for t in weekly_trades if float(t.get("r_multiple", 0.0)) == 0]
    
    net_r = sum(float(t.get("r_multiple", 0.0)) for t in weekly_trades)
    win_rate = (len(wins) / total * 100.0) if total > 0 else 0.0
    r_emoji = "🟢" if net_r >= 0 else "🔴"
    best_trade = max([float(t.get("r_multiple", 0.0)) for t in weekly_trades], default=0.0)
    
    msg = (
        "🏆 <b>کارنامه جامع هفتگی معاملات فیوچرز</b> 📌
"
        "📅 بازه: ۷ روز گذشته منتهی به <code>" + datetime.now().strftime("%Y-%m-%d") + "</code>
"
        "━━━━━━━━━━━━━━━━━━━━━
"
        "📊 <b>آمار کل معاملات هفته:</b> " + str(total) + "
"
        "✅ <b>معاملات تارگت (برد):</b> " + str(len(wins)) + "
"
        "❌ <b>معاملات استاپ (باخت):</b> " + str(len(losses)) + "
"
        "⚪️ <b>معاملات ریسک‌فری (BE):</b> " + str(len(bes)) + "
"
        "🎯 <b>وین‌ریت هفتگی:</b> <code>" + f"{win_rate:.1f}%" + "</code>
"
        "💎 <b>بهترین معامله:</b> <code>+" + f"{best_trade:.1f}R" + "</code>
"
        "━━━━━━━━━━━━━━━━━━━━━
"
        + r_emoji + " <b>برآیند بازدهی خالص هفته:</b> <code>" + f"{net_r:+.2f}R" + "</code>
"
        "📈 <b>رشد بالانس کل (با ریسک ۱R):</b> <code>" + f"{net_r:+.2f}%" + "</code>
"
        "━━━━━━━━━━━━━━━━━━━━━
"
        "⚖️ <b>بیانیه شفافیت و انضباط:</b>
"
        "• تمامی تارگت‌ها و حدضررها با محاسبه دقیق کارمزد و بدون اغراق ثبت شده‌اند.
"
        "• اصل بقای سرمایه و مدیریت ریسک ایزوله در تمامی سیگنال‌ها اولویت اول است.
"
        "━━━━━━━━━━━━━━━━━━━━━
"
        "🆔 @crypto_digest_ir"
    )
    return msg

def main():
    mode = "weekly" if "--weekly" in sys.argv else ("daily" if "--daily" in sys.argv else "auto")
    now = datetime.now()
    if mode == "daily" or (mode == "auto" and now.weekday() != 4):
        msg = generate_daily_report()
        send_telegram(msg, pin=False)
        print("[+] Daily Scoreboard completed.")
    else:
        msg = generate_weekly_report()
        send_telegram(msg, pin=True)
        print("[+] Weekly Scorecard completed (pinned).")

if __name__ == "__main__":
    main()
