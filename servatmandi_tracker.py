import urllib.request
import json
import re
import html
import ssl
import os
import hashlib
from datetime import datetime, timezone, timedelta

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
STATE_FILE = "servatmandi_sent_posts.json"

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHANNEL_ID = os.getenv("TELEGRAM_CHANNEL_ID")

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "text/html,application/json,*/*",
    "Accept-Language": "fa,en;q=0.9"
}

# Verified Top Analysts (Level 50+) on Servatmandi
TOP_ANALYSTS = {
    "119714": {"name": "Raha Gilan", "min_level": 108},
    "122261": {"name": "K...Sarmast", "min_level": 85},
    "77248":  {"name": "فرزاد علیزاده", "min_level": 85},
    "86805":  {"name": "Mr.Elliott", "min_level": 82},
    "77085":  {"name": "AMIR E", "min_level": 79},
    "27920":  {"name": "محمد اسد پور", "min_level": 78},
    "39110":  {"name": "زهرا احمدی", "min_level": 71},
    "40110":  {"name": "Mohammad 40110", "min_level": 68},
    "120272": {"name": "K Prime", "min_level": 61},
    "113454": {"name": "کیهان", "min_level": 59}
}

def send_telegram(text):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHANNEL_ID:
        print("[INFO] Telegram credentials missing. Printing locally:\n" + text)
        return True
    try:
        api_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        payload = json.dumps({
            "chat_id": TELEGRAM_CHANNEL_ID,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": False
        }).encode('utf-8')
        req = urllib.request.Request(api_url, data=payload, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, context=ctx, timeout=10) as resp:
            return resp.status == 200
    except Exception as e:
        print(f"[ERROR] Telegram send failed: {e}")
        return False

def track_servatmandi():
    now_tehran = datetime.now(TEHRAN_TZ)
    time_str = now_tehran.strftime("%H:%M")
    date_str = now_tehran.strftime("%Y/%m/%d")

    sent_hashes = set()
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                sent_hashes = set(json.load(f))
        except Exception:
            sent_hashes = set()

    # Track analyst profiles and recent comments
    new_sent = list(sent_hashes)
    found_count = 0

    for uid, info in TOP_ANALYSTS.items():
        url = f"https://servatmandi.com/Account/{uid}"
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, context=ctx, timeout=10) as res:
                page_html = res.read().decode('utf-8', errors='ignore')
        except Exception as e:
            print(f"[WARN] Failed fetching profile {uid}: {e}")
            continue

        # Look for comment text blocks
        comment_matches = re.findall(r'<div[^>]*class="[^"]*(?:comment|post|message|text-body)[^"]*"[^>]*>(.*?)</div>', page_html, re.DOTALL)
        for block in comment_matches[:3]:
            clean_text = html.unescape(re.sub(r'<[^>]+>', ' ', block))
            clean_text = re.sub(r'\s+', ' ', clean_text).strip()
            if len(clean_text) < 15:
                continue

            post_hash = hashlib.md5(f"{uid}:{clean_text[:100]}".encode('utf-8')).hexdigest()
            if post_hash in sent_hashes:
                continue

            msg = f"""🗣 <b>دیده‌بان تحلیل‌گران پلتفرم ثروتمندی</b>
━━━━━━━━━━━━━━━━━━━━━
👤 تحلیل‌گر: <b>{info['name']}</b> (مدال سطح: 🎖 <b>{info['min_level']}</b>)
📅 تاریخ: <code>{date_str}</code> | ساعت: <code>{time_str}</code>

💬 <b>دیدگاه / تحلیل مطرح‌شده:</b>
«{clean_text[:600]}»

🔗 <a href="{url}">مشاهده پروفایل و سوابق تحلیل‌گر در ثروتمندی</a>
━━━━━━━━━━━━━━━━━━━━━
🤖 <i>رصد خودکار تحلیل‌گران برتر بازارهای مالی</i>"""

            if send_telegram(msg):
                sent_hashes.add(post_hash)
                new_sent.append(post_hash)
                found_count += 1

    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(new_sent[-200:], f, ensure_ascii=False, indent=2)

    print(f"[SUCCESS] Servatmandi tracker finished. New posts sent: {found_count}")

if __name__ == "__main__":
    track_servatmandi()
