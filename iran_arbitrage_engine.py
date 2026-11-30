import os
import sys
import json
import datetime
from datetime import timezone, timedelta
import requests

from telegram_utils import send_telegram_msg

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
DATA_DIR = "data"
os.makedirs(DATA_DIR, exist_ok=True)
STATE_FILE = os.path.join(DATA_DIR, "arbitrage_state.json")

def fetch_live_paxg():
    try:
        r = requests.get("https://data-api.binance.vision/api/v3/ticker/price?symbol=PAXGUSDT", timeout=6)
        if r.status_code == 200:
            return float(r.json().get("price", 0))
    except Exception:
        pass
    return None

def fetch_tgju_data():
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        r = requests.get("https://call1.tgju.org/ajax.json", headers=headers, timeout=6)
        if r.status_code == 200:
            return r.json().get("current", {})
    except Exception:
        pass
    return {}

def fetch_live_tether_toman():
    # ۱. والکس
    try:
        r = requests.get("https://api.wallex.ir/v1/markets", timeout=5)
        if r.status_code == 200:
            p = float(r.json().get("result", {}).get("symbols", {}).get("USDTTMN", {}).get("stats", {}).get("lastPrice", 0))
            if 40000 <= p <= 200000:
                return p
    except Exception:
        pass

    # ۲. نوبیتکس
    try:
        r = requests.get("https://api.nobitex.ir/market/stats", timeout=5)
        if r.status_code == 200:
            rls = float(r.json().get("stats", {}).get("usdt-rls", {}).get("latest", 0))
            if rls > 0:
                p = rls / 10.0
                if 40000 <= p <= 200000:
                    return p
    except Exception:
        pass

    # ۳. TGJU
    try:
        tg = fetch_tgju_data()
        p = parse_num(tg.get("price_dollar_rl", {}).get("p", 0)) / 10.0
        if 40000 <= p <= 200000:
            return p
    except Exception:
        pass

    return None

def parse_num(val):
    if not val:
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    return float(str(val).replace(",", "").replace(" ", "").strip())

