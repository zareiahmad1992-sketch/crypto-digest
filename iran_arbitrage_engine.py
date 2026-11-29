#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Iran Gold, Coin & Currency Real-time Arbitrage Engine
Zero-fallback, mathematical precision, and Telegram delivery.
"""

import os
import sys
import json
import ssl
import urllib.request
import urllib.error
from datetime import datetime, timezone, timedelta

# Tehran Timezone (UTC+3:30)
TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
STATE_FILE = "iran_arbitrage_history.json"

# Read Telegram Secrets directly matching repository settings
BOT_TOKEN = (
    os.environ.get("BOT_TOKEN")
    or os.environ.get("TELEGRAM_BOT_TOKEN")
    or os.environ.get("TELEGRAM_TOKEN")
    or ""
).strip()

CHANNEL_ID = (
    os.environ.get("CHANNEL_ID")
    or os.environ.get("TELEGRAM_CHANNEL_ID")
    or os.environ.get("TELEGRAM_CHAT_ID")
    or os.environ.get("CHAT_ID")
    or ""
).strip()

# SSL Context & HTTP Headers
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "application/json,text/html,*/*"
}

def fetch_json(url, timeout=12):
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, context=CTX, timeout=timeout) as res:
            raw = res.read().decode('utf-8', errors='ignore')
            return json.loads(raw)
    except Exception as exc:
        print(f"[WARN] Failed fetching {url}: {exc}")
        return None

def send_telegram(text):
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is empty! Please verify repository secrets.")
    if not CHANNEL_ID:
        raise RuntimeError("CHANNEL_ID is empty! Please verify repository secrets.")

    api_url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = json.dumps({
        "chat_id": CHANNEL_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }, ensure_ascii=False).encode('utf-8')

    req = urllib.request.Request(api_url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            if data.get("ok"):
                msg_id = data.get("result", {}).get("message_id")
                print(f"[SUCCESS] Telegram message sent! Message ID: {msg_id}")
                return True
            else:
                raise RuntimeError(f"Telegram returned error: {data}")
    except urllib.error.HTTPError as exc:
        err_msg = exc.read().decode('utf-8', errors='ignore')
        raise RuntimeError(f"Telegram HTTP Error {exc.code}: {err_msg}")
    except Exception as exc:
        raise RuntimeError(f"Telegram Connection Error: {exc}")

def get_live_market():
    market = {}

    # 1. Gold Global Ounce (PAXG on Binance Vision)
    paxg = fetch_json("https://data-api.binance.vision/api/v3/ticker/price?symbol=PAXGUSDT")
    if paxg and "price" in paxg:
        try:
            market["gold_ounce_usd"] = float(paxg["price"])
        except ValueError:
            pass

    # 2. TGJU Live Quotes (Dollar, AED, Coin, Gold 18k, Ounce)
    tgju = fetch_json("https://call1.tgju.org/ajax.json")
    if tgju and "current" in tgju:
        curr = tgju["current"]
        def parse_val(key):
            entry = curr.get(key)
            if isinstance(entry, dict) and "p" in entry:
                clean = str(entry["p"]).replace(",", "").strip()
                try:
                    return float(clean)
                except ValueError:
                    return None
            return None

        usd_rial = parse_val("price_dollar_rl")
        aed_rial = parse_val("price_aed")
        coin_rial = parse_val("sekeb")
        gold18_rial = parse_val("geram18")
        ons_val = parse_val("ons")

        if usd_rial:
            market["usd_toman"] = usd_rial / 10.0
        if aed_rial:
            market["aed_toman"] = aed_rial / 10.0
        if coin_rial:
            market["coin_toman"] = coin_rial / 10.0
        if gold18_rial:
            market["gold18_toman"] = gold18_rial / 10.0
        if "gold_ounce_usd" not in market and ons_val:
            market["gold_ounce_usd"] = ons_val

    # 3. Tether Live Rate (Wallex / Bitpin)
    wallex = fetch_json("https://api.wallex.ir/v1/markets")
    if wallex and "result" in wallex and "symbols" in wallex["result"]:
        usdt_tmn = wallex["result"]["symbols"].get("USDTTMN", {}).get("stats", {}).get("lastPrice")
        if usdt_tmn:
            try:
                market["tether_toman"] = float(usdt_tmn)
                market["tether_source"] = "والکس"
            except ValueError:
                pass

    if "tether_toman" not in market:
        bitpin = fetch_json("https://api.bitpin.ir/v1/mkt/markets/")
        if bitpin and "results" in bitpin:
            for item in bitpin["results"]:
                if item.get("code") == "USDT_IRT" and item.get("price"):
                    try:
                        market["tether_toman"] = float(item["price"])
                        market["tether_source"] = "بیت‌پین"
                        break
                    except ValueError:
                        pass

    # Strict Validation: All primary numbers must exist
    required_keys = ["gold_ounce_usd", "usd_toman", "aed_toman", "coin_toman", "tether_toman"]
    missing = [k for k in required_keys if k not in market or not market[k]]
    if missing:
        raise RuntimeError(f"Missing live market data: {missing}. Aborting to guarantee zero mock data.")

    return market

def calculate_metrics(m):
    ounce_usd = m["gold_ounce_usd"]
    usd_toman = m["usd_toman"]
    aed_toman = m["aed_toman"]
    coin_toman = m["coin_toman"]
    tether_toman = m["tether_toman"]
    gold18_toman = m.get("gold18_toman", 0)

    # Mathematical Formula:
    # 1 Troy Ounce = 31.1034768 grams
    # Emami Coin pure gold weight = 8.133g * 0.900 = 7.3197g
    effective_dollar = tether_toman if tether_toman > 0 else usd_toman
    intrinsic_coin = (ounce_usd * effective_dollar / 31.1034768) * (8.133 * 0.900)
    coin_bubble_toman = coin_toman - intrinsic_coin
    coin_bubble_pct = (coin_bubble_toman / coin_toman) * 100.0

    # 18k Gram Intrinsic Value
    intrinsic_gold18 = (ounce_usd * effective_dollar / 31.1034768) * 0.750

    # Dubai Dirham Parity (1 USD = 3.6725 AED)
    dirham_parity_usd = aed_toman * 3.6725
    dirham_spread_toman = dirham_parity_usd - usd_toman
    dirham_spread_pct = (dirham_spread_toman / usd_toman) * 100.0

    # Tether vs Cash Spread
    tether_spread_toman = tether_toman - usd_toman
    tether_spread_pct = (tether_spread_toman / usd_toman) * 100.0

    return {
        **m,
        "intrinsic_coin": intrinsic_coin,
        "coin_bubble_toman": coin_bubble_toman,
        "coin_bubble_pct": coin_bubble_pct,
        "intrinsic_gold18": intrinsic_gold18,
        "dirham_parity_usd": dirham_parity_usd,
        "dirham_spread_toman": dirham_spread_toman,
        "dirham_spread_pct": dirham_spread_pct,
        "tether_spread_toman": tether_spread_toman,
        "tether_spread_pct": tether_spread_pct
    }

def run_engine():
    mode = sys.argv[1] if len(sys.argv) > 1 else "snapshot"
    now_tehran = datetime.now(TEHRAN_TZ)
    time_str = now_tehran.strftime("%H:%M")
    date_str = now_tehran.strftime("%Y/%m/%d")

    # TEST MODE
    if mode == "telegram_test":
        test_msg = f"""🤖 <b>تست موفقیت‌آمیز ارتباط بات با کانال</b>
