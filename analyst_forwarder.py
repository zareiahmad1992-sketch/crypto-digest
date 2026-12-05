#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Target Analyst Forwarder Engine
- Monitors 6 verified crypto analyst channels every 5 minutes
- Supports photos/charts + text captions with clean inline source buttons [📍 منبع]
- Strict ad & spam filtering (VIP, courses, discount codes, promo contacts)
- Persistent JSON state management committed automatically to GitHub
"""
import os
import sys
import json
import time
import re
import html
import requests
from bs4 import BeautifulSoup
from analyst_intelligence import record_analyst_post

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHANNEL_ID = os.getenv("CHANNEL_ID") or "-1004304924585"

DATA_DIR = "data"
STATE_FILE = os.path.join(DATA_DIR, "analysts_state.json")

TARGET_CHANNELS = [
    {"username": "vebinar1404", "name": "وبینار تحلیلی"},
    {"username": "drarashamini", "name": "دکتر آرش امینی"},
    {"username": "rtmyashtrader", "name": "راستین تریدر"},
    {"username": "bitfa", "name": "بیت‌فا"},
    {"username": "hamyar_crypto", "name": "همیار کریپتو"},
    {"username": "arzdigital", "name": "ارزدیجیتال"},
]

AD_KEYWORDS = [
    "تبلیغ", "ادمین", "رزرو تبلیغات", "تخفیف", "کد تخفیف", "ثبت نام دوره",
    "پکیج آموزشی", "سیگنال vip", "عضویت vip", "کانال خصوصی", "مشاوره خصوصی",
    "تخفیف ویژه", "پشتیبانی دوره", "ظرفیت محدود", "همکاری در فروش"
]

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
})

def is_spam_or_ad(text: str) -> bool:
    """Check if the post contains promotional or ad content."""
    lower_text = text.lower()
    for kw in AD_KEYWORDS:
        if kw in lower_text:
            return True
    return False

def load_seen_posts() -> set:
    os.makedirs(DATA_DIR, exist_ok=True)
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
                if isinstance(d, list):
                    return set(d)
                if isinstance(d, dict):
                    return set(d.get("seen_ids", []))
        except Exception:
            pass
    return set()

def save_seen_posts(seen: set):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(seen)[-2000:], f, indent=2, ensure_ascii=False)

def format_caption(analyst_name: str, raw_text: str) -> str:
    clean_text = raw_text.strip()
    clean_text = re.sub(r"مشاهده\s*پست\s*در\s*کانال.*", "", clean_text, flags=re.IGNORECASE)
    clean_text = re.sub(r"https?://t\.me/[^\s]+", "", clean_text).strip()
    
    escaped = html.escape(clean_text)
    if len(escaped) > 950:
        escaped = escaped[:920] + "..."
    
    return (
        f"🎙 <b>دیدگاه تحلیلی | {html.escape(analyst_name)}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"{escaped}\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🆔 @crypto_digest_ir"
    )

def send_telegram_post(caption: str, photo_url: str = None, source_url: str = "") -> bool:
    if not BOT_TOKEN or not CHANNEL_ID:
        print("[!] Telegram credentials missing; post remains pending.")
        return False
    btn = {"inline_keyboard": [[{"text": "📍 منبع", "url": source_url}]]} if source_url else None
    
    if photo_url:
        url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
        payload = {
            "chat_id": CHANNEL_ID,
            "photo": photo_url,
            "caption": caption,
            "parse_mode": "HTML"
        }
        if btn:
            payload["reply_markup"] = btn
        try:
            r = SESSION.post(url, json=payload, timeout=15)
            if r.status_code == 200 and r.json().get("ok"):
                return True
        except Exception as e:
            print(f"[!] Photo send error: {e}")

    # Fallback to Text message
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHANNEL_ID,
        "text": caption,
        "parse_mode": "HTML",
        "disable_web_page_preview": False if photo_url else True
    }
    if btn:
        payload["reply_markup"] = btn
    
    try:
        r = SESSION.post(url, json=payload, timeout=15)
        return bool(r.status_code == 200 and r.json().get("ok"))
    except Exception as e:
        print(f"[!] Text send error: {e}")
        return False

def fetch_channel_posts(username: str) -> list:
    url = f"https://t.me/s/{username}"
    try:
        r = SESSION.get(url, timeout=12)
        if r.status_code != 200:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        messages = soup.select(".tgme_widget_message[data-post]")
        posts = []
        for msg in messages:
            post_id = msg.get("data-post", "")
            text_el = msg.select_one(".tgme_widget_message_text")
            
            # Extract optional photo
            photo_url = None
            photo_el = msg.select_one(".tgme_widget_message_photo_wrap")
            if photo_el and "background-image:url('" in photo_el.get("style", ""):
                style = photo_el["style"]
                m = re.search(r"background-image:url\('([^']+)'\)", style)
                if m:
                    photo_url = m.group(1)

            text = text_el.get_text("\n", strip=True) if text_el else ""
            if not text and not photo_url:
                continue
            if len(text) < 20 and not photo_url:
                continue

            posts.append({
                "post_id": post_id,
                "text": text,
                "photo_url": photo_url,
                "url": f"https://t.me/{post_id}",
            })
        return posts
    except Exception as e:
        print(f"[!] Fetch error @{username}: {e}")
        return []

def main():
    print("=" * 65)
    print("🚀 اجرای موتور رصد و فوروارد تحلیل‌گران معتبر...")
    print("=" * 65)
    
    seen = load_seen_posts()
    is_initial_run = (len(seen) == 0)
    new_forwarded = 0

    for ch in TARGET_CHANNELS:
        posts = fetch_channel_posts(ch["username"])
        print(f"[*] کانال @{ch['username']} ({ch['name']}): دریافت {len(posts)} پست اخیر.")
        
        if is_initial_run and posts:
            # On first run, seed all historical posts into seen EXCEPT the single latest one
            for p in posts[:-1]:
                seen.add(p["post_id"])
            posts_to_process = [posts[-1]]
        else:
            posts_to_process = posts[-5:]

        for p in posts_to_process:
            pid = p["post_id"]
            if pid in seen:
                continue
            if is_spam_or_ad(p["text"]):
                seen.add(pid)
                print(f"  🚫 پست تبلیغاتی نادیده گرفته شد: {pid}")
                continue

            idea = record_analyst_post(ch["username"], pid, p["url"], p["text"])
            caption = format_caption(ch["name"], p["text"])
            if idea.get("candidate") and idea.get("confidence", 0) >= 50:
                targets = ", ".join(str(x) for x in idea.get("take_profits", [])) or "نامشخص"
                parsed = (
                    f"\n\n🧠 <b>برداشت ماشینی (نیازمند بررسی):</b> "
                    f"{idea['symbol']} {idea['side']} | ورود: {idea.get('entry') or 'نامشخص'} "
                    f"| SL: {idea.get('stop_loss') or 'نامشخص'} | TP: {targets} "
                    f"| اطمینان استخراج: {idea['confidence']}%"
                )
                caption += parsed
            if send_telegram_post(caption, photo_url=p["photo_url"], source_url=p["url"]):
                print(f"  ✅ پست جدید فوروارد شد: {pid} از @{ch['username']}")
                seen.add(pid)
                new_forwarded += 1
                time.sleep(2.0)
            else:
                print(f"  ⚠️ ارسال ناموفق؛ پست برای تلاش بعدی نگه داشته شد: {pid}")

    save_seen_posts(seen)
    print("=" * 65)
    print(f"🎯 پایان عملیات رصد. مجموع پست‌های جدید ارسالی: {new_forwarded}")
    print("=" * 65)

if __name__ == "__main__":
    main()
