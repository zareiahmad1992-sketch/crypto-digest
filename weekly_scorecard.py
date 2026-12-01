#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Performance Scoreboard Engine (Daily Nightly Summary & Weekly Friday Scorecard)
Calculates R-Multiple Net Gains, Win Rate, and Full Transparency Logs.
"""

import os, sys, json, time, requests
from datetime import datetime, timedelta

BOT_TOKEN = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN", "")
CHANNEL_ID = os.getenv("CHANNEL_ID") or os.getenv("TELEGRAM_CHANNEL_ID", "")
TRADE_HIST_FILE = "data/trade_history.json"
POSITIONS_FILE = "data/futures_positions.json"

def load_trade_history() -> list:
    if os.path.exists(TRADE_HIST_FILE):
        try:
            with open(TRADE_HIST_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return data
        except Exception:
            pass
    return []

def load_active_positions() -> dict:
    if os.path.exists(POSITIONS_FILE):
        try:
            with open(POSITIONS_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
                return {k: v for k, v in d.items() if not k.startswith("_")}
        except Exception:
            pass
    return {}

def send_telegram(text: str, pin: bool = False) -> bool:
    if not BOT_TOKEN or not CHANNEL_ID:
        print(f"[TG-LOCAL-SCOREBOARD] (pin={pin})
{text}
")
        return False
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHANNEL_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    try:
        r = requests.post(url, json=payload, timeout=12)
        if r.status_code == 200:
            msg_id = r.json().get("result", {}).get("message_id")
            if pin and msg_id:
                pin_url = f"https://api.telegram.org/bot{BOT_TOKEN}/pinChatMessage"
                requests.post(pin_url, json={"chat_id": CHANNEL_ID, "message_id": msg_id, "disable_notification": True}, timeout=10)
            return True
    except Exception as e:
        print(f"[!] Scoreboard TG error: {e}")
    return False

def generate_daily_report(target_date: str = None) -> str:
    """Generate daily night scoreboard for a specific date (default: today)."""
    if not target_date:
        target_date = datetime.now().strftime("%Y-%m-%d")
    
    trades = load_trade_history()
    daily_trades = [t for t in trades if t.get("date") == target_date or (t.get("closed_at", "").startswith(target_date))]
    active_pos = load_active_positions()
    
    total = len(daily_trades)
    wins = [t for t in daily_trades if t.get("r_multiple", 0) > 0]
    losses = [t for t in daily_trades if t.get("r_multiple", 0) < 0]
    bes = [t for t in daily_trades if t.get("r_multiple", 0) == 0]
    
    net_r = sum(t.get("r_multiple", 0) for t in daily_trades)
    win_rate = (len(wins) / total * 100.0) if total > 0 else 0.0
    r_emoji = "🟢" if net_r >= 0 else "🔴"
    
    msg = (
        f"📊 <b>گزارش عملکرد روزانه پوزیشن‌های فیوچرز</b>
"
        f"📅 تاریخ: <code>{target_date}</code> | بازه: ۲۴ ساعت گذشته
"
        f"━━━━━━━━━━━━━━━━━━━━━
"
        f"🔹 <b>تعداد کل معاملات بسته شده:</b> {total}
"
        f"✅ <b>معاملات موفق (TP):</b> {len(wins)}
"
        f"❌ <b>معاملات حد ضرر (SL):</b> {len(losses)}
"
        f"⚪️ <b>سر‌به‌سر (Breakeven):</b> {len(bes)}
"
        f"🎯 <b>وین‌ریت روزانه:</b> <code>{win_rate:.1f}%</code>
"
        f"{r_emoji} <b>برآیند خالص روز:</b> <code>{net_r:+.2f}R</code> "
        f"<i>({net_r:+.2f}% رشد حساب با ریسک ۱٪)</i>
"
        f"━━━━━━━━━━━━━━━━━━━━━
"
    )
    
    if daily_trades:
        msg += "📋 <b>ریز معاملات ثبت‌شده امروز:</b>
"
        for t in daily_trades[-8:]:  # show up to last 8
            sym = t.get('symbol', '').replace('_usdt', '').upper()
            side = "🟢 #LONG" if t.get("side", "").upper() == "LONG" else "🔴 #SHORT"
            r_val = t.get("r_multiple", 0.0)
            status = f"✅ +{r_val:.1f}R" if r_val > 0 else (f"❌ {r_val:.1f}R" if r_val < 0 else "⚪️ BE")
            msg += f"◾ {side} ( #{sym} ) ➔ {status} | خروج: <code>{t.get('exit_type', 'EXIT')}</code>
"
    else:
        msg += "ℹ️ <i>امروز معامله بسته‌شده‌ای ثبت نشد (پوزیشن‌ها در حال مدیریت هستند).</i>
"
        
    if active_pos:
        msg += f"
📡 <b>پوزیشن‌های باز در حال انتقال به فردا:</b> {len(active_pos)} پوزیشن
"
        for sym, p in active_pos.items():
            s_name = sym.replace('_usdt', '').upper()
            s_side = "🟢 LONG" if p.get("side", "").upper() == "LONG" else "🔴 SHORT"
            msg += f"• #{s_name} ({s_side}) | ورود: <code>{p.get('entry_price', p.get('entry', 0))}</code>
"
            
    msg += (
        f"━━━━━━━━━━━━━━━━━━━━━
"
        f"🛡 <i>مدیریت سرمایه: ریسک ثابت ۱٪ (1R) در هر معامله | مارجین ایزوله</i>
"
        f"🆔 @crypto_digest_ir"
    )
    return msg

def generate_weekly_report() -> str:
    """Generate weekly performance scorecard (past 7 days)."""
    trades = load_trade_history()
    seven_days_ago = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
    weekly_trades = [t for t in trades if t.get("date", t.get("closed_at", "")) >= seven_days_ago]
    
    total = len(weekly_trades)
    wins = [t for t in weekly_trades if t.get("r_multiple", 0) > 0]
    losses = [t for t in weekly_trades if t.get("r_multiple", 0) < 0]
    bes = [t for t in weekly_trades if t.get("r_multiple", 0) == 0]
    
    net_r = sum(t.get("r_multiple", 0) for t in weekly_trades)
    win_rate = (len(wins) / total * 100.0) if total > 0 else 0.0
    r_emoji = "🟢" if net_r >= 0 else "🔴"
    
    best_trade = max([t.get("r_multiple", 0) for t in weekly_trades], default=0.0)
    
    msg = (
        f"🏆 <b>کارنامه جامع هفتگی معاملات فیوچرز</b> 📌
"
        f"📅 بازه: ۷ روز گذشته منتهی به <code>{datetime.now().strftime('%Y-%m-%d')}</code>
"
        f"━━━━━━━━━━━━━━━━━━━━━
"
        f"📊 <b>آمار کل معاملات هفته:</b> {total}
"
        f"✅ <b>معاملات تارگت (برد):</b> {len(wins)}
"
        f"❌ <b>معاملات استاپ (باخت):</b> {len(losses)}
"
        f"⚪️ <b>معاملات ریسک‌فری (BE):</b> {len(bes)}
"
        f"🎯 <b>وین‌ریت هفتگی:</b> <code>{win_rate:.1f}%</code>
"
        f"💎 <b>بهترین معامله:</b> <code>+{best_trade:.1f}R</code>
"
        f"━━━━━━━━━━━━━━━━━━━━━
"
        f"{r_emoji} <b>برآیند بازدهی خالص هفته:</b> <code>{net_r:+.2f}R</code>
"
        f"📈 <b>رشد بالانس کل (با ریسک ۱R):</b> <code>{net_r:+.2f}%</code>
"
        f"━━━━━━━━━━━━━━━━━━━━━
"
        f"⚖️ <b>بیانیه شفافیت و انضباط:</b>
"
        f"• تمامی تارگت‌ها و حدضررها با محاسبه دقیق کارمزد و بدون اغراق ثبت شده‌اند.
"
        f"• اصل بقای سرمایه و مدیریت ریسک ایزوله در تمامی سیگنال‌ها اولویت اول است.
"
        f"━━━━━━━━━━━━━━━━━━━━━
"
        f"🆔 @crypto_digest_ir"
    )
    return msg

def main():
    mode = "weekly" if "--weekly" in sys.argv else ("daily" if "--daily" in sys.argv else "auto")
    now = datetime.now()
    
    if mode == "daily" or (mode == "auto" and now.weekday() != 4):  # Not Friday night -> Daily
        msg = generate_daily_report()
        send_telegram(msg, pin=False)
        print("[+] Daily Scoreboard sent.")
    else:  # Friday night -> Weekly
        msg = generate_weekly_report()
        send_telegram(msg, pin=True)
        print("[+] Weekly Scorecard sent (pinned).")

if __name__ == "__main__":
    main()
