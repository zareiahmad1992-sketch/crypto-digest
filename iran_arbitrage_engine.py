import urllib.request
import json
import ssl
import os
import sys
from datetime import datetime, timezone, timedelta

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
STATE_FILE = "iran_arbitrage_history.json"

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN") or os.getenv("TELEGRAM_TOKEN") or os.getenv("BOT_TOKEN")
TELEGRAM_CHANNEL_ID = os.getenv("TELEGRAM_CHANNEL_ID") or os.getenv("TELEGRAM_CHAT_ID") or os.getenv("CHAT_ID")
ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "application/json,text/html,*/*"
}

def fetch_json(url, timeout=12):
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, context=ctx, timeout=timeout) as res:
            return json.loads(res.read().decode('utf-8', errors='ignore'))
    except Exception as e:
        print(f"[WARN] Failed fetching {url}: {e}")
        return None

def send_telegram(text):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHANNEL_ID:
        print("[INFO] Telegram credentials missing. Printing locally:\n" + text)
        return True
    try:
        api_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        payload = json.dumps({
            "chat_id": TELEGRAM_CHANNEL_ID,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True
        }).encode('utf-8')
        req = urllib.request.Request(api_url, data=payload, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, context=ctx, timeout=10) as resp:
            return resp.status == 200
    except Exception as e:
        print(f"[ERROR] Telegram send failed: {e}")
        return False

def get_live_market_data():
    data = {}
    
    # 1. Global Gold Ounce (Binance PAXG)
    paxg = fetch_json("https://data-api.binance.vision/api/v3/ticker/price?symbol=PAXGUSDT")
    if paxg and "price" in paxg:
        data["gold_ounce_usd"] = float(paxg["price"])
    
    # 2. TGJU Live Data (Dollar, AED, Coin, Gold 18k, Ounce)
    tgju = fetch_json("https://call1.tgju.org/ajax.json")
    if tgju and "current" in tgju:
        curr = tgju["current"]
        def parse_p(key):
            val = curr.get(key, {}).get("p", "").replace(",", "")
            return float(val) if val else None

        data["usd_cash_rial"] = parse_p("price_dollar_rl")
        data["aed_cash_rial"] = parse_p("price_aed")
        data["gold_18k_rial"] = parse_p("geram18")
        data["emami_coin_rial"] = parse_p("sekeb")
        if "gold_ounce_usd" not in data and parse_p("ons"):
            data["gold_ounce_usd"] = parse_p("ons")

    # 3. Tether Live Toman (Wallex / Bitpin)
    wallex = fetch_json("https://api.wallex.ir/v1/markets")
    if wallex and "result" in wallex and "symbols" in wallex["result"]:
        usdt_tmn = wallex["result"]["symbols"].get("USDTTMN", {}).get("stats", {}).get("lastPrice")
        if usdt_tmn:
            data["tether_toman"] = float(usdt_tmn)
            
    if "tether_toman" not in data:
        bitpin = fetch_json("https://api.bitpin.ir/v1/mkt/markets/")
        if bitpin and "results" in bitpin:
            for item in bitpin["results"]:
                if item.get("code") == "USDT_IRT" and item.get("price"):
                    data["tether_toman"] = float(item["price"])
                    break

    return data

