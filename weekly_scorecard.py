import os
os.makedirs("data", exist_ok=True)
import json
import datetime
from datetime import timezone, timedelta

from telegram_utils import send_telegram_msg

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
DATA_DIR = "data"
TRADE_HISTORY_FILE = os.path.join(DATA_DIR, "data/trade_history.json")

def main():
    if not os.path.exists(TRADE_HISTORY_FILE):
        print("[WEEKLY SCORECARD] No trade history found.")
        return

    try:
        with open(TRADE_HISTORY_FILE, "r", encoding="utf-8") as f:
            trades = json.load(f)
    except Exception:
        trades = []

    now = datetime.datetime.now(TEHRAN_TZ)
    seven_days_ago = now - timedelta(days=7)
    
    recent_trades = []
    for t in trades:
        dt_str = t.get("date", "")
        try:
            t_dt = datetime.datetime.strptime(dt_str, "%Y-%m-%d %H:%M").replace(tzinfo=TEHRAN_TZ)
            if t_dt >= seven_days_ago:
                recent_trades.append(t)
        except Exception:
            continue

    total = len(recent_trades)
    wins = len([t for t in recent_trades if "WIN" in t.get("status", "")])
    losses = len([t for t in recent_trades if t.get("status") == "SL_LOSS"])
    win_rate = (wins / total * 100) if total > 0 else 0.0
    total_pnl = sum([t.get("pnl_pct", 0.0) for t in recent_trades])

    best_trade = max(recent_trades, key=lambda x: x.get("pnl_pct", 0), default=None)
    worst_trade = min(recent_trades, key=lambda x: x.get("pnl_pct", 0), default=None)

    text = (
        f"🏆 <b>کارنامه هفتگی معاملات و عملکرد الگوریتم کانال</b>\n"
        f"📅 <b>بازه زمانی:</b> ۷ روز گذشته (منتهی به {now.strftime('%Y-%m-%d')})\n\n"
        f"📈 <b>تعداد کل پوزیشن‌ها:</b> {total}\n"
        f"🎯 <b>تارگت‌های موفق:</b> {wins}\n"
        f"🛑 <b>حد ضررهای فعال‌شده:</b> {losses}\n"
        f"🔥 <b>نرخ برد کلی (Win Rate):</b> <b>{win_rate:.1f}%</b>\n"
        f"💰 <b>مجموع بازدهی خالص (بدون اهرم):</b> <b>{total_pnl:+.2f}%</b>\n\n"
    )

    if best_trade:
        text += f"🌟 <b>بهترین معامله هفته:</b> #{best_trade.get('symbol')} ({best_trade.get('pnl_pct'):+.2f}%)\n"
    if worst_trade and worst_trade.get("pnl_pct", 0) < 0:
        text += f"⚠️ <b>بیشترین افت:</b> #{worst_trade.get('symbol')} ({worst_trade.get('pnl_pct'):+.2f}%)\n\n"

    text += (
        f"💎 <i>تمام معاملات به‌صورت کاملاً شفاف، بدون دستکاری و بر اساس استراتژی مدیریت ریسک انجام شده است.</i>\n"
        f"🚀 <i>هفته پیش‌رو با قدرت و استراتژی‌های جدید در کنارتان خواهیم بود.</i>"
    )

    send_telegram_msg(text, pin=True)

if __name__ == "__main__":
    main()
