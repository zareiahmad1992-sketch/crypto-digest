import os
import re
import json
import html
import requests
from bs4 import BeautifulSoup
from telegram_utils import send_telegram_msg, send_telegram_photo

DATA_DIR = "data"
os.makedirs(DATA_DIR, exist_ok=True)
STATE_FILE = os.path.join(DATA_DIR, "analysts_state.json")

TARGET_CHANNELS = {
    "vebinar1404": {
        "name": "وبینار آینده طلا و دلار",
        "badge": "🪙 🇮🇷 [تحلیل بازار داخل • طلا، سکه و دلار]",
        "tag": "#طلای_ایران #دلار_آزاد #حباب_سکه"
    },
    "drarashamini": {
        "name": "دکتر آرش امینی",
        "badge": "💵 📊 [دیدگاه اقتصاد کلان و ارز • دکتر امینی]",
        "tag": "#اقتصاد_کلان #بازار_ارز #تحلیل_بنیادی"
    },
    "rtmyashtrader": {
        "name": "آرش تریدر",
        "badge": "🥇 🌍 [تحلیل انس جهانی طلا و فارکس]",
        "tag": "#انس_طلا #فارکس #XAUUSD"
    },
    "bitfa": {
        "name": "بیتفا",
        "badge": "💎 📈 [تحلیل تخصصی ساختار کریپتو]",
        "tag": "#بیت_کوین #تحلیل_کریپتو"
    },
    "hamyar_crypto": {
        "name": "همیار کریپتو",
        "badge": "💎 📊 [تکنیکال و سناریوهای مارکت • همیار کریپتو]",
        "tag": "#تکنیکال_کریپتو #آلت_کوین"
    },
    "arzdigital": {
        "name": "ارزدیجیتال فوری",
        "badge": "⚡️ 📡 [اخبار و رویدادهای فوری مارکت]",
        "tag": "#اخبار_فوری #رویداد_مارکت"
    }
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,fa;q=0.8"
}

def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

def extract_photo_url(post_elem):
    # ۱. جستجو در تگ‌های استایل پس‌زمینه
    photo_wrap = post_elem.find(class_=re.compile(r"tgme_widget_message_photo_wrap|tgme_widget_message_photo"))
    if photo_wrap and photo_wrap.get("style"):
        style = photo_wrap["style"]
        m = re.search(r"background-image:\s*url\(['\"]?(.*?)['\"]?\)", style)
        if m:
            return m.group(1)
            
    # ۲. جستجو در تگ مستقیم تصویر
    img = post_elem.find("img")
    if img and img.get("src") and "http" in img["src"]:
        return img["src"]
        
    return None

def main():
    state = load_state()
    
    for ch_username, info in TARGET_CHANNELS.items():
        url = f"https://t.me/s/{ch_username}"
        try:
            r = requests.get(url, headers=HEADERS, timeout=10)
            if r.status_code != 200:
                continue
                
            soup = BeautifulSoup(r.text, "html.parser")
            posts = soup.find_all(class_=re.compile(r"tgme_widget_message_wrap\s+js-widget_message_wrap"))
            
            last_sent_id = state.get(ch_username, 0)
            new_max_id = last_sent_id
            
            for post in posts:
                # استخراج شناسه پیام (Message ID)
                msg_div = post.find(class_="tgme_widget_message")
                if not msg_div or not msg_div.get("data-post"):
                    continue
                    
                post_id_str = msg_div["data-post"].split("/")[-1]
                try:
                    post_id = int(post_id_str)
                except ValueError:
                    continue
                    
                # بررسی پیام‌های جدید
                if last_sent_id == 0:
                    if post_id > new_max_id:
                        new_max_id = post_id
                    continue
                    
                if post_id <= last_sent_id:
                    continue
                    
                # استخراج متن
                text_elem = post.find(class_="tgme_widget_message_text")
                if not text_elem:
                    if post_id > new_max_id:
                        new_max_id = post_id
                    continue
                    
                body_text = text_elem.get_text(separator="\n").strip()
                if not body_text or len(body_text) < 15:
                    if post_id > new_max_id:
                        new_max_id = post_id
                    continue
                    
                # فیلتر پیام‌های تبلیغاتی مرسوم
                if any(x in body_text for x in ["تبلیغات", "کد تخفیف", "پشتیبانی ربات", "VIP", "پکیج"]):
                    if post_id > new_max_id:
                        new_max_id = post_id
                    continue
                    
                photo_url = extract_photo_url(post)
                
                # ساخت قالب پیام حرفه‌ای با منبع
                caption = (
                    f"{info['badge']}\n\n"
                    f"{html.escape(body_text)}\n\n"
                    f"🏷 {info['tag']}\n"
                    f"📢 منبع: @{ch_username}"
                )
                
                kb = {
                    "inline_keyboard": [
                        [
                            {"text": f"🔗 مشاهده در کانال اصلی ({info['name']})", "url": f"https://t.me/{ch_username}/{post_id}"}
                        ]
                    ]
                }
                
                if photo_url:
                    send_telegram_photo(photo_url, caption, reply_markup=kb)
                else:
                    send_telegram_msg(caption, reply_markup=kb)
                    
                if post_id > new_max_id:
                    new_max_id = post_id
                    
            state[ch_username] = new_max_id
            
        except Exception as e:
            print(f"[ANALYST TRACKER] Error processing {ch_username}: {e}")
            
    save_state(state)

if __name__ == "__main__":
    main()
