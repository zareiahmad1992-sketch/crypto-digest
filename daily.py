import os
import requests
from datetime import datetime
from telegram_utils import send_message

def get_fear_and_greed():
    try:
        r = requests.get("https://api.alternative.me/fng/?limit=1", timeout=5)
        if r.status_code == 200:
            data = r.json().get("data", [])[0]
            val = int(data.get("value", 50))
            cls = data.get("value_classification", "Neutral")
            return {"value": val, "value_classification": cls}
    except Exception:
        pass
    return {"value": 50, "value_classification": "Neutral"}

def get_economic_calendar():
    try:
        r = requests.get("https://nfs.faireconomy.media/ff_calendar_thisweek.json", timeout=6)
        if r.status_code == 200:
            return r.json()[:5]
    except Exception:
        pass
    return []

def run_daily_pulse():
    fng = get_fear_and_greed()
    today_str = datetime.utcnow().strftime("%Y-%m-%d")

    msg = (
        f"☀️ <b>پالس صبحگاهی بازار و نمای کلی اقتصاد (ساعت ۰۸:۳۰)</b>\n\n"
        f"📅 تاریخ: <code>{today_str}</code>\n\n"
        f"🧭 <b>شاخص ترس و طمع کریپتو:</b>\n"
        f"▫️ عدد شاخص: <b>{fng['value']} از ۱۰۰</b> (<code>{fng['value_classification']}</code>)\n\n"
        f"📊 <i>روز معاملاتی پربرکتی را برای شما آرزومندیم.</i>\n\n"
        f"🆔 @crypto_digest_ir | #پالس_صبحگاهی #تقویم_اقتصادی"
    )
    send_message(msg, pin=True)
    print("[DAILY] Morning pulse dispatched.")
    return True

if __name__ == "__main__":
    run_daily_pulse()
