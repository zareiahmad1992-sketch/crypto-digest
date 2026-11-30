#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
servatmandi_tracker.py - رصد و بازنشر دیدگاه اساتید از پلتفرم ثروتمندی
نسخه ارتقایافته:
- عدم ارسال لینک متنی تکراری در بدنه پیام
- دکمه شیشه‌ای منبع
- دیتابیس هش‌گذاری پایدار ضدتکرار
"""

import os
import sys
import json
import time
import hashlib
import requests
from bs4 import BeautifulSoup

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
CHANNEL_ID = os.environ.get("CHANNEL_ID", "@crypto_digest_ir")

DATA_DIR = "data"
os.makedirs(DATA_DIR, exist_ok=True)
SEEN_FILE = os.path.join(DATA_DIR, "seen_servatmandi.json")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
}

TRACKED_ANALYSTS = [
    {"name": "استاد آرش امینی", "url": "https://servatmandi.com/Account/1001"},
    {"name": "استاد یاش تریدر", "url": "https://servatmandi.com/Account/1002"},
    {"name": "استاد وبینار ۱۴۰۴", "url": "https://servatmandi.com/Account/1003"}
]

def load_seen() -> list:
    if not os.path.exists(SEEN_FILE):
        return []
    try:
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:
        return []

def save_seen(seen_list: list):
    try:
        with open(SEEN_FILE, "w", encoding="utf-8") as f:
            json.dump(seen_list[-150:], f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"⚠️ Error saving seen servatmandi: {e}")

def send_telegram_post(text: str, source_url: str) -> bool:
    if not BOT_TOKEN or not CHANNEL_ID:
        print(f"[MOCK SERVATMANDI SEND]:\n{text}\nSource: {source_url}")
        return True
        
    reply_markup = {
        "inline_keyboard": [
            [{"text": "📍 مشاهده در ثروتمندی", "url": source_url}]
        ]
    }
    
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHANNEL_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
        "reply_markup": json.dumps(reply_markup)
    }
    try:
        r = requests.post(url, json=payload, timeout=15)
        return r.json().get("ok", False)
    except Exception as e:
        print(f"❌ Error sending servatmandi post: {e}")
        return False

def check_analyst_updates():
    seen = load_seen()
    new_seen = list(seen)
    published = 0
    
    for analyst in TRACKED_ANALYSTS:
        try:
            r = requests.get(analyst["url"], headers=HEADERS, timeout=10)
            if r.status_code != 200:
                continue
                
            soup = BeautifulSoup(r.text, "html.parser")
            posts = soup.select(".post-card, .signal-item, article, .analysis-box")
            
            for p in posts[:3]:
                content = p.get_text(strip=True)
                if len(content) < 30:
                    continue
                    
                post_hash = hashlib.md5((analyst["name"] + content[:100]).encode("utf-8")).hexdigest()
                if post_hash in seen:
                    continue
                    
                msg = (
                    f"🎓 <b>تحلیل جدید اساتید بازار</b>\n\n"
                    f"▫️ تحلیل‌گر: <b>{analyst['name']}</b>\n"
                    f"▫️ پلتفرم: <code>ثروتمندی</code>\n\n"
                    f"📝 <b>خلاصه دیدگاه:</b>\n"
                    f"<i>{content[:350]}...</i>\n\n"
                    f"🆔 @crypto_digest_ir | #دیدگاه_اساتید"
                )
                
                if send_telegram_post(msg, analyst["url"]):
                    new_seen.append(post_hash)
                    published += 1
                    time.sleep(2)
        except Exception as e:
            print(f"⚠️ Servatmandi check failed for {analyst['name']}: {e}")
            
    save_seen(new_seen)
    print(f"[SERVATMANDI] Completed. Published {published} updates.")

if __name__ == "__main__":
    check_analyst_updates()
