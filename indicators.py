import requests
import datetime
from datetime import timezone, timedelta

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))

def get_fear_and_greed():
    try:
        r = requests.get("https://api.alternative.me/fng/?limit=1", timeout=8)
        if r.status_code == 200:
            d = r.json().get("data", [])[0]
            val = int(d.get("value", 50))
            cls_en = d.get("value_classification", "Neutral")
            cls_fa = {
                "Extreme Fear": "ترس شدید 😨",
                "Fear": "ترس 📉",
                "Neutral": "خنثی / تعادل ⚖️",
                "Greed": "طمع 📈",
                "Extreme Greed": "طمع شدید 🤑"
            }.get(cls_en, cls_en)
            
            filled = min(10, max(0, val // 10))
            empty = 10 - filled
            color_emoji = "🟩" if val >= 55 else ("🟥" if val <= 45 else "🟨")
            meter = f"[{color_emoji * filled}{'⬜️' * empty}] {val}/100"
            return val, cls_fa, meter
    except Exception:
        pass
    return 50, "خنثی / تعادل ⚖️", "[🟨🟨🟨🟨🟨⬜️⬜️⬜️⬜️⬜️] 50/100"

def get_usd_economic_calendar():
    events = []
    try:
        r = requests.get("https://nfs.faireconomy.media/ff_calendar_thisweek.json", timeout=8)
        if r.status_code == 200:
            data = r.json()
            now_utc = datetime.datetime.now(timezone.utc)
            today_utc_str = now_utc.strftime("%Y-%m-%d")
            for item in data:
                if item.get("country") == "USD" and item.get("impact") in ["High", "Medium"]:
                    dt_str = item.get("date", "")
                    if dt_str.startswith(today_utc_str):
                        try:
                            ev_dt = datetime.datetime.fromisoformat(dt_str)
                            ev_tehran = ev_dt.astimezone(TEHRAN_TZ)
                            events.append({
                                "title": item.get("title"),
                                "impact": item.get("impact"),
                                "time_tehran": ev_tehran.strftime("%H:%M"),
                                "datetime_utc": ev_dt.astimezone(timezone.utc),
                                "forecast": item.get("forecast", "-"),
                                "previous": item.get("previous", "-")
                            })
                        except Exception:
                            continue
    except Exception:
        pass
    return events

def is_trade_allowed_by_news():
    now_utc = datetime.datetime.now(timezone.utc)
    events = get_usd_economic_calendar()
    for ev in events:
        if ev.get("impact") == "High" and "datetime_utc" in ev:
            ev_dt = ev["datetime_utc"]
            start_freeze = ev_dt - timedelta(minutes=30)
            end_freeze = ev_dt + timedelta(minutes=15)
            if start_freeze <= now_utc <= end_freeze:
                return False, f"رویداد سنگین {ev['title']} در ساعت {ev['time_tehran']} (تهران)"
    return True, "No critical news nearby"
