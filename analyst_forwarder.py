import os
import json
import re
import requests
from bs4 import BeautifulSoup
from datetime import datetime, timezone
from telegram_utils import send_telegram_msg

TRACKED_FILE = "data/forwarded_posts.json"

# 🔴 لیست کانال‌های هدفی که می‌خواهید رصد شوند (یوزرنیم بدون @)
# می‌توانید هر کانال عمومی تلگرام را به این لیست اضافه یا کم کنید
TARGET_CHANNELS = [
    "arzdigital",        # اخبار فوری ارز دیجیتال
    "wallexchange",      # تحلیل‌های والکس
    "bitpin_market",     # تحلیل‌های بیت‌پین
    "nobitex_market",    # نوبیتکس
    "tahlilbazaar",      # تحلیل بازار
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "fa,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8"
}

def load_tracked_posts() -> dict:
    if os.path.exists(TRACKED_FILE):
        try:
            with open(TRACKED_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def save_tracked_posts(data: dict):
    os.makedirs("data", exist_ok=True)
    with open(TRACKED_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

def clean_html_text(raw_html: str) -> str:
    soup = BeautifulSoup(raw_html, "html.parser")
    # تبدیل تگ‌های br به خط جدید
    for br in soup.find_all("br"):
        br.replace_with("\n")
    return soup.get_text().strip()

def fetch_latest_channel_posts(channel: str, last_seen_id: int) -> list:
    url = f"https://t.me/s/{channel}"
    posts = []
    
    try:
        resp = requests.get(url, headers=HEADERS, timeout=12)
        if resp.status_code != 200:
            print(f"[FORWARDER] Error fetching @{channel}: Status {resp.status_code}")
            return []

        soup = BeautifulSoup(resp.text, "html.parser")
        msg_divs = soup.find_all("div", class_="tgme_widget_message")

        for div in msg_divs:
            data_post = div.get("data-post", "") # e.g. "arzdigital/12345"
            if not data_post or "/" not in data_post:
                continue

            try:
                post_id = int(data_post.split("/")[-1])
            except ValueError:
                continue

            # فقط پست‌هایی که بعد از آخرین پست دیده‌شده هستند
            if last_seen_id > 0 and post_id <= last_seen_id:
                continue

            # استخراج متن پیام
            text_div = div.find("div", class_="tgme_widget_message_text")
            if not text_div:
                continue

            text_content = clean_html_text(str(text_div))
            if len(text_content) < 15: # چشم‌پوشی از پیام‌های خیلی کوتاه یا استیکر
                continue

            # کوتاه کردن متن‌های بسیار طولانی
            if len(text_content) > 3500:
                text_content = text_content[:3500] + "...\n(ادامه در منبع)"

            posts.append({
                "channel": channel,
                "post_id": post_id,
                "text": text_content,
                "post_url": f"https://t.me/{data_post}"
            })

    except Exception as e:
        print(f"[FORWARDER] Exception for @{channel}: {e}")

    return posts

def main():
    tracked = load_tracked_posts()
    new_found = False

    for ch in TARGET_CHANNELS:
        last_id = tracked.get(ch, 0)
        posts = fetch_latest_channel_posts(ch, last_id)
        
        if not posts:
            continue

        # اگر برای بار اول این کانال اضافه شده، فقط آخرین پیام را می‌فرستیم تا اسپم نشود
        if last_id == 0:
            posts = posts[-1:]

        for p in posts:
            msg = (
                f"📡 <b>بازتاب تحلیل و اخبار فوری</b> (منبع: @{p['channel']})\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"{p['text']}\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"🔗 <a href='{p['post_url']}'>مشاهده پست اصلی در کانال منبع</a>"
            )
            
            # دکمه شیشه‌ای ارجاع به منبع
            kb = {
                "inline_keyboard": [
                    [{"text": f"📢 منبع اصلی: @{p['channel']}", "url": p['post_url']}]
                ]
            }
            
            send_telegram_msg(msg, reply_markup=kb)
            tracked[ch] = max(tracked.get(ch, 0), p["post_id"])
            new_found = True
            print(f"[FORWARDER] Forwarded post {p['post_id']} from @{ch}")

    if new_found:
        save_tracked_posts(tracked)
    else:
        print("[FORWARDER] No new posts detected across tracked channels.")

if __name__ == "__main__":
    main()
