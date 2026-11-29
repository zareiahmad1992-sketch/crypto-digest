import requests
from datetime import datetime, timezone, timedelta

def get_fear_and_greed() -> str:
    """دریافت شاخص ترس و طمع کریپتو همراه با عقربه بصری"""
    url = "https://api.alternative.me/fng/?limit=1"
    try:
        resp = requests.get(url, timeout=10)
        if resp.status_code == 200:
            data = resp.json().get("data", [])[0]
            val = int(data.get("value", 50))
            classification = data.get("value_classification", "Neutral")
            
            # ترجمه فارسی وضعیت
            trans = {
                "Extreme Fear": "ترس شدید 😱",
                "Fear": "ترس 😨",
                "Neutral": "خنثی 😐",
                "Greed": "طمع 😏",
                "Extreme Greed": "طمع شدید 🤑"
            }
            fa_label = trans.get(classification, classification)
            
            # نوار متریال بصری ۱۰ خانه‌ای
            filled = max(1, min(10, round(val / 10)))
            empty = 10 - filled
            
            if val <= 25:
                bar = "🟥" * filled + "⬜" * empty
            elif val <= 45:
                bar = "🟧" * filled + "⬜" * empty
            elif val <= 55:
                bar = "🟨" * filled + "⬜" * empty
            else:
                bar = "🟩" * filled + "⬜" * empty
                
            return (
                f"🌡 <b>شاخص ترس و طمع کریپتو:</b>\n"
                f"└ وضعیت: <b>{val}/100</b> ({fa_label})\n"
                f"└ سنجش: <code>[{bar}] {val}%</code>"
            )
    except Exception as e:
        print(f"[INDICATORS] Fear&Greed API Error: {e}")
    return "🌡 <b>شاخص ترس و طمع:</b> داده موقتاً در دسترس نیست."

def get_economic_calendar() -> tuple[str, bool, str]:
    """
    دریافت اخبار بااهمیت بالای USD در روز جاری (ForexFactory JSON API)
    خروجی: (متن تقویم برای پیام صبح، وضعیت فریز ترید، نام خبر نزدیک)
    """
    url = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
    tehran_tz = timezone(timedelta(hours=3, minutes=30))
    now_utc = datetime.now(timezone.utc)
    now_tehran = now_utc.astimezone(tehran_tz)
    today_str = now_tehran.strftime("%Y-%m-%d")
    
    calendar_lines = []
    is_freeze = False
    freeze_reason = ""
    
    try:
        resp = requests.get(url, timeout=12)
        if resp.status_code == 200:
            events = resp.json()
            for ev in events:
                # فقط اخبار با ایمپکت بالا و مربوط به دلار آمریکا
                if ev.get("country") == "USD" and ev.get("impact") == "High":
                    date_raw = ev.get("date") # e.g. 2025-05-15T08:30:00-04:00
                    try:
                        ev_dt = datetime.fromisoformat(date_raw)
                        ev_tehran = ev_dt.astimezone(tehran_tz)
                        
                        if ev_tehran.strftime("%Y-%m-%d") == today_str:
                            time_str = ev_tehran.strftime("%H:%M")
                            title = ev.get("title", "High Impact News")
                            calendar_lines.append(f"• ⏰ ساعت <b>{time_str}</b>: 🔴 <b>{title}</b>")
                            
                            # بررسی بازه فریز: ۳۰ دقیقه قبل تا ۱۵ دقیقه بعد از خبر
                            diff_minutes = (ev_dt - now_utc).total_seconds() / 60
                            if -15 <= diff_minutes <= 30:
                                is_freeze = True
                                freeze_reason = f"{title} ({time_str} تهران)"
                    except Exception:
                        continue
    except Exception as e:
        print(f"[INDICATORS] Calendar API Error: {e}")
        
    if calendar_lines:
        cal_text = "📅 <b>رویدادهای کلیدی و پرنوسان اقتصادی امروز (USD):</b>\n" + "\n".join(calendar_lines)
    else:
        cal_text = "📅 <b>رویدادهای کلیدی اقتصادی امروز:</b>\n• رویداد قرمز و بحرانی با درجه حساسیت بالا برای دلار ثبت نشده است."
        
    return cal_text, is_freeze, freeze_reason
