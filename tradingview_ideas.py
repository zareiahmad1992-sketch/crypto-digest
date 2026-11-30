import os
import re
import json
import requests
from bs4 import BeautifulSoup
from telegram_utils import send_photo, send_message

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
STATE_FILE = os.path.join(DATA_DIR, "sent_tv_ideas.json")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9"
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
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code == 200:
            soup = BeautifulSoup(r.text, "html.parser")
            seen = set()

            # روش ۱: جستجوی کارت‌ها و تگ‌های لینک چارت
            cards = soup.find_all("a", href=re.compile(r"/chart/[^/]+/[A-Za-z0-9]+"))
            for a in cards:
                href = a.get("href", "")
                full_link = f"https://www.tradingview.com{href}" if href.startswith("/") else href
                if full_link in seen:
                    continue
                seen.add(full_link)

                title = a.get_text(strip=True) or f"تحلیل تکنیکال TradingView ({symbol})"
                parent = a.find_parent("article") or a.find_parent("div")
                img_url = None
                if parent:
                    img = parent.find("img")
                    if img and img.get("src"):
                        img_url = img.get("src")

                ideas.append({"link": full_link, "title": title[:100], "img": img_url})
                if len(ideas) >= 4:
                    break

            # روش ۲: استخراج بر اساس الگوهای متنی
            if not ideas:
                matches = re.findall(r'href="(/chart/[^"]+)"', r.text)
                for m in matches:
                    fl = f"https://www.tradingview.com{m}"
                    if fl not in seen:
                        seen.add(fl)
                        ideas.append({"link": fl, "title": f"ایده معاملاتی برتر (#{symbol})", "img": None})
                        if len(ideas) >= 3:
                            break
    except Exception as e:
        print(f"[TRADINGVIEW ERROR] {e}")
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
