import os
import sys
import json
import time
import re
import requests
from bs4 import BeautifulSoup
from datetime import datetime, timezone

BOT_TOKEN = os.getenv("BOT_TOKEN")
CHANNEL_ID = os.getenv("CHANNEL_ID")
PREVIEW_MODE = "--preview" in sys.argv or not (BOT_TOKEN and CHANNEL_ID)

DATA_FILE = "data/sent_servatmandi_posts.json"
os.makedirs("data", exist_ok=True)

TOP_EXPERTS = [
    "Raha Gilan", "K...Sarmast", "فرزاد علیزاده", "Mr.Elliott",
    "AMIR E", "محمد اسد پور", "زهرا احمدی", "Mohammad 40110",
    "K Prime", "کیهان"
]

def load_sent():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                return set(json.load(f))
        except Exception:
            return set()
    return set()

def save_sent(sent_set):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(list(sent_set)[-300:], f, ensure_ascii=False, indent=2)

def send_telegram(text):
    if PREVIEW_MODE:
        print("[Preview Mode - Servatmandi Message]:")
        print(text)
        print("-" * 55)
        return True
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHANNEL_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    try:
        r = requests.post(url, json=payload, timeout=20)
        return r.status_code == 200
    except Exception as e:
        print(f"TG Error: {e}")
        return False

def fetch_servatmandi_comments():
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "fa-IR,fa;q=0.9,en-US;q=0.8,en;q=0.7"
    }
    
    urls = [
        ("https://servatmandi.com/", "تالار عمومی و زنده بازار"),
        ("https://servatmandi.com/gold", "اتاق گفتگوی طلا و سکه"),
        ("https://servatmandi.com/dollar", "اتاق گفتگوی ارز و دلار")
    ]
    
    extracted_posts = []
    
    for url, room_title in urls:
        try:
            res = requests.get(url, headers=headers, timeout=12)
            if res.status_code != 200:
                continue
                
            soup = BeautifulSoup(res.text, "html.parser")
            
            # Extract comment containers
            comment_boxes = soup.select(".comment-item, .chat-item, .message-box, div[class*='comment'], div[class*='chat']")
            
            for box in comment_boxes:
                text_content = box.get_text(" ", strip=True)
                if not text_content or len(text_content) < 15:
                    continue
                    
                user_match = None
                user_level = 0
                
                # Check for top experts
                for expert in TOP_EXPERTS:
                    if expert.lower() in text_content.lower():
                        user_match = expert
                        break
                        
                # Extract level if present (e.g. سطح 85 or Level 85)
                lvl_search = re.search(r'سطح\s*[:\s]*(\d+)', text_content)
                if lvl_search:
                    user_level = int(lvl_search.group(1))
                    
                # Match if expert name found OR user level >= 55
                if user_match or user_level >= 55:
                    clean_text = text_content
                    # Cleanup duplicated names
                    if user_match:
                        clean_text = clean_text.replace(user_match, "").strip()
                        
                    post_id = f"{user_match or 'Expert'}_{hash(clean_text[:50])}"
                    
                    extracted_posts.append({
                        "id": post_id,
                        "author": user_match or "کاربر ارشد بازار",
                        "level": user_level if user_level > 0 else "برتر (+70)",
                        "room": room_title,
                        "content": clean_text[:350]
                    })
        except Exception as e:
            print(f"Error fetching from {url}: {e}")
            
    return extracted_posts

def main():
    sent_posts = load_sent()
    new_posts = fetch_servatmandi_comments()
    
    sent_count = 0
    for p in new_posts:
        if p["id"] in sent_posts:
            continue
            
        badge = "👑 💎" if (isinstance(p["level"], int) and p["level"] >= 80) else "🎖 ⭐️"
        
        msg = (
            f"{badge} <b>[دیدگاه اختصاصی تحلیل‌گران ثروتمندی]</b>\n\n"
            f"👤 <b>تحلیل‌گر:</b> <code>{p['author']}</code> (سطح: <b>{p['level']}</b>)\n"
            f"📍 <b>محل تحلیل:</b> <code>{p['room']}</code>\n\n"
            f"💬 <b>متن دیدگاه:</b>\n"
            f"«{p['content']}»\n\n"
            f"⚠️ <i>نظرات افراد با سطح بالا حاصل تجربه معاملاتی آنهاست؛ لطفاً با استراتژی شخصی تطبیق دهید.</i>\n\n"
            f"#تحلیلگران_ثروتمندی #طلا_دلار_سکه #سیگنال_بازار"
        )
        
        if send_telegram(msg):
            sent_posts.add(p["id"])
            sent_count += 1
            
    save_sent(sent_posts)
    print(f"Servatmandi tracker finished. Sent {sent_count} new posts.")

if __name__ == "__main__":
    main()