⏰ زمان: <code>{time_str}</code> | <code>{date_str}</code>
━━━━━━━━━━━━━━━━━━━━━
✅ سکرت‌های <code>BOT_TOKEN</code> و <code>CHANNEL_ID</code> کاملاً صحیح متصل شدند.
ارسال پیام‌های بعدی طبق جدول زمان‌بندی خودکار انجام خواهد شد."""
        send_telegram(test_msg)
        return

    # Fetch live data
    raw_market = get_live_market()
    data = calculate_metrics(raw_market)

    # Strategy signals
    if data["coin_bubble_pct"] > 25.0:
        coin_verdict = "🔴 حباب سکه بسیار بالاست (ریسک خرید بالا - اولویت صندوق‌های طلا)"
    elif data["coin_bubble_pct"] > 18.0:
        coin_verdict = "🟡 حباب سکه در محدوده نرمال رو به بالا"
    else:
        coin_verdict = "🟢 حباب سکه فشرده و کم‌ریسک"

    if data["dirham_spread_pct"] > 1.2:
        fx_verdict = f"🔺 دلار دبی ({data['dirham_parity_usd']:,.0f}) بالاتر از تهران | سیگنال صعودی اسکناس نقد"
    elif data["dirham_spread_pct"] < -1.2:
        fx_verdict = f"🔻 دلار دبی ({data['dirham_parity_usd']:,.0f}) پایین‌تر از تهران | سیگنال اصلاحی دلار نقد"
    else:
        fx_verdict = "⚖️ تراز دلاری تهران و درهم دبی همگام و متعادل"

    # Save to history file
    history = []
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                history = json.load(f)
        except Exception:
            history = []

    history.append({
        "timestamp": now_tehran.isoformat(),
        "time": time_str,
        "date": date_str,
        "mode": mode,
        **data
    })
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(history[-100:], f, ensure_ascii=False, indent=2)

    # EVENING REPORT
    if mode == "evening_report":
        today_snaps = [s for s in history if s.get("date") == date_str and s.get("mode") == "snapshot"]
        if len(today_snaps) >= 2:
            morning = today_snaps[0]
            coin_diff = data["coin_toman"] - morning["coin_toman"]
            usd_diff = data["usd_toman"] - morning["usd_toman"]
            bubble_diff = data["coin_bubble_pct"] - morning["coin_bubble_pct"]

            eval_msg = f"""📊 <b>گزارش ارزیابی شبانه و کارنامه روزانه بازار طلا و ارز</b>
