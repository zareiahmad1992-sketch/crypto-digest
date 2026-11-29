import os
import requests

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHANNEL_ID = os.getenv("CHANNEL_ID", "").strip()
XT_REFERRAL_URL = os.getenv("XT_REFERRAL_URL", "https://www.xt.com/en/accounts/register")
DISCUSSION_GROUP_URL = os.getenv("DISCUSSION_GROUP_URL", "https://t.me/")

def create_signal_keyboard(symbol: str) -> dict:
    base = symbol.upper().replace("USDT", "").replace("/", "")
    tv_url = f"https://www.tradingview.com/chart/?symbol=XT:{base}USDT"
    xt_url = f"https://www.xt.com/en/futures/trade/{base.lower()}_usdt"
    return {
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

def send_telegram_msg(text: str, reply_markup: dict = None, pin: bool = False) -> int:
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
            try:
                requests.post(
                    f"https://api.telegram.org/bot{BOT_TOKEN}/pinChatMessage",
                    json={"chat_id": CHANNEL_ID, "message_id": msg_id, "disable_notification": True},
                    timeout=10
                )
            except Exception as pe:
                print(f"[TELEGRAM] Pin warning: {pe}")
        return msg_id
    except Exception as e:
        print(f"[TELEGRAM] Request Exception: {e}")
        return 0

def send_telegram_photo(photo_url: str, caption: str, reply_markup: dict = None) -> int:
    if not BOT_TOKEN or not CHANNEL_ID:
        print("[TELEGRAM] Warning: BOT_TOKEN or CHANNEL_ID not set. Printing photo locally:")
        print(f"Photo: {photo_url}\nCaption: {caption}")
        return 0

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
    payload = {
        "chat_id": CHANNEL_ID,
        "photo": photo_url,
        "caption": caption,
        "parse_mode": "HTML"
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup

    try:
        resp = requests.post(url, json=payload, timeout=20)
        data = resp.json()
        if data.get("ok"):
            return data.get("result", {}).get("message_id", 0)
        else:
            print(f"[TELEGRAM] Photo Send Error: {data.get('description')}, falling back to text.")
            return send_telegram_msg(caption, reply_markup=reply_markup)
    except Exception as e:
        print(f"[TELEGRAM] Photo Exception: {e}, falling back to text.")
        return send_telegram_msg(caption, reply_markup=reply_markup)
