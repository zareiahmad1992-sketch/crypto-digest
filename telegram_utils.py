import os
import requests
import html

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
CHANNEL_ID = os.environ.get("CHANNEL_ID", "").strip()

def send_telegram_msg(text, reply_markup=None, pin=False):
    if not BOT_TOKEN or not CHANNEL_ID:
        print("[TELEGRAM ERROR] BOT_TOKEN or CHANNEL_ID not configured.")
        return None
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
        r = requests.post(url, json=payload, timeout=12)
        res = r.json()
        if not res.get("ok"):
            print(f"[TELEGRAM FAIL] sendMessage: {res.get('description')}")
            return None
        msg_id = res.get("result", {}).get("message_id")
        if pin and msg_id:
            pin_url = f"https://api.telegram.org/bot{BOT_TOKEN}/pinChatMessage"
            requests.post(pin_url, json={"chat_id": CHANNEL_ID, "message_id": msg_id, "disable_notification": True}, timeout=8)
        return msg_id
    except Exception as e:
        print(f"[TELEGRAM EXCEPTION] {e}")
        return None

def send_telegram_photo(photo_url, caption, reply_markup=None):
    if not BOT_TOKEN or not CHANNEL_ID:
        return None
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
    safe_caption = caption[:1000] if len(caption) > 1000 else caption
    payload = {
        "chat_id": CHANNEL_ID,
        "photo": photo_url,
        "caption": safe_caption,
        "parse_mode": "HTML"
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        r = requests.post(url, json=payload, timeout=15)
        res = r.json()
        if res.get("ok"):
            return res.get("result", {}).get("message_id")
        print(f"[TELEGRAM PHOTO FAIL] {res.get('description')} -> Falling back to text")
    except Exception as e:
        print(f"[TELEGRAM PHOTO EXCEPTION] {e} -> Falling back to text")
    return send_telegram_msg(caption, reply_markup=reply_markup)

def create_signal_keyboard(symbol):
    sym = symbol.upper().replace("/USDT", "").replace("_USDT", "").replace("USDT", "")
    return {
        "inline_keyboard": [
            [
                {"text": f"📊 نمودار {sym} در TradingView", "url": f"https://www.tradingview.com/chart/?symbol=BINANCE:{sym}USDT"},
                {"text": "⚡️ معامله مستقیم در XT", "url": f"https://www.xt.com/en/trade/{sym.lower()}_usdt"}
            ],
            [
                {"text": "🎁 ثبت‌نام با تخفیف کارمزد صرافی XT", "url": "https://www.xt.com"},
                {"text": "💬 گروه گفت‌وگو و تحلیل", "url": "https://t.me"}
            ]
        ]
    }
