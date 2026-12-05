#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TradingView Mirror Engine
- Scrapes top institutional trade ideas for XAUUSD, BTCUSD, and EURUSD
- Sanitizes titles (prevents numeric-only titles like '67' or '37')
- Uses clean inline buttons for source links
"""

import os
import sys
import json
import time
import re
import requests
from bs4 import BeautifulSoup
from datetime import datetime, timezone, timedelta

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
BOT_TOKEN = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN", "")
CHANNEL_ID = os.getenv("CHANNEL_ID") or os.getenv("TELEGRAM_CHANNEL_ID", "")

DATA_DIR = "data"
SENT_IDEAS_FILE = os.path.join(DATA_DIR, "sent_tv_ideas.json")

SYMBOLS = [
    {"sym": "XAUUSD", "name": "انس طلا جهانی", "url_sym": "XAUUSD"},
    {"sym": "BTCUSD", "name": "بیت‌کوین", "url_sym": "BTCUSD"},
    {"sym": "EURUSD", "name": "یورو / دلار", "url_sym": "EURUSD"},
]

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
})


def escape_html(text: str) -> str:
    if not text:
        return ""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def load_sent_ideas() -> set:
    if os.path.exists(SENT_IDEAS_FILE):
        try:
            with open(SENT_IDEAS_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
                return set(d if isinstance(d, list) else d.get("sent", []))
        except Exception:
            pass
    return set()


def save_sent_ideas(sent: set):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(SENT_IDEAS_FILE, "w", encoding="utf-8") as f:
        json.dump(list(sent)[-1000:], f, indent=2, ensure_ascii=False)


def _sanitize_tv_title(title: str, href: str) -> str:
    """Ensure titles are meaningful and never pure numbers or comment counters."""
    t = (title or "").strip()
    if len(t) < 5 or t.isdigit() or re.fullmatch(r"[\d.,KkMm+\s]+", t):
        slug = href.rstrip("/").split("/")[-1]
        parts = slug.split("-", 1)
        t = parts[1].replace("-", " ").strip() if len(parts) > 1 else slug.replace("-", " ").strip()
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) >= 4 else "تحلیل تکنیکال و سناریوی معاملاتی"


def send_telegram(text: str, reply_markup=None) -> bool:
    bot_token = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN") or BOT_TOKEN
    channel_id = os.getenv("CHANNEL_ID") or os.getenv("TELEGRAM_CHANNEL_ID") or CHANNEL_ID
    if not bot_token or not channel_id:
        print(f"[TG-LOCAL-TV]\n{text}\nMarkup: {reply_markup}")
        return False

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": channel_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": False,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup

    for attempt in range(1, 4):
        try:
            r = SESSION.post(url, json=payload, timeout=15)
            if r.status_code == 200 and r.json().get("ok"):
                return True
            if r.status_code == 429:
                time.sleep(3)
                continue
            if r.status_code == 400:
                plain = dict(payload)
                plain.pop("parse_mode", None)
                plain["text"] = re.sub(r"<[^>]+>", "", text)
                r_fb = SESSION.post(url, json=plain, timeout=15)
                if r_fb.status_code == 200:
                    return True
            time.sleep(1.5 * attempt)
        except Exception:
            time.sleep(1.5 * attempt)
    return False


def fetch_symbol_ideas(sym_info: dict) -> list:
    url = f"https://www.tradingview.com/symbols/{sym_info['url_sym']}/ideas/"
    ideas = []
    try:
        r = SESSION.get(url, timeout=15)
        if r.status_code != 200:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        for card in soup.select("article, .card-container, div[data-widget-type='idea']"):
            link = card.select_one("a[href*='/chart/']") or card.select_one("a[href*='/ideas/']")
            if not link:
                continue
            href = link.get("href", "")
            if not href.startswith("http"):
                href = f"https://www.tradingview.com{href}"
            raw_title = link.get_text(strip=True)
            title = _sanitize_tv_title(raw_title, href)
            idea_id = href.rstrip("/").split("/")[-1]
            if idea_id and len(title) >= 4:
                ideas.append({
                    "id": idea_id,
                    "title": title,
                    "url": href,
                    "sym": sym_info["sym"],
                    "sym_name": sym_info["name"],
                })
        return ideas
    except Exception as e:
        print(f"[!] TV scrape error {sym_info['sym']}: {e}")
        return []


def main():
    print("[*] TradingView ideas engine starting...")
    sent = load_sent_ideas()
    is_init = len(sent) == 0
    sent_count = 0

    for s_info in SYMBOLS:
        ideas = fetch_symbol_ideas(s_info)
        print(f"[*] Symbol {s_info['sym']}: found {len(ideas)} ideas.")
        for idea in ideas[:2]:
            iid = idea["id"]
            if iid in sent:
                continue
            if is_init:
                sent.add(iid)
                continue

            msg = (
                f"💡 <b>ایده معاملاتی برتر TradingView</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"💎 نماد: <b>#{idea['sym']}</b> ({idea['sym_name']})\n"
                f"📝 عنوان ایده: <b>{escape_html(idea['title'])}</b>\n"
                f"🔍 بررسی کامل سناریو، سطوح حد سود/ضرر و چارت تکنیکال در تریدینگ‌ویو:\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"🆔 @crypto_digest_ir"
            )
            btn = {"inline_keyboard": [[{"text": "📊 مشاهده تحلیل در تریدینگ‌ویو", "url": idea["url"]}]]}
            if send_telegram(msg, reply_markup=btn):
                print(f"[+] Sent TV Idea: {idea['sym']} - {idea['title']}")
                sent.add(iid)
                sent_count += 1
                time.sleep(1.5)
            else:
                print(f"[!] Idea {iid} not delivered; it will be retried.")

    save_sent_ideas(sent)
    print(f"[+] TV Ideas completed. Sent {sent_count} new ideas.")


if __name__ == "__main__":
    main()
