import requests
from datetime import datetime, timezone, timedelta
from telegram_utils import send_telegram_msg
from indicators import get_fear_and_greed, get_economic_calendar

def get_market_overview():
    """دریافت قیمت‌های لایو جفت‌ارزهای کلیدی از XT Spot"""
    symbols = ["btc_usdt", "eth_usdt", "sol_usdt", "paxg_usdt"]
    lines = []
    for s in symbols:
        url = f"https://sapi.xt.com/v4/public/kline?symbol={s}&interval=1d&limit=1"
        try:
            r = requests.get(url, timeout=10).json()
            if r.get("rc") == 0 and r.get("result"):
                k = r["result"][0]
                close_p = float(k["c"])
                open_p = float(k["o"])
                change = ((close_p - open_p) / open_p) * 100
                emoji = "🟢" if change >= 0 else "🔴"
                sym_name = s.replace("_usdt", "").upper()
                lines.append(f"• <b>{sym_name}/USDT:</b> ${close_p:,.2f} ({emoji} {change:+.2f}%)")
        except Exception:
            continue
    return "\n".join(lines) if lines else "• داده‌های مارکت موقتاً در دسترس نیستند."

def main():
    tehran_tz = timezone(timedelta(hours=3, minutes=30))
    now = datetime.now(tehran_tz)
    
    fear_greed_text = get_fear_and_greed()
    calendar_text, _, _ = get_economic_calendar()
    prices_text = get_market_overview()
    
    post = (
        f"☀️ <b>نبض صبحگاهی بازار و چشم‌انداز روز</b>\n"
        f"🗓 <i>{now.strftime('%Y/%m/%d')} — ساعت ۰۸:۳۰ به وقت تهران</i>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 <b>وضعیت قیمت شاخص‌های کلیدی:</b>\n"
        f"{prices_text}\n\n"
        f"{fear_greed_text}\n\n"
        f"{calendar_text}\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🎯 <i>سیستم اسکن فیوچرز XT و موتور آربیتراژ طلا و تتر فعال هستند.</i>\n"
        f"☕️ <b>روز معاملاتی پرسود و پربرکتی داشته باشید!</b>"
    )
    
    send_telegram_msg(post, pin=True)
    print("[DAILY] Morning digest sent and pinned.")

if __name__ == "__main__":
    main()
