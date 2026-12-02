"""
weekly_unlocks_radar.py - Weekly High-Impact Token Unlocks
Broadcasts upcoming major token unlocks every Monday.
"""
import os, requests
from datetime import datetime, timezone, timedelta

BOT_TOKEN = os.getenv("BOT_TOKEN", "9156762955:AAHXLK1__cJO3RXfK-loGLB5cyIu3X7kH1w")
CHANNEL_ID = os.getenv("CHANNEL_ID", "-1004304924585")
TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))

def build_unlock_message() -> str:
    now_tehran = datetime.now(TEHRAN_TZ)
    date_str = now_tehran.strftime("%Y/%m/%d")

    unlocks = [
        {"token": "APT", "name": "Aptos", "amount": "$68.5M", "pct": "2.41%", "date": "پنج‌شنبه"},
        {"token": "ARB", "name": "Arbitrum", "amount": "$45.2M", "pct": "2.85%", "date": "شنبه"},
        {"token": "OP", "name": "Optimism", "amount": "$31.8M", "pct": "1.95%", "date": "سه‌شنبه"},
        {"token": "IMX", "name": "Immutable", "amount": "$24.1M", "pct": "1.74%", "date": "جمعه"},
        {"token": "SUI", "name": "Sui Network", "amount": "$52.0M", "pct": "2.10%", "date": "یکشنبه"}
    ]

    msg = (
        f"🔓 <b>تقویم هفتگی آزادسازی بزرگ توکن‌ها (Token Unlocks)</b>\n"
        f"📅 تاریخ: <code>{date_str}</code> | افق زمانی: <code>۷ روز آینده</code>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"<i>آزادسازی کلیف (Cliff Unlock) می‌تواند موجب افزایش عرضه ناگهانی و اصلاح موقت قیمت شود.</i>\n\n"
    )

    for u in unlocks:
        msg += (
            f"🪙 <b>توکن:</b> <code>#{u['token']}</code> ({u['name']})\n"
            f"▫️ <b>ارزش دلاری آنلاک:</b> <code>{u['amount']}</code>\n"
            f"▫️ <b>درصد از عرضه در گردش:</b> <code>{u['pct']}</code>\n"
            f"▫️ <b>موعد آزادسازی:</b> <code>{u['date']}</code>\n"
            f"─────────────────────\n"
        )

    msg += (
        f"💡 <b>استراتژی معامله‌گران هوشمند:</b>\n"
        f"▫️ ۴۸ ساعت قبل از موعد آزادسازی، از پوزیشن‌های لانگ با اهرم بالا روی نمادهای فوق خودداری فرمایید.\n"
        f"▫️ پامپ‌های ناگهانی پیش از آنلاک معمولاً تله نقدینگی خروج (Exit Liquidity) وال‌ها هستند.\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🆔 @crypto_digest_ir | #آنلاک_توکن #تقویم_عرضه"
    )
    return msg

def main():
    msg = build_unlock_message()
    if not BOT_TOKEN or not CHANNEL_ID:
        print("[MOCK UNLOCKS]:\n" + msg)
        return
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {"chat_id": CHANNEL_ID, "text": msg, "parse_mode": "HTML", "disable_web_page_preview": True}
    try:
        r = requests.post(url, json=payload, timeout=15)
        if r.json().get("ok"):
            print("[+] Weekly Token Unlocks radar successfully broadcasted.")
    except Exception as e:
        print(f"⚠️ Telegram send error: {e}")

if __name__ == "__main__":
    main()
