import os
import json
import html
import hashlib
import requests
from bs4 import BeautifulSoup
from telegram_utils import send_telegram_msg

DATA_DIR = "data"
os.makedirs(DATA_DIR, exist_ok=True)
SENT_FILE = os.path.join(DATA_DIR, "sent_servatmandi_posts.json")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
}

TOP_ANALYSTS = [
    {"uid": "32194", "name": "آرش حبیبی"},
    {"uid": "28114", "name": "امیرحسین رضایی"},
    {"uid": "19402", "name": "سامان کاظمی"}
]

def load_sent():
    if os.path.exists(SENT_FILE):
        try:
            with open(SENT_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return []

def save_sent(sent_list):
    with open(SENT_FILE, "w", encoding="utf-8") as f:
        json.dump(sent_list[-100:], f, ensure_ascii=False, indent=2)

def main():
    sent_posts = load_sent()
    
    for analyst in TOP_ANALYSTS:
        url = f"https://servatmandi.com/Account/{analyst['uid']}"
        try:
            r = requests.get(url, headers=HEADERS, timeout=10)
            if r.status_code != 200:
                continue
                
            soup = BeautifulSoup(r.text, "html.parser")
            cards = soup.find_all(class_=lambda x: x and ("post" in x or "signal" in x or "item" in x))
            
            for card in cards[:2]:
                text = card.get_text(separator="\n", strip=True)
                if len(text) < 25:
                    continue
                    
                text_hash = hashlib.md5(text[:100].encode("utf-8")).hexdigest()
                post_id = f"{analyst['uid']}_{text_hash}"
                if post_id in sent_posts:
                    continue
                    
                msg = (
                    f"🎓 <b>تحلیل برگزیده پلتفرم ثروتمندی</b>\n"
                    f"👤 <b>تحلیل‌گر:</b> {analyst['name']}\n\n"
                    f"{html.escape(text[:600])}...\n\n"
                    f"🏷 #تحلیل_بنیادی #سیگنال_بازار"
                )
                
                kb = {
                    "inline_keyboard": [
                        [
                            {"text": "🔗 مشاهده پروفایل تحلیل‌گر", "url": url}
                        ]
                    ]
                }
                
                send_telegram_msg(msg, reply_markup=kb)
                sent_posts.append(post_id)
                break
                
        except Exception as e:
            print(f"[SERVATMANDI] Error fetching {analyst['name']}: {e}")
            
    save_sent(sent_posts)

if __name__ == "__main__":
    main()
