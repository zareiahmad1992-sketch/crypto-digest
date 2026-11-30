import datetime
from datetime import timezone, timedelta
import requests

from telegram_utils import send_telegram_msg
from indicators import get_fear_and_greed, get_usd_economic_calendar

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))

def fetch_crypto_prices():
    prices = {}
    for sym in ["BTC", "ETH", "PAXG"]:
        try:
            r = requests.get(f"https://data-api.binance.vision/api/v3/ticker/price?symbol={sym}USDT", timeout=5)
            if r.status_code == 200:
                prices[sym] = float(r.json().get("price", 0))
        except Exception:
            prices[sym] = 0.0
    return prices

def fetch_wallex_tether():
    try:
        r = requests.get("https://api.wallex.ir/v1/markets", timeout=5)
        if r.status_code == 200:
            return float(r.json().get("result", {}).get("symbols", {}).get("USDTTMN", {}).get("stats", {}).get("lastPrice", 0))
    except Exception:
        pass
    return 0.0

def main():
    now_tehran = datetime.datetime.now(TEHRAN_TZ)
    date_str = now_tehran.strftime("%Y/%m/%d")
    
    prices = fetch_crypto_prices()
    tether_tmn = fetch_wallex_tether()
    fg_val, fg_fa, fg_meter = get_fear_and_greed()
    econ_events = get_usd_economic_calendar()

    text = (
        f"☀️ <b>صبح‌بخیر | نبض صبحگاهی بازارهای مالی</b>\n"
        f"📅 <b>امروز:</b> {date_str} | ⏰ <b>ساعت:</b> ۰۸:۳۰\n\n"
        f"📊 <b>قیمت‌های کلیدی مارکت:</b>\n"
        f"₿ <b>بیت‌کوین:</b> <code>${prices.get('BTC', 0):,.1f}</code>\n"
        f"💎 <b>اتریوم:</b> <code>${prices.get('ETH', 0):,.1f}</code>\n"
        f"🥇 <b>انس طلا:</b> <code>${prices.get('PAXG', 0):,.2f}</code>\n"
        f"💵 <b>دلار تتر:</b> <code>{tether_tmn:,.0f} تومان</code>\n\n"
        f"🌡 <b>شاخص ترس و طمع کریپتو:</b>\n"
        f"{fg_meter}\n"
        f"وضعیت: <b>{fg_fa}</b>\n\n"
    )

    if econ_events:
        text += "🔴 <b>مهم‌ترین رویدادهای اقتصادی امروز (USD):</b>\n"
        for ev in econ_events[:4]:
            text += f"• <b>{ev['time_tehran']}</b> | {ev['title']} (پیش‌بینی: {ev['forecast']})\n"
        text += "\n"
    else:
        text += "📌 <i>امروز خبر با اهمیت بالای دلاری در تقویم اقتصادی وجود ندارد.</i>\n\n"

    text += (
        f"🎯 <i>دیده‌بان کانال فعال است و در صورت رویت فرصت‌های ورود کم‌ریسک فیوچرز و آربیتراژ طلا، اطلاع‌رسانی خواهد شد.</i>"
    )

    send_telegram_msg(text, pin=True)

if __name__ == "__main__":
    main()
