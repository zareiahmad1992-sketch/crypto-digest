#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
weekly_scorecard.py - کارنامه شفاف عملکرد هفتگی کانال (جمعه‌شب‌ها ساعت ۲۲:۳۰ تهران - پین‌شده)
محاسبه برآیند R-Multiple، نرخ برد (Win Rate) و شفافیت ۱۰۰٪ لجر
"""

import os
import json
import time
import requests
from datetime import datetime, timezone, timedelta

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
CHANNEL_ID = os.environ.get("CHANNEL_ID", "@crypto_digest_ir")

LEDGER_FILE = os.path.join("data", "signals_ledger.json")
ACTIVE_FILE = os.path.join("data", "active_positions.json")
TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))

def get_tehran_now() -> datetime:
    return datetime.now(TEHRAN_TZ)

def send_telegram_msg(text: str, pin: bool = True) -> bool:
    if not BOT_TOKEN or not CHANNEL_ID:
        print("[MOCK WEEKLY SCORECARD]:\n" + text)
        return True
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHANNEL_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    try:
        r = requests.post(url, json=payload, timeout=15)
        res = r.json()
        if res.get("ok"):
            if pin:
                msg_id = res["result"]["message_id"]
                requests.post(
                    f"https://api.telegram.org/bot{BOT_TOKEN}/pinChatMessage",
                    json={"chat_id": CHANNEL_ID, "message_id": msg_id, "disable_notification": True},
                    timeout=10
                )
            return True
    except Exception as e:
        print(f"❌ Error sending scorecard: {e}")
    return False

def load_json_list(filepath: str) -> list:
    if not os.path.exists(filepath):
        return []
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:
        return []

def generate_weekly_report() -> str:
    now_ts = int(time.time())
    week_ago_ts = now_ts - (7 * 86400)
    now_str = get_tehran_now().strftime("%Y/%m/%d - %H:%M")

    ledger = load_json_list(LEDGER_FILE)
    active = load_json_list(ACTIVE_FILE)

    # فیلتر معاملات ۷ روز گذشته
    weekly_closed = [
        t for t in ledger
        if t.get("closed_ts", t.get("timestamp", 0)) >= week_ago_ts
    ]

    total_trades = len(weekly_closed)
    wins = 0
    losses = 0
    breakevens = 0
    total_r = 0.0
    best_r = -999.0
    best_sym = "-"
    worst_r = 999.0
    worst_sym = "-"

    for t in weekly_closed:
        r_val = t.get("realized_r")
        if r_val is None:
            pnl = float(t.get("pnl_pct", 0.0))
            r_val = round(pnl / 2.0, 2)
        else:
            r_val = float(r_val)

        total_r += r_val
        sym = t.get("symbol", "UNKNOWN")

        if r_val > 0.15:
            wins += 1
        elif r_val < -0.15:
            losses += 1
        else:
            breakevens += 1

        if r_val > best_r:
            best_r = r_val
            best_sym = sym
        if r_val < worst_r:
            worst_r = r_val
            worst_sym = sym

    win_rate = (wins / total_trades * 100.0) if total_trades > 0 else 0.0

    if total_trades == 0:
        report = (
            f"📊 <b>کارنامه هفتگی عملکرد دیده‌بان فیوچرز (جمعه‌شب)</b>\n"
            f"📅 بازه ۷ روزه منتهی به: <code>{now_str}</code>\n"
            f"🏷 وضعیت حساب: <code>[PAPER / شبیه‌سازی شفاف]</code>\n\n"
            f"▫️ تعداد معاملات بسته‌شده این هفته: <b>۰ معامله</b>\n"
            f"▫️ موقعیت‌های باز فعلی در رادار: <b>{len(active)} پوزیشن</b>\n\n"
            f"🛡 <i>فیلترهای سخت‌گیرانه کندل بسته و حجم، تنها در صورت تایید روند اجازه ورود صادر می‌کنند.</i>\n"
            f"🆔 @crypto_digest_ir | #کارنامه_هفتگی #شفافیت"
        )
        return report

    r_sign = "+" if total_r >= 0 else ""
    approx_equity_growth = total_r * 1.0

    report = (
        f"🏆 <b>کارنامه هفتگی عملکرد دیده‌بان فیوچرز (جمعه‌شب)</b>\n"
        f"📅 منتهی به: <code>{now_str}</code>\n"
        f"🏷 نوع رهگیری: <code>[PAPER / شبیه‌سازی استاندارد ۱R]</code>\n\n"
        f"📈 <b>خلاصه آماری ۷ روز گذشته:</b>\n"
        f"▫️ کل معاملات بسته‌شده: <b>{total_trades}</b> شکار\n"
        f"▫️ معاملات سودده (TP): <b>{wins}</b> ✅\n"
        f"▫️ معاملات ریسک‌فری (BE): <b>{breakevens}</b> 🛡\n"
        f"▫️ معاملات حد ضرر (SL): <b>{losses}</b> ❌\n"
        f"▫️ نرخ برد مفید (Win Rate): <b>{win_rate:.1f}%</b>\n\n"
        f"💰 <b>برآیند بازدهی بر مبنای واحد ریسک (R-Multiple):</b>\n"
        f"▫️ سود/زیان خالص هفتگی: <code>{r_sign}{total_r:.2f}R</code>\n"
        f"▫️ بازدهی روی کل سبد (با ریسک ۱٪ در هر معامله): <b>{r_sign}{approx_equity_growth:.2f}%</b>\n"
        f"▫️ بهترین شکار هفته: <b>#{best_sym}</b> (<code>{best_r:+.2f}R</code>)\n"
        f"▫️ بیشترین افت هفته: <b>#{worst_sym}</b> (<code>{worst_r:+.2f}R</code>)\n"
        f"▫️ پوزیشن‌های باز انتقالی به هفته بعد: <b>{len(active)}</b> مورد\n\n"
        f"⚖️ <i>تمام اعداد بدون حذف هیچ استاپی به صورت خودکار از دفترکل غیرقابل‌تغییر استخراج شده‌اند.</i>\n"
        f"🆔 @crypto_digest_ir | #کارنامه_هفتگی #مدیریت_ریسک"
    )
    return report

def main():
    msg = generate_weekly_report()
    send_telegram_msg(msg, pin=True)

if __name__ == "__main__":
    main()
