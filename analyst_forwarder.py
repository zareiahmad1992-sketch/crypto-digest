#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Target Analyst Forwarder Engine
- Monitors 6 verified crypto analyst channels every 5 minutes
- Strips duplicate in-text links; relies purely on inline buttons [📍 منبع]
- Cleans and sanitizes raw HTML/entities to prevent Telegram HTTP 400 parse errors
- Deduplicates posts with persistent MD5 message storage
"""

import os
import sys
import json
import time
import re
import hashlib
import requests
from bs4 import BeautifulSoup
from datetime import datetime, timezone, timedelta

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
BOT_TOKEN = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN", "")
CHANNEL_ID = os.getenv("CHANNEL_ID") or os.getenv("TELEGRAM_CHANNEL_ID", "")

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

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
})


def escape_html(text: str) -> str:
    """Safely escape raw text to prevent Telegram HTML entity errors."""
    if not text:
        return ""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def load_seen_posts() -> set:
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
        json.dump(list(seen)[-2000:], f, indent=2, ensure_ascii=False)


def send_telegram(text: str, reply_markup=None) -> bool:
    bot_token = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN") or BOT_TOKEN
    channel_id = os.getenv("CHANNEL_ID") or os.getenv("TELEGRAM_CHANNEL_ID") or CHANNEL_ID
    if not bot_token or not channel_id:
        print(f"[TG-LOCAL-FORWARDER]\n{text}\nMarkup: {reply_markup}")
        return False

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": channel_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if reply_markup:
        payload["reply_markup"] = json.dumps(reply_markup)

    for attempt in range(1, 4):
        try:
            r = SESSION.post(url, json=payload, timeout=15)
            if r.status_code == 200 and r.json().get("ok"):
                return True
            if r.status_code == 429:
                time.sleep(3)
                continue
            if r.status_code == 400:
                plain_payload = dict(payload)
                plain_payload.pop("parse_mode", None)
                plain_payload["text"] = re.sub(r"<[^>]+>", "", text)
                r_fb = SESSION.post(url, json=plain_payload, timeout=15)
                if r_fb.status_code == 200 and r_fb.json().get("ok"):
                    return True
            time.sleep(1.5 * attempt)
        except Exception:
            time.sleep(1.5 * attempt)
    return False


def format_forward_post(analyst_name: str, channel_user: str, raw_text: str) -> str:
    """Format the forward post cleanly without duplicate links in text."""
    clean_text = raw_text.strip()
    # Remove any existing promo footers or duplicate source links
    clean_text = re.sub(r"مشاهده\s*پست\s*در\s*کانال.*", "", clean_text, flags=re.IGNORECASE)
    clean_text = re.sub(r"https?://t\.me/[^\s]+", "", clean_text).strip()
    escaped_body = escape_html(clean_text)

    # Limit body length to prevent Telegram cap issues
    if len(escaped_body) > 3000:
        escaped_body = escaped_body[:2950] + "..."

    return (
        f"🎙 <b>دیدگاه تحلیلی | {escape_html(analyst_name)}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"{escaped_body}\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🆔 @crypto_digest_ir"
    )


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
            if not text_el or not post_id:
                continue
            text = text_el.get_text("\n", strip=True)
            if len(text) < 25:
                continue
            posts.append({
                "post_id": post_id,
                "text": text,
                "url": f"https://t.me/{post_id}",
            })
        return posts
    except Exception as e:
        print(f"[!] Fetch error {username}: {e}")
        return []


def main():
    print("[*] Analyst forwarder engine starting...")
    seen = load_seen_posts()
    is_initial_run = len(seen) == 0
    new_found = 0

    for ch in TARGET_CHANNELS:
        posts = fetch_channel_posts(ch["username"])
        print(f"[*] Channel @{ch['username']} ({ch['name']}): fetched {len(posts)} posts.")
        for p in posts[-5:]:
            pid = p["post_id"]
            if pid in seen:
                continue
            seen.add(pid)
            if is_initial_run:
                continue  # Avoid flooding channel on very first cold-start

            msg_text = format_forward_post(ch["name"], ch["username"], p["text"])
            btn = {"inline_keyboard": [[{"text": "📍 منبع", "url": p["url"]}]]}
            if send_telegram(msg_text, reply_markup=btn):
                print(f"[+] Forwarded: {pid} from @{ch['username']}")
                new_found += 1
                time.sleep(1.0)

    save_seen_posts(seen)
    print(f"[+] Analyst forwarder completed. Sent: {new_found} new posts.")


if __name__ == "__main__":
    main()
