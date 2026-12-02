#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
daily.py - پالس صبحگاهی بازار و تقویم اقتصادی (ساعت ۰۸:۳۰ تهران - پین‌شده)
شامل:
- نرخ‌های کلیدی کریپتو، طلا، سکه و ارز
- شاخص ترس و طمع (Fear & Greed)
- رویدادهای بااثر بالای تقویم اقتصادی روز جاری (USD High-Impact)
"""

import os
import sys
import json
import time
import requests
from datetime import datetime, timezone, timedelta

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
CHANNEL_ID = os.environ.get("CHANNEL_ID", "@crypto_digest_ir")

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*"
}

def format_fng_bar(val: int) -> str:
    """Color-coded 5-block Fear & Greed bar that never renders all empty squares."""
    v = max(0, min(100, int(val)))
    filled = max(1, min(5, round(v / 20.0))) if v > 0 else 1
    color = "🟥" if v < 40 else ("🟨" if v <= 60 else "🟩")
    return (color * filled) + ("⬜️" * (5 - filled))

def get_tehran_now() -> datetime:
    return datetime.now(TEHRAN_TZ)

def send_telegram_msg(text: str, pin: bool = True) -> bool:
    if not BOT_TOKEN or not CHANNEL_ID:
        print("[MOCK DAILY PULSE]:\n" + text)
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
            print(f"[+] پالس بامدادی بازار با موفقیت در کانال {CHANNEL_ID} منتشر و پین شد (Message ID: {msg_id})")
            return True
    except Exception as e:
        print(f"❌ Error sending daily pulse: {e}")
    return False

def fetch_crypto_prices() -> dict:
    """دریافت قیمت BTC و ETH از صرافی XT یا بایننس"""
    prices = {"BTC": 0.0, "ETH": 0.0}
    for sym in ["btc", "eth"]:
        try:
            r = requests.get(f"https://fapi.xt.com/future/market/v1/public/q/ticker?symbol={sym}_usdt", headers=HEADERS, timeout=6)
            if r.status_code == 200:
                p = float(r.json().get("p", 0))
                if p > 0:
                    prices[sym.upper()] = p
                    continue
        except Exception:
            pass
        # پشتیبان بایننس
        try:
            r = requests.get(f"https://data-api.binance.vision/api/v3/ticker/price?symbol={sym.upper()}USDT", headers=HEADERS, timeout=6)
            if r.status_code == 200:
                prices[sym.upper()] = float(r.json().get("price", 0))
        except Exception:
            pass
    return prices

def fetch_fear_and_greed() -> tuple:
    """دریافت شاخص ترس و طمع از Alternative.me"""
    try:
        r = requests.get("https://api.alternative.me/fng/?limit=1", headers=HEADERS, timeout=8)
        if r.status_code == 200:
            data = r.json().get("data", [])[0]
            val = int(data.get("value", 50))
            classification = data.get("value_classification", "Neutral")
            
            # ترجمه فارسی
            fa_class = {
                "Extreme Fear": "ترس شدید 😨",
                "Fear": "ترس و احتیاط 😟",
                "Neutral": "خنثی و متعادل 😐",
                "Greed": "طمع و اشتیاق خریداران 😃",
                "Extreme Greed": "طمع شدید (اشباع هیجان) 🤑"
            }.get(classification, classification)
            
            return val, fa_class
    except Exception:
        pass
    return 50, "خنثی 😐"

def fetch_today_economic_events() -> list:
    """دریافت اخبار مهم دلاری امروز از ForexFactory"""
    events = []
    try:
        r = requests.get("https://nfs.faireconomy.media/ff_calendar_thisweek.json", headers=HEADERS, timeout=10)
        if r.status_code == 200:
            data = r.json()
            now_tehran = get_tehran_now()
            today_str = now_tehran.strftime("%Y-%m-%d")
            
            for item in data:
                if item.get("country") == "USD" and item.get("impact") in ["High", "Medium"]:
                    item_date = item.get("date", "")[:10]
                    # رویدادهای روز جاری
                    if item_date == today_str:
                        events.append({
                            "title": item.get("title", ""),
                            "impact": item.get("impact", ""),
                            "time": item.get("date", "")[11:16],
                            "forecast": item.get("forecast", "-"),
                            "previous": item.get("previous", "-")
                        })
    except Exception as e:
        print(f"⚠️ Calendar fetch error: {e}")
    return events[:5] # ۵ رویداد مهم اول

def build_morning_pulse() -> str:
    now_tehran = get_tehran_now()
    date_str = now_tehran.strftime("%Y/%m/%d")
    
    # دریافت داده‌ها
    cryptos = fetch_crypto_prices()
    fng_val, fng_text = fetch_fear_and_greed()
    
    # داده‌های طلا و ارز از موتور آربیتراژ
    import iran_arbitrage_engine as iae
    metrics = iae.fetch_all_market_data() or {}
    
    paxg_usd = metrics.get("paxg_usd", 0.0)
    usdt_toman = metrics.get("usdt_toman", 0.0)
    gold18k = metrics.get("gold18_toman", 0.0)
    emami = metrics.get("emami_toman", 0.0)
    bubble_pct = metrics.get("emami_bubble_pct", 0.0)
    
    # نوار بصری شاخص ترس و طمع
    fng_bar = "🟩" * (fng_val // 20) + "⬜️" * (5 - (fng_val // 20))
    
    msg = (
        f"☀️ <b>پالس صبحگاهی بازار و تقویم اقتصادی روز</b>\n"
        f"📅 تاریخ: <code>{date_str}</code> | ساعت: <code>۰۸:۳۰</code> (تهران)\n\n"
        f"🪙 <b>نرخ‌های کلیدی بازار:</b>\n"
        f"▫️ بیت‌کوین (BTC): <code>${cryptos.get('BTC', 0):,.1f}</code>\n"
        f"▫️ اتریوم (ETH): <code>${cryptos.get('ETH', 0):,.1f}</code>\n"
        f"▫️ انس جهانی طلا: <code>${paxg_usd:,.1f}</code>\n"
        f"▫️ تتر آزاد: <code>{usdt_toman:,.0f}</code> تومان\n"
        f"▫️ هر گرم طلای ۱۸ عیار: <code>{gold18k:,.0f}</code> تومان\n"
        f"▫️ سکه تمام امامی: <code>{emami:,.0f}</code> تومان (<b>{bubble_pct:.1f}%</b> حباب)\n\n"
        f"😱 <b>شاخص ترس و طمع کریپتو (Fear & Greed):</b>\n"
        f"{format_fng_bar(fng_val)} <b>{fng_val}/100</b> — {fng_text}\n\n"
    )
    
    # تقویم اقتصادی امروز
    events = fetch_today_economic_events()
    if events:
        msg += "📅 <b>مهم‌ترین رویدادهای اقتصادی امروز (USD):</b>\n"
        for ev in events:
            impact_emoji = "🔴" if ev["impact"] == "High" else "🟠"
            msg += f"{impact_emoji} <b>{ev['title']}</b> | ساعت: <code>{ev['time']}</code>\n"
            msg += f"   ▫️ پیش‌بینی: <code>{ev['forecast']}</code> | قبلی: <code>{ev['previous']}</code>\n"
        msg += "\n"
    else:
        msg += "📅 <b>تقویم اقتصادی امروز:</b> رویداد پرریسک دلاری برای امروز ثبت نشده است. ✅\n\n"
        
    msg += (
        f"🛡 <i>سیستم دیده‌بان فیوچرز و حباب‌سنج در طول روز به صورت خودکار فرصت‌های معاملاتی را مخابره خواهد کرد.</i>\n"
        f"🆔 @crypto_digest_ir | #پالس_صبحگاهی #تقویم_اقتصادی"
    )
    return msg

if __name__ == "__main__":
    msg = build_morning_pulse()
    send_telegram_msg(msg, pin=True)
