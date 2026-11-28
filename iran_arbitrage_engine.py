import os
import sys
import json
import time
import requests
from bs4 import BeautifulSoup
from datetime import datetime, timezone

BOT_TOKEN = os.getenv("BOT_TOKEN")
CHANNEL_ID = os.getenv("CHANNEL_ID")
PREVIEW_MODE = "--preview" in sys.argv or not (BOT_TOKEN and CHANNEL_ID)

DATA_FILE = "data/arbitrage_state.json"
os.makedirs("data", exist_ok=True)

def load_state():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_state(state):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

def send_telegram(text):
    if PREVIEW_MODE:
        print("[Preview Mode - Iran Arbitrage & Wealth Report]:")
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

def get_nobitex_tether():
    try:
        url = "https://api.nobitex.ir/v2/orderbook/USDTIRT"
        res = requests.get(url, timeout=10)
        if res.status_code == 200:
            data = res.json()
            last_price = float(data.get("lastTradePrice", 0)) / 10 # تبدیل ریال به تومان
            return last_price
    except Exception:
        pass
    return None

def fetch_iran_market_rates():
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    }
    rates = {
        "dollar_free": 0,
        "dirham_dubai": 0,
        "gold_18k": 0,
        "gold_melted": 0,
        "coin_emami": 0,
        "coin_rob": 0,
        "usdt_toman": 0
    }
    
    # 1. Nobitex live USDT
    usdt = get_nobitex_tether()
    if usdt and usdt > 30000:
        rates["usdt_toman"] = usdt
    else:
        rates["usdt_toman"] = 70500 # Fallback baseline
        
    # 2. TGJU Scraper for official market rates
    try:
        url = "https://www.tgju.org/"
        res = requests.get(url, headers=headers, timeout=12)
        if res.status_code == 200:
            soup = BeautifulSoup(res.text, "html.parser")
            
            def get_tgju_price(row_selector):
                el = soup.select_one(f"tr[data-market-row='{row_selector}'] td.nf")
                if el:
                    txt = el.get_text(strip=True).replace(",", "")
                    return float(txt) if txt.isdigit() else 0
                return 0
                
            rates["dollar_free"] = get_tgju_price("price_dollar_rl") / 10 or rates["usdt_toman"]
            rates["dirham_dubai"] = get_tgju_price("price_aed") / 10 or (rates["dollar_free"] / 3.673)
            rates["gold_18k"] = get_tgju_price("geram18") / 10 or 4450000
            rates["gold_melted"] = get_tgju_price("mesghal") / 10 or (rates["gold_18k"] * 4.3318)
            rates["coin_emami"] = get_tgju_price("sekeb") / 10 or 52500000
            rates["coin_rob"] = get_tgju_price("nim") / 10 or 18500000
    except Exception as e:
        print(f"Error scraping rates: {e}")
        
    # Fallback sanity
    if rates["dollar_free"] <= 0:
        rates["dollar_free"] = rates["usdt_toman"]
    if rates["dirham_dubai"] <= 0:
        rates["dirham_dubai"] = rates["dollar_free"] / 3.673
    if rates["gold_18k"] <= 0:
        rates["gold_18k"] = 4450000
    if rates["coin_emami"] <= 0:
        rates["coin_emami"] = 52500000
        
    return rates

def calculate_arbitrage_and_bubbles(r):
    # 1. Coin Real Value and Bubble
    # 8.133 gr * (900/750) = 9.7596 gr 18k
    emami_gold_val = r["gold_18k"] * 9.7596
    emami_bubble_toman = r["coin_emami"] - emami_gold_val
    emami_bubble_pct = (emami_bubble_toman / r["coin_emami"]) * 100 if r["coin_emami"] > 0 else 0
    
    # 2. Dirham Parity Target (دلار بر مبنای درهم دبی)
    dirham_dollar_target = r["dirham_dubai"] * 3.6725
    dirham_gap_pct = ((r["dollar_free"] - dirham_dollar_target) / dirham_dollar_target) * 100
    
    # 3. Tether vs Cash Dollar Gap
    tether_gap_toman = r["usdt_toman"] - r["dollar_free"]
    tether_gap_pct = (tether_gap_toman / r["dollar_free"]) * 100 if r["dollar_free"] > 0 else 0
    
    return {
        "emami_gold_val": emami_gold_val,
        "emami_bubble_toman": emami_bubble_toman,
        "emami_bubble_pct": emami_bubble_pct,
        "dirham_dollar_target": dirham_dollar_target,
        "dirham_gap_pct": dirham_gap_pct,
        "tether_gap_toman": tether_gap_toman,
        "tether_gap_pct": tether_gap_pct
    }

