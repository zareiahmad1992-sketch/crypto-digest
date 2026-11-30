import os
os.makedirs("data", exist_ok=True)
import re
import json
import time
import html
from pathlib import Path
import requests
from bs4 import BeautifulSoup
from telegram_utils import send_telegram_msg, send_telegram_photo

STATE_FILE = Path("data/analysts_state.json")

CHANNELS = [
    {
        "handle": "vebinar1404",
        "name": "وبینار آینده طلا و دلار",
        "tag": "#طلای_ایران #دلار_آزاد #حباب_سکه",
        "badge": "🪙 🇮🇷 <b>[تحلیل بازار داخل • طلا، سکه و دلار]</b>"
    },
    {
        "handle": "drarashamini",
        "name": "دکتر آرش امینی",
        "tag": "#اقتصاد_کلان #بازار_ارز #تحلیل_بنیادی",
        "badge": "💵 📊 <b>[دیدگاه اقتصاد کلان و ارز • دکتر امینی]</b>"
    },
    {
        "handle": "rtmyashtrader",
        "name": "آرش تریدر (Rhythm Trader)",
        "tag": "#انس_طلا #فارکس #XAUUSD",
        "badge": "🥇 🌍 <b>[تحلیل انس جهانی طلا و فارکس]</b>"
    },
    {
        "handle": "bitfa",
        "name": "بیتفا (Bitfa)",
        "tag": "#بیت_کوین #تحلیل_کریپتو",
        "badge": "💎 📈 <b>[تحلیل تخصصی ساختار کریپتو]</b>"
    },
    {
        "handle": "hamyar_crypto",
        "name": "همیار کریپتو",
        "tag": "#تکنیکال_کریپتو #آلت_کوین",
        "badge": "💎 📊 <b>[تکنیکال و سناریوهای مارکت • همیار کریپتو]</b>"
    },
    {
        "handle": "arzdigital",
        "name": "ارزدیجیتال (فوری)",
        "tag": "#اخبار_فوری #رویداد_مارکت",
        "badge": "⚡️ 📡 <b>[اخبار و رویدادهای فوری مارکت]</b>"
    }
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "fa,en;q=0.9"
}

AD_FILTER = re.compile(r"کد تخفیف|ثبت نام در صرافی|تخفیف ویژه|خرید پکیج|واریز و برداشت|ایر‌دراپ|airdrop|پاداش دلاری|سیگنال VIP", re.I)

def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}

def save_state(s: dict):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")

def clean_text(raw: str) -> str:
    raw = re.sub(r"https?://t\.me/\S+", "", raw)
    raw = re.sub(r"@\w+", "", raw)
    return raw.strip()

def process_channel(ch: dict, state: dict) -> int:
    handle = ch["handle"]
    last_id = state.get(handle, 0)
    url = f"https://t.me/s/{handle}"
    
    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
        if r.status_code != 200:
            print(f"[FORWARDER] Error fetching @{handle}: HTTP {r.status_code}")
            return last_id

        soup = BeautifulSoup(r.text, "html.parser")
        msgs = soup.select(".tgme_widget_message")
        if not msgs:
            return last_id

        newest_id = last_id
        valid_posts = []

        for m in msgs:
            data_post = m.get("data-post", "")
            if "/" not in data_post:
                continue
            pid_str = data_post.split("/")[-1]
            if not pid_str.isdigit():
                continue
            pid = int(pid_str)

            if last_id > 0 and pid <= last_id:
                continue

            txt_el = m.select_one(".tgme_widget_message_text")
            raw_text = txt_el.get_text("\n").strip() if txt_el else ""
            
            if AD_FILTER.search(raw_text):
                if pid > newest_id:
                    newest_id = pid
                continue

            p_wrap = m.select_one(".tgme_widget_message_photo_wrap")
            photo_url = None
            if p_wrap and "background-image:url('" in p_wrap.get("style", ""):
                photo_url = p_wrap["style"].split("url('")[1].split("')")[0]

            if len(raw_text) < 15 and not photo_url:
                if pid > newest_id:
                    newest_id = pid
                continue

            valid_posts.append({
                "pid": pid,
                "text": clean_text(raw_text),
                "photo_url": photo_url,
                "post_url": f"https://t.me/{data_post}"
            })

            if pid > newest_id:
                newest_id = pid

        if last_id == 0 and valid_posts:
            valid_posts = valid_posts[-1:]

        for post in valid_posts:
            safe_body = html.escape(post['text'])
            # برای عکس‌ها متن را کوتاه می‌کنیم تا کپشن از ۱۰۲۴ رد نشود
            if post["photo_url"]:
                if len(safe_body) > 650:
                    safe_body = safe_body[:650] + "..."
            else:
                if len(safe_body) > 3000:
                    safe_body = safe_body[:3000] + "..."

            msg = (
                f"{ch['badge']}\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"{safe_body}\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"🏷 <b>منبع معتبر:</b> {ch['name']}\n"
                f"{ch['tag']}"
            )
            
            kb = {
                "inline_keyboard": [
                    [{"text": f"📢 مشاهده در کانال اصلی ({ch['name']})", "url": post['post_url']}]
                ]
            }

            if post["photo_url"]:
                send_telegram_photo(post["photo_url"], msg, reply_markup=kb)
            else:
                send_telegram_msg(msg, reply_markup=kb)

            print(f"[FORWARDER] Forwarded post {post['pid']} from @{handle}")
            time.sleep(1.5)

        return newest_id

    except Exception as e:
        print(f"[FORWARDER] Exception for @{handle}: {e}")
        return last_id

def main():
    state = load_state()
    updated_state = dict(state)
    
    for ch in CHANNELS:
        new_last_id = process_channel(ch, state)
        updated_state[ch["handle"]] = new_last_id

    save_state(updated_state)

if __name__ == "__main__":
    main()
