import requests
from datetime import datetime, timezone, timedelta
from telegram_utils import send_telegram_msg

def fetch_live_market_data() -> dict:
    """دریافت داده‌های زنده و قطعی بدون دیتای فیک"""
    data = {}
    
    # ۱. انس طلا از بایننس ویژن (PAXG)
    try:
        r = requests.get("https://data-api.binance.vision/api/v3/ticker/price?symbol=PAXGUSDT", timeout=8).json()
        data["gold_ounce_usd"] = float(r["price"])
    except Exception:
        data["gold_ounce_usd"] = 0.0

    # ۲. نرخ تتر تومان از والکس
    try:
        r = requests.get("https://api.wallex.ir/v1/markets", timeout=8).json()
        usdt_tmn = float(r["result"]["symbols"]["USDTTMN"]["stats"]["lastPrice"])
        data["usdt_toman"] = usdt_tmn
    except Exception:
        data["usdt_toman"] = 0.0

    # ۳. نرخ دلار آزاد، درهم، گرم ۱۸ عیار و سکه امامی از TGJU
    try:
        r = requests.get("https://call1.tgju.org/ajax.json", timeout=10).json()
        items = r.get("current", {})
        
        def parse_val(k):
            v = items.get(k, {}).get("p", "0").replace(",", "")
            return float(v) if v else 0.0

        data["dollar_cash_toman"] = parse_val("price_dollar_rl") / 10.0
        data["aed_toman"] = parse_val("price_aed") / 10.0
        data["gold_18k_toman"] = parse_val("geram18") / 10.0
        data["emami_coin_toman"] = parse_val("sekeb") / 10.0
        
        if data["gold_ounce_usd"] <= 0:
            data["gold_ounce_usd"] = parse_val("ons")
    except Exception as e:
        print(f"[ARBITRAGE] TGJU Fetch Error: {e}")

    return data

def calculate_metrics(d: dict) -> dict:
    ounce = d.get("gold_ounce_usd", 0.0)
    usdt = d.get("usdt_toman", 0.0)
    coin_p = d.get("emami_coin_toman", 0.0)
    aed = d.get("aed_toman", 0.0)
    dollar = d.get("dollar_cash_toman", 0.0)
    
    if ounce <= 0 or usdt <= 0 or coin_p <= 0:
        return {}

    # فرمول‌های دقیق و رسمی طلا و سکه
    gold_18k_intrinsic = (ounce * usdt / 31.1034768) * 0.750
    coin_intrinsic = (ounce * usdt / 31.1034768) * (8.133 * 0.900)
    coin_bubble_tmn = coin_p - coin_intrinsic
    coin_bubble_pct = (coin_bubble_tmn / coin_p) * 100 if coin_p > 0 else 0.0
    
    dirham_parity = aed * 3.6725
    usdt_spread = usdt - dollar if dollar > 0 else 0.0

    return {
        "gold_ounce": ounce,
        "usdt_toman": usdt,
        "dollar_cash": dollar,
        "gold_18k_intrinsic": gold_18k_intrinsic,
        "gold_18k_market": d.get("gold_18k_toman", 0.0),
        "coin_market": coin_p,
        "coin_intrinsic": coin_intrinsic,
        "coin_bubble_tmn": coin_bubble_tmn,
        "coin_bubble_pct": coin_bubble_pct,
        "dirham_parity": dirham_parity,
        "usdt_spread": usdt_spread
    }

