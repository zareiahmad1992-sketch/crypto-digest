import os
import json
import requests
from bs4 import BeautifulSoup
from telegram_utils import send_photo, send_message

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
STATE_FILE = os.path.join(DATA_DIR, "sent_tv_ideas.json")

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

def fetch_symbol_ideas(symbol: str = "BTCUSD"):
    url = f"https://www.tradingview.com/symbols/{symbol}/ideas/"
    ideas = []
    try:
        r = requests.get(url, headers=HEADERS, timeout=8)
        if r.status_code == 200:
            soup = BeautifulSoup(r.text, "html.parser")
            cards = soup.find_all("div", class_=lambda x: x and "card-" in x) or soup.find_all("article")
            for c in cards[:5]:
                a_tag = c.find("a", href=lambda h: h and "/chart/" in h)
                title_tag = c.find("a", class_=lambda x: x and "title" in x)
                img_tag = c.find("img")

                link = f"https://www.tradingview.com{a_tag['href']}" if a_tag and a_tag.get('href') else None
                title = title_tag.get_text(strip=True) if title_tag else "تحلیل تکنیکال تریدینگ‌ویو"
                img = img_tag.get("src") if img_tag else None

                if link:
                    ideas.append({"link": link, "title": title, "img": img})
    except Exception:
        pass
    return ideas

def get_symbol_ideas(symbol: str = "BTCUSD"):
    return fetch_symbol_ideas(symbol)

def process_tv():
    sent = load_sent()
    for sym in ["XAUUSD", "BTCUSD", "EURUSD"]:
        ideas = fetch_symbol_ideas(sym)
        for idea in ideas:
            if idea["link"] not in sent:
                msg = (
                    f"📊 <b>ایده تکنیکال داغ TradingView (#{sym})</b>\n\n"
                    f"▫️ عنوان ایده: <b>{idea['title']}</b>\n\n"
                    f"🆔 @crypto_digest_ir | #TradingView #{sym}"
                )
                btn = {"inline_keyboard": [[{"text": "🔍 مشاهده چارت کامل در TradingView", "url": idea["link"]}]]}
                if idea["img"]:
                    send_photo(idea["img"], caption=msg, reply_markup=btn)
                else:
                    send_message(msg, reply_markup=btn)
                sent.append(idea["link"])
                save_sent(sent)
                break
    print("[TRADINGVIEW] Scanned ideas successfully.")
    return True

if __name__ == "__main__":
    process_tv()
