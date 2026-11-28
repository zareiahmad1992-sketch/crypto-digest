import os
import sys
import json
import requests
from bs4 import BeautifulSoup
from datetime import datetime, timezone, timedelta

BOT_TOKEN = os.getenv("BOT_TOKEN")
CHANNEL_ID = os.getenv("CHANNEL_ID")
PREVIEW_MODE = "--preview" in sys.argv or not (BOT_TOKEN and CHANNEL_ID)
FORCE_NIGHTLY = "--nightly" in sys.argv

DATA_FILE = "data/arbitrage_state.json"
os.makedirs("data", exist_ok=True)

TEHRAN_OFFSET = timedelta(hours=3, minutes=30)

def tehran_now():
    return datetime.now(timezone.utc) + TEHRAN_OFFSET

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
        print("[Preview Mode]:")
        print(text)
        print("-" * 55)
        return True
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {"chat_id": CHANNEL_ID, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    try:
        r = requests.post(url, json=payload, timeout=20)
        return r.status_code == 200
    except Exception as e:
        print(f"TG Error: {e}")
        return False

def get_nobitex_usdt():
    try:
        res = requests.get("https://api.nobitex.ir/v2/orderbook/USDTIRT", timeout=10)
        if res.status_code == 200:
            p = float(res.json().get("lastTradePrice", 0)) / 10
            if 40000 <= p <= 200000:
                return p
    except Exception:
        pass
    return None

def get_global_gold_ounce():
    try:
        res = requests.get("https://data-api.binance.vision/api/v3/ticker/price?symbol=PAXGUSDT", timeout=10)
        if res.status_code == 200:
            p = float(res.json().get("price", 0))
            if 1800 <= p <= 5000:
                return p
    except Exception:
        pass
    return None

def get_domestic_coin_price():
    headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"}
    try:
        res = requests.get("https://www.tgju.org/", headers=headers, timeout=12)
        if res.status_code == 200:
            soup = BeautifulSoup(res.text, "html.parser")
            el = soup.select_one("tr[data-market-row='sekeb'] td.nf")
            if el:
                txt = el.get_text(strip=True).replace(",", "")
                if txt:
                    val = float(txt) / 10
                    if 30000000 <= val <= 150000000:
                        return val
    except Exception:
        pass
    return None

def fmt_t(v):
    return f"{v:,.0f} تومان" if v is not None else "نامشخص"

def advice_for_bubble(bp):
    if bp is None:
        return "⚪️ قیمت سکه بازار در دسترس نیست؛ توصیه‌ای صادر نمی‌شود."
    if bp >= 20:
        return (f"🪙 <b>هشدار حباب بالا:</b> حباب سکه <code>{bp:.1f}%</code> است!\n"
                f"👉 توصیه: تعویض سکه فیزیکی با <b>صندوق طلای بورس (عیار، کهربا، طلا، زرفام)</b> یا طلای آبشده.")
    elif bp <= 12:
        return f"🪙 <b>فرصت خرید سکه:</b> حباب در کف <code>{bp:.1f}%</code> است؛ خرید پله‌ای سکه توجیه دارد."
    else:
        return f"🪙 <b>حباب متعادل:</b> <code>{bp:.1f}%</code>؛ اولویت سرمایه‌گذاری با صندوق طلا و آبشده."

def main():
    state = load_state()
    now_th = tehran_now()
    today = now_th.strftime("%Y-%m-%d")

    usdt = get_nobitex_usdt()
    ounce = get_global_gold_ounce()
    coin = get_domestic_coin_price()

    # بدون داده معتبر، هیچ گزارشی ارسال نمی‌شود (جلوگیری از دیتای غلط)
    if not usdt or not ounce:
        print("⚠️ داده قیمت در دسترس نیست؛ گزارش ارسال نشد.")
        return

    gram24 = ounce * usdt / 31.1034768
    gram18 = gram24 * 0.750
    mesghal = gram18 * 4.3318
    dirham = usdt / 3.6725
    intrinsic = bubble_t = bubble_p = None
    if coin:
        intrinsic = gram24 * 8.133 * 0.900
        bubble_t = coin - intrinsic
        bubble_p = bubble_t / coin * 100

    # ذخیره اسنپ‌شات برای داوری شبانه
    cutoff = (now_th - timedelta(days=2)).strftime("%Y-%m-%d")
    snaps = [s for s in state.get("snapshots", []) if s.get("date", "") >= cutoff]
    snaps.append({"date": today, "time": now_th.strftime("%H:%M"), "coin": coin,
                  "gram18": round(gram18), "bubble_pct": round(bubble_p, 1) if bubble_p is not None else None})
    state["snapshots"] = snaps

    ounce_str = f"${ounce:,.2f}"
    rates_block = (
        f"📊 <b>تابلو لحظه‌ای ({now_th.strftime('%H:%M')} به وقت تهران):</b>\n"
        f"▫️ <b>تتر (نوبیتکس):</b> <code>{fmt_t(usdt)}</code>\n"
        f"▫️ <b>انس جهانی:</b> <code>{ounce_str}</code>\n"
        f"▫️ <b>درهم دبی (برابری):</b> <code>{fmt_t(dirham)}</code>\n"
        f"▫️ <b>گرم ۱۸ عیار:</b> <code>{fmt_t(gram18)}</code>\n"
        f"▫️ <b>طلای آبشده (مثقال):</b> <code>{fmt_t(mesghal)}</code>\n"
        f"▫️ <b>سکه امامی (بازار):</b> <code>{fmt_t(coin)}</code>"
    )

    bubble_block = ""
    if bubble_p is not None:
        bubble_block = (f"\n\n⚖️ <b>حباب‌سنجی ریاضی:</b>\n"
                        f"  🥇 ارزش طلای خالص سکه: <code>{fmt_t(intrinsic)}</code>\n"
                        f"  🎈 حباب سکه: <code>{bubble_p:.1f}%</code> (<code>{fmt_t(bubble_t)}</code>)")

    advice_block = f"\n\n🎯 <b>استراتژی فعلی:</b>\n{advice_for_bubble(bubble_p)}"

    is_nightly = FORCE_NIGHTLY or now_th.hour >= 20

    if is_nightly and state.get("last_nightly_eval") != today:
        valid = [s for s in snaps if s.get("date") == today and s.get("bubble_pct") is not None and s.get("coin")]
        if len(valid) >= 2:
            first, last = valid[0], valid[-1]
            b0, b1 = first["bubble_pct"], last["bubble_pct"]
            coin_ret = (last["coin"] - first["coin"]) / first["coin"] * 100
            gold_ret = (last["gram18"] - first["gram18"]) / first["gram18"] * 100
            rel = coin_ret - gold_ret

            if b0 >= 20:
                morning_advice, wise = "تعویض سکه با صندوق طلا (حباب بالا)", rel < 0
            elif b0 <= 12:
                morning_advice, wise = "خرید پله‌ای سکه (حباب کف)", rel > 0
            else:
                morning_advice, wise = "احتیاط / اولویت صندوق طلا", rel <= 0.3

            verdict = "✅ توصیه امروز عاقلانه بود" if wise else "⚠️ بازار خلاف انتظار حرکت کرد"
            eval_block = (
                f"\n\n🌙 <b>داوری پایان روز (آیا توصیه‌ها عاقلانه بود؟):</b>\n"
                f"  🌅 توصیه صبح ({first['time']}): <i>{morning_advice}</i>\n"
                f"  🎈 مسیر حباب: <code>{b0:.1f}% ← {b1:.1f}%</code>\n"
                f"  🪙 بازدهی سکه امروز: <code>{coin_ret:+.2f}%</code>\n"
                f"  🥇 بازدهی طلای ۱۸ عیار: <code>{gold_ret:+.2f}%</code>\n"
                f"  ⚖️ برتری نسبی سکه به طلا: <code>{rel:+.2f}%</code>\n"
                f"  🏁 <b>نتیجه داوری: {verdict}</b>"
            )
            state["last_nightly_eval"] = today
        else:
            eval_block = "\n\n🌙 <i>داوری پایان روز به حداقل ۲ گزارش در روز نیاز دارد؛ از فردا فعال می‌شود.</i>"

        msg = ("🌙 💎 <b>[گزارش پایانی روز • آربیتراژ طلا و ارز + داوری]</b>\n\n"
               + rates_block + bubble_block + advice_block + eval_block +
               "\n\n#گزارش_پایانی #داوری_توصیه #حباب_سکه")
    else:
        msg = ("💎 🧭 <b>[دیده‌بان آربیتراژ طلا و ارز]</b>\n\n"
               + rates_block + bubble_block + advice_block +
               "\n\n💡 <i>سرمایه‌گذار باهوش باد و حباب نمی‌خرد؛ سود واقعی در جابجایی هوشمند دارایی‌هاست.</i>\n\n"
               "#آربیتراژ_طلا #حباب_سکه #صندوق_طلا")

    send_telegram(msg)
    save_state(state)
    print("Done. Nightly mode:", is_nightly)

if __name__ == "__main__":
    main()
