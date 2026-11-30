import os
import re
import json
import requests
from bs4 import BeautifulSoup
from telegram_utils import send_photo, send_message

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
STATE_FILE = os.path.join(DATA_DIR, "analysts_state.json")

TARGET_CHANNELS = {
    "vebinar1404": {"name": "وبینار آینده طلا و دلار", "badge": "🪙 🇮🇷 [تحلیل بازار داخل • طلا، سکه و دلار]", "tags": "#طلای_ایران #دلار_آزاد #حباب_سکه"},
    "drarashamini": {"name": "دکتر آرش امینی", "badge": "💵 📊 [دیدگاه اقتصاد کلان و ارز • دکتر امینی]", "tags": "#اقتصاد_کلان #بازار_ارز #تحلیل_بنیادی"},
    "rtmyashtrader": {"name": "آرش تریدر", "badge": "🥇 🌍 [تحلیل انس جهانی طلا و فارکس]", "tags": "#انس_طلا #فارکس #XAUUSD"},
    "bitfa": {"name": "بیتفا", "badge": "💎 📈 [تحلیل تخصصی ساختار کریپتو]", "tags": "#بیت_کوین #تحلیل_کریپتو"},
    "hamyar_crypto": {"name": "همیار کریپتو", "badge": "💎 📊 [تکنیکال و سناریوهای مارکت • همیار کریپتو]", "tags": "#تکنیکال_کریپتو #آلت_کوین"},
    "arzdigital": {"name": "ارزدیجیتال فوری", "badge": "⚡️ 📡 [اخبار و رویدادهای فوری مارکت]", "tags": "#اخبار_فوری #رویداد_مارکت"}
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
}

def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_state(state):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

def fetch_channel_posts(channel_username: str):
    url = f"https://t.me/s/{channel_username}"
    posts = []
    try:
        r = requests.get(url, headers=HEADERS, timeout=8)
        if r.status_code == 200:
            soup = BeautifulSoup(r.text, "html.parser")
            message_divs = soup.find_all("div", class_="tgme_widget_message_wrap")
            for div in message_divs:
                msg = div.find("div", class_="tgme_widget_message")
                if not msg or not msg.get("data-post"):
                    continue
                post_id = int(msg.get("data-post").split("/")[-1])
                text_el = msg.find("div", class_="tgme_widget_message_text")
                text = text_el.get_text(separator="\n").strip() if text_el else ""

                photo_url = None
                photo_el = msg.find("a", class_="tgme_widget_message_photo_wrap")
                if photo_el and photo_el.get("style"):
                    m = re.search(r"background-image:url\('([^']+)'\)", photo_el["style"])
                    if m:
                        photo_url = m.group(1)

                if text or photo_url:
                    posts.append({
                        "id": post_id,
                        "text": text,
                        "photo": photo_url
                    })
    except Exception:
        pass
    return posts

def get_channel_posts(channel_username: str):
    return fetch_channel_posts(channel_username)

def process_and_forward():
    state = load_state()
    for ch_id, meta in TARGET_CHANNELS.items():
        posts = fetch_channel_posts(ch_id)
        if not posts:
            continue

        last_id = state.get(ch_id, posts[-1]["id"] - 1)
        for post in posts:
            if post["id"] > last_id:
                formatted_text = (
                    f"📡 <b>{meta['badge']}</b>\n\n"
                    f"{post['text'][:900]}\n\n"
                    f"{meta['tags']}\n"
                    f"🔗 <a href='https://t.me/{ch_id}/{post['id']}'>مشاهده پست در کانال مرجع</a>"
                )
                btn = {"inline_keyboard": [[{"text": f"📍 منبع: {meta['name']}", "url": f"https://t.me/{ch_id}/{post['id']}"}]]}

                if post["photo"]:
                    send_photo(post["photo"], caption=formatted_text, reply_markup=btn)
                elif post["text"]:
                    send_message(formatted_text, reply_markup=btn)

                state[ch_id] = post["id"]
                save_state(state)
                time.sleep(1)

    print("[ANALYSTS] Finished scanning target channels.")
    return True

if __name__ == "__main__":
    process_and_forward()