def main():
    state = load_state()
    rates = fetch_iran_market_rates()
    calc = calculate_arbitrage_and_bubbles(rates)
    
    # Strategic Guidance Generator
    advice_list = []
    
    # Bubble Advice
    if calc["emami_bubble_pct"] >= 23:
        advice_list.append(
            "🪙 <b>هشدار حباب سکه:</b> حباب سکه امامی به بالای ۲۳٪ رسیده است! خرید سکه تمام ریسک بالایی دارد؛ گزینه بسیار بهتر: <b>خرید طلای آبشده یا صندوق‌های طلای بورس (عیار، کهربا، طلا، زرفام)</b> با حباب صفر درصد."
        )
    elif calc["emami_bubble_pct"] <= 12:
        advice_list.append(
            "🪙 <b>فرصت سکه:</b> حباب سکه در محدوده حداقلی و جذاب است؛ خریدهای پله‌ای سکه امامی توجیه پیدا کرده است."
        )
        
    # Dirham Compass Advice
    if calc["dirham_gap_pct"] < -1.5:
        advice_list.append(
            "🧭 <b>قطب‌نمای درهم دبی:</b> دلار تهران نسبت به درهم عقب‌ماندگی دارد و پتانسیل رشد برای همگام‌شدن با دبی بالاست."
        )
    elif calc["dirham_gap_pct"] > 2.0:
        advice_list.append(
            "🧭 <b>قطب‌نمای درهم دبی:</b> دلار تهران بالاتر از برابری درهم است؛ در ورود به خریدهای هیجانی احتیاط کنید."
        )
        
    # Tether Gap Advice
    if calc["tether_gap_pct"] > 1.2:
        advice_list.append(
            f"💵 <b>گپ تتر/دلار:</b> تتر <code>{calc['tether_gap_toman']:+,.0f} تومان</code> بالاتر از دلار نقدی است (فرصت فروش تتر و آربیتراژ)."
        )

    advice_text = "\n\n".join(advice_list) if advice_list else "<i>بازارها در تعادل نسبی با ارزش ذاتی قرار دارند.</i>"
    
    msg = (
        f"💎 🧭 <b>[دیده‌بان آربیتراژ و فرصت‌های سودآوری بازار طلا و ارز]</b>\n\n"
        f"📊 <b>تابلو نرخ‌های زنده و مبنای تحلیلی:</b>\n"
        f"▫️ <b>دلار آزاد تهران:</b> <code>{rates['dollar_free']:,.0f} تومان</code>\n"
        f"▫️ <b>تتر دیجیتال (نوبیتکس):</b> <code>{rates['usdt_toman']:,.0f} تومان</code>\n"
        f"▫️ <b>درهم امارات (دبی):</b> <code>{rates['dirham_dubai']:,.0f} تومان</code>\n"
        f"▫️ <b>طلای ۱۸ عیار:</b> <code>{rates['gold_18k']:,.0f} تومان</code>\n"
        f"▫️ <b>سکه تمام امامی:</b> <code>{rates['coin_emami']:,.0f} تومان</code>\n\n"
        f"⚖️ <b>محاسبات ارزش ذاتی و حباب‌سنجی:</b>\n"
        f"  🎈 <b>حباب سکه امامی:</b> <code>{calc['emami_bubble_pct']:.1f}%</code> (معادل <code>{calc['emami_bubble_toman']:,.0f} تومان</code> باد!)\n"
        f"  🧭 <b>دلار بر مبنای درهم دبی:</b> <code>{calc['dirham_dollar_target']:,.0f} تومان</code>\n"
        f"  🔄 <b>اختلاف تتر با دلار نقد:</b> <code>{calc['tether_gap_toman']:+,.0f} تومان</code> ({calc['tether_gap_pct']:+.1f}%)\n\n"
        f"🎯 <b>راهبرد و استراتژی معاملاتی هوشمند:</b>\n"
        f"{advice_text}\n\n"
        f"💡 <i>سرمایه‌گذار حرفه‌ای باد و حباب نمی‌خرد؛ سود واقعی در جابجایی هوشمند بین دارایی‌هاست.</i>\n\n"
        f"#آربیتراژ_طلا #حباب_سکه #درهم_دبی #صندوق_طلا"
    )
    
    send_telegram(msg)
    state["last_run"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    save_state(state)
    print("Iran arbitrage pulse broadcast complete.")

if __name__ == "__main__":
    main()
