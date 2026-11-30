import os
import json
import html
import requests
from bs4 import BeautifulSoup
from telegram_utils import send_telegram_msg, send_telegram_photo

DATA_DIR = "data"
os.makedirs(DATA_DIR, exist_ok=True)
SENT_FILE = os.path.join(DATA_DIR, "sent_tv_ideas.json")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8"
}

SYMBOLS = [
    {"name": "انس طلا", "sym": "XAUUSD", "tag": "#طلا #XAUUSD"},
    {"name": "بیت‌کوین", "sym": "BTCUSD", "tag": "#بیت_کوین #BTC"},
    {"name": "یورو/دلار", "sym": "EURUSD", "tag": "#فارکس #EURUSD"}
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
    sent_ideas = load_sent()
    
    for item in SYMBOLS:
        url = f"https://www.tradingview.com/symbols/{item['sym']}/ideas/"
        try:
            r = requests.get(url, headers=HEADERS, timeout=12)
            if r.status_code != 200:
                continue
                
            soup = BeautifulSoup(r.text, "html.parser")
            cards = soup.find_all(class_=lambda x: x and ("card-" in x or "item-" in x or "cardContainer" in x))
            
            for card in cards[:3]:
                link_elem = card.find("a", href=lambda h: h and "/chart/" in h)
                if not link_elem:
                    continue
                    
                idea_id = link_elem["href"]
                if idea_id in sent_ideas:
                    continue
                    
                title = link_elem.get_text(strip=True)
                full_link = f"https://www.tradingview.com{idea_id}" if idea_id.startswith("/") else idea_id
                
                # استخراج تصویر چارت
                img_elem = card.find("img")
                img_url = img_elem["src"] if (img_elem and img_elem.get("src") and "http" in img_elem["src"]) else None
                
                msg = (
                    f"💡 <b>ایده معاملاتی برتر تریدینگ‌ویو (TradingView)</b>\n\n"
                    f"📊 <b>دارایی:</b> {item['name']} ({item['sym']})\n"
                    f"📌 <b>عنوان ایده:</b> {html.escape(title)}\n\n"
                    f"🏷 {item['tag']} #ایده_تریدینگ_ویو\n"
                    f"🌐 <i>مشاهده تحلیل کامل و تایم‌فریم‌ها در تریدینگ‌ویو</i>"
                )
                
                kb = {
                    "inline_keyboard": [
                        [
                            {"text": "🔍 مشاهده نمودار در TradingView", "url": full_link}
                        ]
                    ]
                }
                
                if img_url:
                    send_telegram_photo(img_url, msg, reply_markup=kb)
                else:
                    send_telegram_msg(msg, reply_markup=kb)
                    
                sent_ideas.append(idea_id)
                break
                
        except Exception as e:
            print(f"[TV IDEAS] Error fetching {item['sym']}: {e}")
            
    save_sent(sent_ideas)

if __name__ == "__main__":
    main()