📅 تاریخ: <code>{date_str}</code> | ساعت: <code>{time_str}</code>
━━━━━━━━━━━━━━━━━━━━━
⚖️ <b>تحقق تغییرات از صبح تا پایان روز:</b>
• تغییر قیمت سکه: <b>{coin_diff:+,.0f} تومان</b>
• تغییر نرخ اسکناس دلار: <b>{usd_diff:+,.0f} تومان</b>
• تغییر درصد حباب سکه: <b>{bubble_diff:+.2f}%</b>

📈 <b>وضعیت نهایی شاخص‌ها:</b>
• ارزش طلای واقعی سکه: <b>{data['intrinsic_coin']:,.0f} تومان</b>
• حباب پایانی سکه: <b>{data['coin_bubble_toman']:,.0f} تومان ({data['coin_bubble_pct']:.1f}%)</b>
• نرخ تعادلی درهم دبی: <b>{data['dirham_parity_usd']:,.0f} تومان</b>

🧭 <b>دیدگاه پایانی برای فردا:</b>
{coin_verdict}
{fx_verdict}
━━━━━━━━━━━━━━━━━━━━━
🤖 <i>موتور تحلیلی و اعتبارسنجی بلادرنگ بازار مالی ایران</i>"""
            send_telegram(eval_msg)
            return

    # REGULAR SNAPSHOT MESSAGE
    tether_label = data.get("tether_source", "صرافی‌ها")
    msg = f"""💎 <b>دیده‌بان حباب و فرصت‌های آربیتراژ طلا، سکه و ارز</b>
⏰ زمان به‌روزرسانی: <code>{time_str}</code> | <code>{date_str}</code>
━━━━━━━━━━━━━━━━━━━━━
💰 <b>نرخ‌های مرجع زنده:</b>
• انس طلای جهانی: <b>${data['gold_ounce_usd']:,.2f}</b>
• تتر ({tether_label}): <b>{data['tether_toman']:,.0f} تومان</b>
• اسکناس دلار تهران: <b>{data['usd_toman']:,.0f} تومان</b>
• حواله درهم امارات: <b>{data['aed_toman']:,.0f} تومان</b>
• سکه تمام امامی: <b>{data['coin_toman']:,.0f} تومان</b>

🎯 <b>محاسبات حباب و ارزش ذاتی:</b>
• ارزش طلای واقعی سکه: <b>{data['intrinsic_coin']:,.0f} تومان</b>
• مقدار حباب سکه: <b>{data['coin_bubble_toman']:,.0f} تومان</b>
• درصد حباب سکه: <b>{data['coin_bubble_pct']:.1f}%</b>

⚖️ <b>تراز درهم و دلار نقد (آربیتراژ مرزی):</b>
• دلار برابری درهم دبی: <b>{data['dirham_parity_usd']:,.0f} تومان</b>
• اختلاف با بازار تهران: <b>{data['dirham_spread_toman']:+,.0f} تومان ({data['dirham_spread_pct']:+.1f}%)</b>
• اختلاف تتر و اسکناس: <b>{data['tether_spread_toman']:+,.0f} تومان ({data['tether_spread_pct']:+.1f}%)</b>

🧭 <b>راهبرد و استراتژی معاملاتی:</b>
{coin_verdict}
{fx_verdict}
━━━━━━━━━━━━━━━━━━━━━
🤖 <i>موتور آربیتراژ و محاسبات بلادرنگ بازار مالی ایران</i>"""

    send_telegram(msg)

if __name__ == "__main__":
    try:
        run_engine()
    except Exception as e:
        print(f"::error::{e}", file=sys.stderr)
        sys.exit(1)
