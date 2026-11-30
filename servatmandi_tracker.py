import os
import json
import hashlib
import requests
from bs4 import BeautifulSoup
from telegram_utils import send_message

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
STATE_FILE = os.path.join(DATA_DIR, "sent_servatmandi_posts.json")

ANALYSTS = [
    {"uid": "3491", "name": "امیرحسین بردبار", "role": "تحلیل‌گر بازارهای مالی"},
    {"uid": "1280", "name": "مهدی ساسانی", "role": "تحلیل‌گر ارشد بازار سرمایه"}
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
}

def load_sent():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []

def save_sent(sent):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(sent[-100:], f, ensure_ascii=False, indent=2)

def fetch_analyst_posts(uid: str):
    url = f"https://servatmandi.com/Account/{uid}"
    posts = []
    try:
        r = requests.get(url, headers=HEADERS, timeout=8)
        if r.status_code == 200:
            soup = BeautifulSoup(r.text, "html.parser")
            items = soup.find_all("div", class_="post-content") or soup.find_all("div", class_="card")
            for item in items[:4]:
                txt = item.get_text(separator="\n").strip()
                if len(txt) > 30:
                    h = hashlib.md5(txt[:100].encode('utf-8')).hexdigest()
                    posts.append({"hash": h, "text": txt})
    except Exception:
        pass
    return posts

def get_analyst_posts(uid: str):
    return fetch_analyst_posts(uid)

def process_servatmandi():
    sent = load_sent()
    for a in ANALYSTS:
        posts = fetch_analyst_posts(a["uid"])
        for p in posts:
            if p["hash"] not in sent:
                msg = (
                    f"💼 <b>دیدگاه تحلیل‌گر برتر • ثروتمندی</b>\n\n"
                    f"👤 تحلیل‌گر: <b>{a['name']}</b> ({a['role']})\n\n"
                    f"{p['text'][:850]}\n\n"
                    f"🆔 @crypto_digest_ir | #ثروتمندی #{a['name'].replace(' ', '_')}"
                )
                btn = {"inline_keyboard": [[{"text": "🔗 مشاهده پروفایل تحلیل‌گر", "url": f"https://servatmandi.com/Account/{a['uid']}"}]]}
                send_message(msg, reply_markup=btn)
                sent.append(p["hash"])
                save_sent(sent)
                break
    print("[SERVATMANDI] Processed analysts posts.")
    return True

if __name__ == "__main__":
    process_servatmandi()
