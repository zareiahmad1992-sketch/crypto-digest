import os
import re
import requests

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
CHANNEL_ID = os.environ.get("CHANNEL_ID", "").strip()

def sanitize_html(text: str) -> str:
    if not text:
        return ""
    # حذف تگ‌های ناقص یا بازمانده
    cleaned = re.sub(r'<(?!\/?(b|strong|i|em|code|pre|a))[^>]*>', '', text)
    return cleaned

def send_message(text: str, parse_mode: str = "HTML", pin: bool = False, reply_markup: dict = None, disable_web_page_preview: bool = True):
    if not BOT_TOKEN or not CHANNEL_ID:
        print("[TELEGRAM] BOT_TOKEN or CHANNEL_ID not set. Skipping send.")
        return None
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHANNEL_ID,
        "text": text,
        "parse_mode": parse_mode,
        "disable_web_page_preview": disable_web_page_preview
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup

    try:
        r = requests.post(url, json=payload, timeout=12)
        res = r.json()
        if res.get("ok"):
            msg_id = res["result"]["message_id"]
            if pin:
                pin_url = f"https://api.telegram.org/bot{BOT_TOKEN}/pinChatMessage"
                requests.post(pin_url, json={"chat_id": CHANNEL_ID, "message_id": msg_id, "disable_notification": True}, timeout=10)
            return res["result"]
        else:
            print(f"[TELEGRAM ERROR] {res.get('description')}")
            # فال‌بک به متن ساده در صورت خطای تگ
            if parse_mode == "HTML":
                payload["parse_mode"] = ""
                r2 = requests.post(url, json=payload, timeout=10)
                if r2.json().get("ok"):
                    return r2.json()["result"]
    except Exception as e:
        print(f"[TELEGRAM EXCEPTION] {e}")
    return None

def send_photo(photo_url: str, caption: str = "", parse_mode: str = "HTML", pin: bool = False, reply_markup: dict = None):
    if not BOT_TOKEN or not CHANNEL_ID:
        print("[TELEGRAM] BOT_TOKEN or CHANNEL_ID not set. Skipping send.")
        return None
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
    payload = {
        "chat_id": CHANNEL_ID,
        "photo": photo_url,
        "caption": caption[:1020],
        "parse_mode": parse_mode
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup

    try:
        r = requests.post(url, json=payload, timeout=15)
        res = r.json()
        if res.get("ok"):
            msg_id = res["result"]["message_id"]
            if pin:
                pin_url = f"https://api.telegram.org/bot{BOT_TOKEN}/pinChatMessage"
                requests.post(pin_url, json={"chat_id": CHANNEL_ID, "message_id": msg_id, "disable_notification": True}, timeout=10)
            return res["result"]
        else:
            # در صورت خطا روی عکس، متن را ارسال کن
            return send_message(caption, parse_mode=parse_mode, pin=pin, reply_markup=reply_markup)
    except Exception:
        return send_message(caption, parse_mode=parse_mode, pin=pin, reply_markup=reply_markup)

# Aliasها برای سازگاری کامل
send_telegram_message = send_message
send_telegram_photo = send_photo
send_telegram_msg = send_message
send_telegram_photo_msg = send_photo
