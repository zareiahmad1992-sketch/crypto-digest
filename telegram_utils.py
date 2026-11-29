import os
import json
import requests

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHANNEL_ID = os.getenv("CHANNEL_ID", "").strip()

# لینک‌های پیش‌فرض دکمه‌ها (می‌توانید لینک رفرال و گروه خود را بعداً تغییر دهید)
XT_REFERRAL_URL = os.getenv("XT_REFERRAL_URL", "https://www.xt.com/en/accounts/register")
DISCUSSION_GROUP_URL = os.getenv("DISCUSSION_GROUP_URL", "https://t.me/")

def create_signal_keyboard(symbol: str) -> dict:
    """ایجاد دکمه‌های شیشه‌ای برای سیگنال‌های معاملاتی فیوچرز"""
    base = symbol.upper().replace("USDT", "").replace("/", "")
    tv_url = f"https://www.tradingview.com/chart/?symbol=XT:{base}USDT"
    xt_url = f"https://www.xt.com/en/futures/trade/{base.lower()}_usdt"
    
    keyboard = {
        "inline_keyboard": [
            [
                {"text": "📊 چارت TradingView", "url": tv_url},
                {"text": "🚀 معامله در صرافی XT", "url": xt_url}
            ],
            [
                {"text": "🎁 ثبت‌نام با تخفیف کارمزد XT", "url": XT_REFERRAL_URL},
                {"text": "💬 گروه گفتگو و نظرات", "url": DISCUSSION_GROUP_URL}
            ]
        ]
    }
    return keyboard

def send_telegram_msg(text: str, reply_markup: dict = None, pin: bool = False, unpin_all: bool = False) -> int:
    """
    ارسال پیام به کانال با قابلیت پشتیبانی از دکمه شیشه‌ای و پین خودکار.
    خروجی: message_id پیام ارسالی (یا 0 در صورت خطا)
    """
    if not BOT_TOKEN or not CHANNEL_ID:
        print("[TELEGRAM] Warning: BOT_TOKEN or CHANNEL_ID not set. Printing locally:")
        print(text)
        return 0

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHANNEL_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup

    try:
        resp = requests.post(url, json=payload, timeout=15)
        data = resp.json()
        if not data.get("ok"):
            print(f"[TELEGRAM] Send Error: {data.get('description')}")
            return 0
        
        msg_id = data.get("result", {}).get("message_id", 0)
        
        if pin and msg_id:
            pin_url = f"https://api.telegram.org/bot{BOT_TOKEN}/pinChatMessage"
            pin_payload = {
                "chat_id": CHANNEL_ID,
                "message_id": msg_id,
                "disable_notification": True
            }
            p_resp = requests.post(pin_url, json=pin_payload, timeout=10)
            if p_resp.json().get("ok"):
                print(f"[TELEGRAM] Message {msg_id} pinned successfully.")
            else:
                print(f"[TELEGRAM] Pin Error: {p_resp.json().get('description')}")
                
        return msg_id
    except Exception as e:
        print(f"[TELEGRAM] Request Exception: {e}")
        return 0