def run_engine():
    mode = sys.argv[1] if len(sys.argv) > 1 else "snapshot"
    now_tehran = datetime.now(TEHRAN_TZ)
    time_str = now_tehran.strftime("%H:%M")
    date_str = now_tehran.strftime("%Y/%m/%d")

    m = get_live_market_data()

    # Strict Validation: Zero fallback
    required = ["gold_ounce_usd", "usd_cash_rial", "aed_cash_rial", "emami_coin_rial", "tether_toman"]
    missing = [k for k in required if k not in m or not m[k]]
    if missing:
        print(f"[ABORT] Missing required live data: {missing}. Aborting to avoid broadcasting invalid data.")
        return

    ounce_usd = m["gold_ounce_usd"]
    usd_toman = m["usd_cash_rial"] / 10.0
    aed_toman = m["aed_cash_rial"] / 10.0
    coin_toman = m["emami_coin_rial"] / 10.0
    tether_toman = m["tether_toman"]
    gold_18k_toman = (m.get("gold_18k_rial") or 0) / 10.0

    # Mathematical Gold & Bubble Formulas:
    # 1 Troy Ounce = 31.1034768 grams
    # Emami coin net weight = 8.133g, purity = 21.6k (900/1000)
    # Total pure gold per coin = 8.133 * 0.900 = 7.3197g
    # Intrinsic Gold Value = (Ounce_USD * Dollar_Toman / 31.1034768) * 7.3197
    effective_dollar = tether_toman if tether_toman > 0 else usd_toman
    intrinsic_coin_toman = (ounce_usd * effective_dollar / 31.1034768) * (8.133 * 0.900)
    coin_bubble_toman = coin_toman - intrinsic_coin_toman
    coin_bubble_pct = (coin_bubble_toman / coin_toman) * 100.0

    # 18k Gram Intrinsic = (Ounce_USD * Dollar_Toman / 31.1034768) * 0.750
    intrinsic_18k_toman = (ounce_usd * effective_dollar / 31.1034768) * 0.750
    gold_18k_bubble_toman = gold_18k_toman - intrinsic_18k_toman if gold_18k_toman > 0 else 0
    gold_18k_bubble_pct = (gold_18k_bubble_toman / gold_18k_toman * 100.0) if gold_18k_toman > 0 else 0

    # Dirham Parity Calculation: USD = AED * 3.6725
    dirham_parity_usd_toman = aed_toman * 3.6725
    dirham_spread_toman = dirham_parity_usd_toman - usd_toman
    dirham_spread_pct = (dirham_spread_toman / usd_toman) * 100.0

    # Tether vs Cash USD Spread
    tether_spread_toman = tether_toman - usd_toman
    tether_spread_pct = (tether_spread_toman / usd_toman) * 100.0

    # Arbitrage Opportunity & Strategy Rating
    if coin_bubble_pct > 25.0:
        coin_verdict = "🔴 حباب سکه بسیار بالا (ریسک خرید بالا - اولویت صندوق‌های طلا/طلای آبشده)"
    elif coin_bubble_pct > 18.0:
        coin_verdict = "🟡 حباب سکه در محدوده نرمال رو به بالا"
    else:
        coin_verdict = "🟢 حباب سکه فشرده و کم‌ریسک"

    if dirham_spread_pct > 1.2:
        fx_verdict = f"🔺 دلار دبی ({dirham_parity_usd_toman:,.0f}) بالاتر از تهران | سیگنال صعودی برای اسکناس نقد"
    elif dirham_spread_pct < -1.2:
        fx_verdict = f"🔻 دلار دبی ({dirham_parity_usd_toman:,.0f}) پایین‌تر از تهران | احتمال اصلاح و عقب‌نشینی دلار نقد"
    else:
        fx_verdict = "⚖️ تراز دلاری تهران و درهم دبی همگام و متعادل"

    # Save snapshot to state for evening accountability review
    history = []
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                history = json.load(f)
        except Exception:
            history = []

    snapshot_record = {
        "timestamp": now_tehran.isoformat(),
        "time": time_str,
        "date": date_str,
        "ounce_usd": ounce_usd,
        "usd_toman": usd_toman,
        "aed_toman": aed_toman,
        "coin_toman": coin_toman,
        "coin_bubble_toman": coin_bubble_toman,
        "coin_bubble_pct": coin_bubble_pct,
        "dirham_parity_usd_toman": dirham_parity_usd_toman,
        "dirham_spread_pct": dirham_spread_pct,
        "tether_toman": tether_toman
    }
    history.append(snapshot_record)
    # Keep last 50 snapshots
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(history[-50:], f, ensure_ascii=False, indent=2)

    if mode == "evening_report":
        # Nightly Accountability Evaluation Report
        today_snapshots = [s for s in history if s.get("date") == date_str]
        if len(today_snapshots) >= 2:
            morning = today_snapshots[0]
            latest = today_snapshots[-1]
            coin_change = latest["coin_toman"] - morning["coin_toman"]
            usd_change = latest["usd_toman"] - morning["usd_toman"]
            bubble_change = latest["coin_bubble_pct"] - morning["coin_bubble_pct"]

            eval_msg = f"""📊 <b>گزارش ارزیابی شبانه و کارنامه بازدهی بازار طلا و ارز</b>
📅 تاریخ: <code>{date_str}</code> | ساعت: <code>{time_str}</code>
━━━━━━━━━━━━━━━━━━━━━
⚖️ <b>بررسی تحقق سیگنال‌های روزانه:</b>
• تغییر قیمت سکه از صبح تا شب: <b>{coin_change:+,.0f} تومان</b>
• تغییر نرخ اسکناس دلار: <b>{usd_change:+,.0f} تومان</b>
• تغییر درصد حباب سکه: <b>{bubble_change:+.2f}%</b>

📈 <b>وضعیت پایانی حباب و آربیتراژ:</b>
• ارزش ذاتی سکه: <b>{intrinsic_coin_toman:,.0f} تومان</b>
• حباب پایانی: <b>{coin_bubble_toman:,.0f} تومان ({coin_bubble_pct:.1f}%)</b>
• نرخ تعادلی درهم دبی: <b>{dirham_parity_usd_toman:,.0f} تومان</b>

💡 <b>نتیجه‌گیری تحلیلی فردا:</b>
{coin_verdict}
{fx_verdict}
━━━━━━━━━━━━━━━━━━━━━
🤖 <i>موتور تحلیلی جامع آربیتراژ و حباب‌سنجی بازار ایران</i>"""
            send_telegram(eval_msg)
            return

    # Regular Snapshot Message (09:30, 12:30, 15:30, 18:30)
    snap_msg = f"""💎 <b>دیده‌بان حباب و فرصت‌های آربیتراژ طلا، سکه و ارز</b>
⏰ زمان به‌روزرسانی: <code>{time_str}</code> | <code>{date_str}</code>
━━━━━━━━━━━━━━━━━━━━━
💰 <b>نرخ‌های مرجع زنده:</b>
• انس طلای جهانی: <b>${ounce_usd:,.2f}</b>
• تتر صرافی‌ها: <b>{tether_toman:,.0f} تومان</b>
• اسکناس دلار تهران: <b>{usd_toman:,.0f} تومان</b>
• حواله درهم امارات: <b>{aed_toman:,.0f} تومان</b>
• سکه تمام امامی: <b>{coin_toman:,.0f} تومان</b>

🎯 <b>محاسبات حباب و ارزش ذاتی:</b>
• ارزش طلای واقعی سکه: <b>{intrinsic_coin_toman:,.0f} تومان</b>
• مقدار حباب سکه: <b>{coin_bubble_toman:,.0f} تومان</b>
• درصد حباب سکه: <b>{coin_bubble_pct:.1f}%</b>

⚖️ <b>تراز درهم و دلار نقد (آربیتراژ مرزی):</b>
• دلار برابری درهم دبی: <b>{dirham_parity_usd_toman:,.0f} تومان</b>
• اختلاف با بازار تهران: <b>{dirham_spread_toman:+,.0f} تومان ({dirham_spread_pct:+.1f}%)</b>
• اختلاف تتر و اسکناس: <b>{tether_spread_toman:+,.0f} تومان ({tether_spread_pct:+.1f}%)</b>

🧭 <b>راهبرد و استراتژی معاملاتی:</b>
{coin_verdict}
{fx_verdict}
━━━━━━━━━━━━━━━━━━━━━
🤖 <i>موتور آربیتراژ و محاسبات بلادرنگ بازار مالی ایران</i>"""
    send_telegram(snap_msg)

if __name__ == "__main__":
    run_engine()