def main():
    is_evening_arg = "--evening" in sys.argv
    now_tehran = datetime.datetime.now(TEHRAN_TZ)
    hour = now_tehran.hour
    minute = now_tehran.minute
    time_str = now_tehran.strftime("%H:%M")
    date_str = now_tehran.strftime("%Y-%m-%d")

    paxg_usd = fetch_live_paxg()
    tgju = fetch_tgju_data()
    usdt_tmn = fetch_live_tether_toman()

    usd_cash_tmn = parse_num(tgju.get("price_dollar_rl", {}).get("p", 0)) / 10.0
    aed_tmn = parse_num(tgju.get("price_aed", {}).get("p", 0)) / 10.0
    geram18_mkt = parse_num(tgju.get("geram18", {}).get("p", 0)) / 10.0
    emami_mkt = parse_num(tgju.get("sekeb", {}).get("p", 0)) / 10.0

    if not (paxg_usd and usdt_tmn and emami_mkt > 0 and geram18_mkt > 0):
        print("[ARBITRAGE] Essential live market data unreachable. Aborting without fallback.")
        return

    # فرمول‌های دقیق بر پایه عیار و وزن استاندارد
    intrinsic_18k = (paxg_usd * usdt_tmn / 31.1034768) * 0.750
    intrinsic_emami = (paxg_usd * usdt_tmn / 31.1034768) * (8.133 * 0.900)
    bubble_emami_tmn = emami_mkt - intrinsic_emami
    bubble_emami_pct = (bubble_emami_tmn / emami_mkt) * 100.0

    dirham_parity_usd = (aed_tmn * 3.6725) if aed_tmn > 0 else usdt_tmn
    usdt_cash_gap = usdt_tmn - (usd_cash_tmn if usd_cash_tmn > 0 else usdt_tmn)

    state = {}
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                state = json.load(f)
        except Exception:
            state = {}

    today_snapshots = state.get(date_str, {})
    today_snapshots[time_str] = {
        "paxg": paxg_usd, "usdt": usdt_tmn, "emami": emami_mkt,
        "bubble_pct": bubble_emami_pct, "bubble_tmn": bubble_emami_tmn
    }
    state[date_str] = today_snapshots
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

    # بررسی اجرای گزارش ارزیابی شامگاهی ساعت ۲۲:۰۰
    is_evening = is_evening_arg or (hour == 22 and minute <= 45) or (hour == 21 and minute >= 45)
    
    if is_evening:
        bubbles = [v["bubble_pct"] for v in today_snapshots.values() if "bubble_pct" in v]
        min_b = min(bubbles) if bubbles else bubble_emami_pct
        max_b = max(bubbles) if bubbles else bubble_emami_pct
        
        text = (
            f"🔍 <b>گزارش تحلیلی و ارزیابی شامگاهی حباب و آربیتراژ طلا و ارز</b>\n"
            f"📅 <b>تاریخ:</b> {date_str} | <b>ساعت:</b> {time_str}\n\n"
            f"🪙 <b>قیمت پایانی سکه امامی:</b> <code>{emami_mkt:,.0f} تومان</code>\n"
            f"💎 <b>ارزش ذاتی بر پایه انس:</b> <code>{intrinsic_emami:,.0f} تومان</code>\n"
            f"🎈 <b>حباب پایانی سکه:</b> <b>{bubble_emami_pct:.1f}%</b> (<code>{bubble_emami_tmn:,.0f} تومان</code>)\n\n"
            f"📊 <b>دامنه نوسان حباب سکه در طول روز:</b>\n"
            f"   • کمترین حباب امروز: <b>{min_b:.1f}%</b>\n"
            f"   • بیشترین حباب امروز: <b>{max_b:.1f}%</b>\n\n"
            f"💵 <b>دلار تتر:</b> <code>{usdt_tmn:,.0f} تومان</code>\n"
            f"🇦🇪 <b>نرخ برابری درهم:</b> <code>{dirham_parity_usd:,.0f} تومان</code>\n"
            f"🥇 <b>انس جهانی طلا:</b> <code>${paxg_usd:,.2f}</code>\n\n"
            f"⚖️ <b>جمع‌بندی استراتژیک امروز:</b>\n"
            f"• وضعیت حباب سکه: {'⚠️ ریسک بالا و حباب متورم' if bubble_emami_pct > 22 else '✅ حباب در محدوده منطقی'}\n"
            f"• اسپرد دلار نقد و تتر: <code>{usdt_cash_gap:+,.0f} تومان</code>\n\n"
            f"📌 <i>تمامی داده‌ها بر اساس قیمت زنده صرافی‌ها و انس جهانی استخراج شده‌اند.</i>"
        )
        send_telegram_msg(text, pin=True)
        return

    # اسنپ‌شات‌های دوره‌ای روزانه (۰۹:۳۰، ۱۲:۳۰، ۱۵:۳۰، ۱۸:۳۰)
    text = (
        f"📊 <b>دیده‌بان لحظه‌ای آربیتراژ و حباب طلا، سکه و ارز</b>\n"
        f"⏰ <b>زمان اسکن:</b> {time_str} (تهران)\n\n"
        f"🪙 <b>سکه امامی:</b> <code>{emami_mkt:,.0f}</code> تومان\n"
        f"🔹 <b>ارزش واقعی (ذاتی):</b> <code>{intrinsic_emami:,.0f}</code> تومان\n"
        f"🎈 <b>حباب سکه:</b> <b>{bubble_emami_pct:.1f}%</b> (<code>{bubble_emami_tmn:,.0f} تومان</code>)\n\n"
        f"🥇 <b>گرم ۱۸ عیار:</b> <code>{geram18_mkt:,.0f}</code> تومان (ذاتی: <code>{intrinsic_18k:,.0f}</code>)\n"
        f"💵 <b>تتر:</b> <code>{usdt_tmn:,.0f}</code> | <b>دلار برابری درهم:</b> <code>{dirham_parity_usd:,.0f}</code> تومان\n"
        f"🌍 <b>انس طلا:</b> <code>${paxg_usd:,.2f}</code>\n\n"
        f"💡 <b>سیگنال حباب:</b> {'خرید طلای آبشده امن‌تر از سکه است 🛡' if bubble_emami_pct > 20 else 'حباب متعادل است ✅'}"
    )
    send_telegram_msg(text)

if __name__ == "__main__":
    main()
