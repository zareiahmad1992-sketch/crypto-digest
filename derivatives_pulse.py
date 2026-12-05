"""
derivatives_pulse.py - Real-time Funding Rate & Liquidity Squeeze Radar
Scans perpetual futures for extreme funding rate anomalies and posts actionable setups.
"""
import os, json, time, requests
from datetime import datetime, timezone, timedelta

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHANNEL_ID = os.getenv("CHANNEL_ID", "-1004304924585")
DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
STATE_FILE = os.path.join(DATA_DIR, "derivatives_state.json")
TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))

os.makedirs(DATA_DIR, exist_ok=True)

def load_state() -> dict:
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {"alerts": {}}
    return {"alerts": {}}

def save_state(state: dict):
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"⚠️ Error saving state: {e}")

def fetch_funding_data():
    url = "https://fapi.binance.com/fapi/v1/premiumIndex"
    try:
        r = requests.get(url, timeout=10)
        data = r.json()
        if not isinstance(data, list):
            return []
        results = []
        for item in data:
            sym = item.get("symbol", "")
            if not sym.endswith("USDT"):
                continue
            try:
                fr = float(item.get("lastFundingRate", 0.0)) * 100.0
                mp = float(item.get("markPrice", 0.0))
                if mp <= 0:
                    continue
                results.append({"symbol": sym, "funding_rate": fr, "price": mp})
            except Exception:
                continue
        return results
    except Exception as e:
        print(f"⚠️ API error: {e}")
        return []

def format_alert(item: dict, alert_type: str) -> str:
    sym = item["symbol"]
    fr = item["funding_rate"]
    p = item["price"]
    sign = "+" if fr > 0 else ""
    
    if alert_type == "SHORT_SQUEEZE":
        return (
            f"⚡️ <b>هشدار ناهنجاری فاندینگ ریت (فرصت پامپ صعودی)</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🪙 <b>جفت‌ارز:</b> <code>#{sym}</code> (🟢 <b>LONG / Short Squeeze</b>)\n"
            f"▫️ <b>نرخ فاندینگ ریت:</b> <code>{sign}{fr:.4f}%</code> (منفی شدید 🚨)\n"
            f"▫️ <b>قیمت لحظه‌ای:</b> <code>${p:,.4f}</code>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📊 <b>تحلیل سنتیمنت بازار مشتقات:</b>\n"
            f"▫️ فشار فروشندگان خرد به شدت اشباع شده و کارمزد بالایی به لانگ‌ها پرداخت می‌کنند.\n"
            f"▫️ با کوچک‌ترین حمایت، پوزیشن‌های شورت به اجبار بسته شده و شتاب صعودی آغاز می‌شود.\n\n"
            f"🎯 <b>پیشنهاد اقدام معاملاتی:</b>\n"
            f"▫️ بررسی تریگر شکست میانگین متحرک <code>EMA20</code> در تایم‌فریم ۱۵ دقیقه جهت ورود پله‌ای.\n"
            f"▫️ <b>حد ضرر پیشنهادی:</b> <code>۱.۵٪</code> پایین‌تر از کف اخیر.\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🆔 @crypto_digest_ir | #مشتقات #FundingRate"
        )
    else:
        return (
            f"⚠️ <b>هشدار اضافه وزن خریداران (ریسک اصلاح سنگین)</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🪙 <b>جفت‌ارز:</b> <code>#{sym}</code> (🔴 <b>SHORT / Long Squeeze</b>)\n"
            f"▫️ <b>نرخ فاندینگ ریت:</b> <code>{sign}{fr:.4f}%</code> (مثبت سنگین 🚨)\n"
            f"▫️ <b>قیمت لحظه‌ای:</b> <code>${p:,.4f}</code>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📊 <b>تحلیل سنتیمنت بازار مشتقات:</b>\n"
            f"▫️ بازار درگیر طمع شدید و لانگ‌های اهرم‌بالا شده است.\n"
            f"▫️ خطر شکار استاپ خریداران و ریزش سریع به سمت حمایت‌های پایین‌تر وجود دارد.\n\n"
            f"🎯 <b>پیشنهاد اقدام معاملاتی:</b>\n"
            f"▫️ سیو سود پوزیشن‌های خرید و خودداری از ورود لانگ با اهرم بالا تا تخلیه فاندینگ ریت.\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🆔 @crypto_digest_ir | #هشدار_ریسک #LongSqueeze"
        )

def send_telegram(text: str) -> bool:
    if not BOT_TOKEN or not CHANNEL_ID:
        print("[!] Telegram credentials missing; alert remains pending.")
        return False
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {"chat_id": CHANNEL_ID, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    for attempt in range(3):
        try:
            response = requests.post(url, json=payload, timeout=12)
            body = response.json()
            if response.status_code == 200 and body.get("ok"):
                print("[+] Alert sent successfully.")
                return True
            if response.status_code == 429:
                retry_after = int(body.get("parameters", {}).get("retry_after", 3))
                time.sleep(min(max(retry_after, 1), 30))
                continue
            print(f"[!] Telegram rejected alert: HTTP {response.status_code}")
        except Exception as exc:
            print(f"[!] Telegram error: {type(exc).__name__}")
        time.sleep(attempt + 1)
    return False

def main():
    print("[*] Derivatives Pulse engine starting...")
    items = fetch_funding_data()
    if not items:
        print("[-] No funding data fetched.")
        return

    state = load_state()
    now_ts = int(time.time())
    cooldown = 8 * 3600 # کول‌داون ۸ ساعته برای هر نماد
    sent_count = 0

    for it in items:
        sym = it["symbol"]
        fr = it["funding_rate"]
        last_alert_ts = state.get("alerts", {}).get(sym, 0)
        
        if now_ts - last_alert_ts < cooldown:
            continue
            
        alert_type = None
        if fr <= -0.04:
            alert_type = "SHORT_SQUEEZE"
        elif fr >= 0.075:
            alert_type = "LONG_SQUEEZE"

        if alert_type and sent_count < 2: # حداکثر ۲ هشدار در هر اجرا برای حفظ کیفیت
            msg = format_alert(it, alert_type)
            if send_telegram(msg):
                state.setdefault("alerts", {})[sym] = now_ts
                sent_count += 1
                time.sleep(2)
            else:
                print(f"[!] Alert for {sym} not delivered; cooldown not started.")

    save_state(state)
    print(f"[+] Derivatives Pulse finished. Sent: {sent_count} alerts.")

if __name__ == "__main__":
    main()