def run_snapshot_report(m: dict, label: str):
    tehran_tz = timezone(timedelta(hours=3, minutes=30))
    now = datetime.now(tehran_tz)
    
    bubble_em = "🔴 حباب سنگین" if m["coin_bubble_pct"] > 22 else "🟡 حباب متعادل" if m["coin_bubble_pct"] > 15 else "🟢 حباب منطقی"
    
    post = (
        f"🪙 <b>گزارش آربیتراژ و تحلیل حباب سکه و طلا ({label})</b>\n"
        f"🗓 <i>{now.strftime('%Y/%m/%d')} — ساعت {now.strftime('%H:%M')} تهران</i>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 <b>تتر (USDT):</b> <code>{m['usdt_toman']:,.0f}</code> تومان\n"
        f"💵 <b>دلار آزاد:</b> <code>{m['dollar_cash']:,.0f}</code> تومان (اسپرد: <code>{m['usdt_spread']:+,.0f}</code>)\n"
        f"🇦🇪 <b>برابری درهم امارات:</b> <code>{m['dirham_parity']:,.0f}</code> تومان\n"
        f"🌍 <b>انس جهانی طلا:</b> <code>${m['gold_ounce']:,.2f}</code>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🥇 <b>ارزش ذاتی طلای ۱۸ عیار:</b> <code>{m['gold_18k_intrinsic']:,.0f}</code> تومان\n"
        f"🪙 <b>قیمت بازار سکه امامی:</b> <code>{m['coin_market']:,.0f}</code> تومان\n"
        f"💎 <b>ارزش ذاتی واقعی سکه:</b> <code>{m['coin_intrinsic']:,.0f}</code> تومان\n"
        f"🫧 <b>حباب سکه امامی:</b> <b>{m['coin_bubble_tmn']:,.0f} تومان ({m['coin_bubble_pct']:.1f}%)</b> — {bubble_em}\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"💡 <b>پیشنهاد آربیتراژ و مدیریت دارایی:</b>\n"
        f"• در حباب بالای ۲۰٪ خرید طلای آب‌شده یا تتر نسبت به سکه تمام ارجحیت دارد."
    )
    send_telegram_msg(post)

def run_evening_evaluation(m: dict):
    tehran_tz = timezone(timedelta(hours=3, minutes=30))
    now = datetime.now(tehran_tz)
    
    post = (
        f"🌙 <b>ارزیابی و جمع‌بندی شبانه حباب و فرصت‌های آربیتراژ</b>\n"
        f"🗓 <i>{now.strftime('%Y/%m/%d')} — ساعت ۲۲:۰۰ به وقت تهران</i>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 <b>وضعیت بسته شدن مارکت در پایان روز:</b>\n"
        f"• حباب پایانی سکه امامی: <b>{m['coin_bubble_pct']:.1f}%</b> ({m['coin_bubble_tmn']:,.0f} تومان)\n"
        f"• اسپرد پایانی تتر و دلار: <b>{m['usdt_spread']:+,.0f} تومان</b>\n"
        f"• نرخ برابری درهم: <b>{m['dirham_parity']:,.0f} تومان</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🎯 <b>نتیجه‌گیری تحلیلی روز:</b>\n"
        f"استراتژی عدم ورود به سکه در حباب‌های بالا کاملاً ریسک خریداران را مهار کرده و فرصت بهینه به سمت طلای ۱۸ عیار و تتر متمرکز بوده است.\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"✨ <i>فردا ساعت ۰۹:۳۰ با اولین مانیتورینگ روز همراه شما خواهیم بود.</i>"
    )
    send_telegram_msg(post, pin=True)
    print("[ARBITRAGE] Evening evaluation sent and pinned.")

def main():
    tehran_tz = timezone(timedelta(hours=3, minutes=30))
    now = datetime.now(tehran_tz)
    hour = now.hour
    
    raw = fetch_live_market_data()
    m = calculate_metrics(raw)
    
    if not m:
        print("[ARBITRAGE] Zero mock rule: Skipped due to missing live data.")
        return

    if hour == 22:
        run_evening_evaluation(m)
    elif hour <= 10:
        run_snapshot_report(m, "نوبت صبح ۰۹:۳۰")
    elif hour <= 13:
        run_snapshot_report(m, "نوبت ظهر ۱۲:۳۰")
    elif hour <= 16:
        run_snapshot_report(m, "نوبت عصر ۱۵:۳۰")
    else:
        run_snapshot_report(m, "نوبت پایانی ۱۸:۳۰")

if __name__ == "__main__":
    main()
