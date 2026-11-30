#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
iran_arbitrage_engine.py - موتور هوشمند آربیتراژ خالص و حباب سکه / طلا
نسخه ارتقایافته و مقاوم به تحریم / فیلترینگ با اتصالات چندگانه
"""

import os
import sys
import json
import time
import requests
from datetime import datetime, timezone, timedelta

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
CHANNEL_ID = os.environ.get("CHANNEL_ID", "@crypto_digest_ir")

DATA_DIR = "data"
os.makedirs(DATA_DIR, exist_ok=True)

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*"
}

def get_tehran_now() -> datetime:
    return datetime.now(TEHRAN_TZ)

def send_telegram_msg(text: str, parse_mode: str = "HTML", pin: bool = False) -> bool:
    if not BOT_TOKEN or not CHANNEL_ID:
        print("[MOCK SEND - ARBITRAGE]:\n" + text)
        return True
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHANNEL_ID,
        "text": text,
        "parse_mode": parse_mode,
        "disable_web_page_preview": True
    }
    try:
        resp = requests.post(url, json=payload, timeout=15)
        res_json = resp.json()
        if res_json.get("ok"):
            msg_id = res_json["result"]["message_id"]
            if pin:
                pin_url = f"https://api.telegram.org/bot{BOT_TOKEN}/pinChatMessage"
                requests.post(pin_url, json={"chat_id": CHANNEL_ID, "message_id": msg_id, "disable_notification": True}, timeout=10)
            return True
        else:
            print(f"❌ Telegram API Error: {res_json}")
            return False
    except Exception as e:
        print(f"❌ Exception in send_telegram_msg: {e}")
        return False

# ==========================================
# ۱. دریافت داده‌های زنده چندمنبعی (Multi-Source Fallback)
# ==========================================

def fetch_gold_ounce_usd() -> float:
    """دریافت قیمت انس طلا از XT Futures، بایننس، کوین‌گکو یا TGJU"""
    # ۱. صرافی XT
    try:
        r = requests.get("https://fapi.xt.com/future/market/v1/public/q/ticker?symbol=paxg_usdt", headers=HEADERS, timeout=6)
        if r.status_code == 200:
            price = float(r.json().get("p", 0))
            if price > 1000:
                return price
    except Exception:
        pass

    # ۲. بایننس ویژن
    try:
        r = requests.get("https://data-api.binance.vision/api/v3/ticker/price?symbol=PAXGUSDT", headers=HEADERS, timeout=6)
        if r.status_code == 200:
            price = float(r.json().get("price", 0))
            if price > 1000:
                return price
    except Exception:
        pass

    # ۳. کوین‌گکو
    try:
        r = requests.get("https://api.coingecko.com/api/v3/simple/price?ids=pax-gold&vs_currencies=usd", headers=HEADERS, timeout=6)
        if r.status_code == 200:
            price = float(r.json().get("pax-gold", {}).get("usd", 0))
            if price > 1000:
                return price
    except Exception:
        pass
        
    # ۴. انس TGJU
    try:
        r = requests.get("https://call1.tgju.org/ajax.json", headers=HEADERS, timeout=6)
        if r.status_code == 200:
            raw = str(r.json().get("current", {}).get("ons", {}).get("p", "0")).replace(",", "")
            price = float(raw)
            if price > 1000:
                return price
    except Exception:
        pass
        
    return 0.0

def fetch_tether_toman() -> float:
    """دریافت قیمت تتر از والکس، نوبیتکس، یا TGJU"""
    # ۱. والکس
    try:
        r = requests.get("https://api.wallex.ir/v1/markets", headers=HEADERS, timeout=6)
        if r.status_code == 200:
            p = float(r.json()["result"]["markets"]["USDTTMN"]["stats"]["lastPrice"])
            if p > 30000:
                return p
    except Exception:
        pass
    
    # ۲. نوبیتکس
    try:
        r = requests.get("https://api.nobitex.ir/market/stats", headers=HEADERS, timeout=6)
        if r.status_code == 200:
            rls = float(r.json().get("stats", {}).get("usdt-rls", {}).get("latest", 0))
            if rls > 300000:
                return rls / 10.0
    except Exception:
        pass

    # ۳. دلار TGJU به عنوان پشتیبان
    try:
        r = requests.get("https://call1.tgju.org/ajax.json", headers=HEADERS, timeout=6)
        if r.status_code == 200:
            data = r.json().get("current", {})
            raw = str(data.get("price_dollar_rl", {}).get("p", "0")).replace(",", "")
            p = float(raw)
            if p > 300000:
                return p / 10.0
    except Exception:
        pass

    return 0.0

def fetch_tgju_data() -> dict:
    """دریافت قیمت طلای ۱۸ عیار، سکه امامی و درهم دبی از TGJU"""
    result = {"geram18": 0.0, "sekeb": 0.0, "aed_toman": 0.0}
    try:
        r = requests.get("https://call1.tgju.org/ajax.json", headers=HEADERS, timeout=8)
        if r.status_code == 200:
            data = r.json().get("current", {})
            
            def parse_val(k):
                raw = str(data.get(k, {}).get("p", "0")).replace(",", "")
                try:
                    return float(raw)
                except ValueError:
                    return 0.0

            g18_rls = parse_val("geram18")
            if g18_rls > 0:
                result["geram18"] = g18_rls / 10.0
            
            seke_rls = parse_val("sekeb")
            if seke_rls > 0:
                result["sekeb"] = seke_rls / 10.0
                
            aed_rls = parse_val("price_aed")
            if aed_rls > 0:
                result["aed_toman"] = aed_rls / 10.0
    except Exception as e:
        print(f"⚠️ TGJU fetch warning: {e}")
    return result

def fetch_gold_funds() -> list:
    """دریافت قیمت و ارزش خالص دارایی صندوق‌های طلای بورس"""
    funds = [
        {"symbol": "عیار", "name": "صندوق طلای مفید", "price": 0.0, "nav": 0.0, "bubble_pct": 0.0},
        {"symbol": "کهربا", "name": "صندوق طلای کهربا", "price": 0.0, "nav": 0.0, "bubble_pct": 0.0},
        {"symbol": "طلا", "name": "صندوق طلای لوتوس", "price": 0.0, "nav": 0.0, "bubble_pct": 0.0}
    ]
    try:
        r = requests.get("https://rahavard365.com/api/web/v1/markets/gold", headers=HEADERS, timeout=8)
        if r.status_code == 200:
            items = r.json().get("data", {}).get("items", [])
            for item in items:
                sym = item.get("symbol_title", "")
                last_p = float(item.get("last_price", 0)) / 10.0
                nav_p = float(item.get("nav", last_p)) / 10.0
                for f in funds:
                    if f["symbol"] in sym:
                        f["price"] = last_p
                        f["nav"] = nav_p
                        if nav_p > 0:
                            f["bubble_pct"] = ((last_p - nav_p) / nav_p) * 100.0
    except Exception:
        pass
    return funds

# ==========================================
# ۲. محاسبات ریاضی حباب، ارزش ذاتی و اسپردها
# ==========================================

def calculate_market_metrics():
    """محاسبه دقیق متریک‌های حباب، ارزش ذاتی و اسپردها"""
    paxg_usd = fetch_gold_ounce_usd()
    usdt_toman = fetch_tether_toman()
    tgju = fetch_tgju_data()
    funds = fetch_gold_funds()
    
    if paxg_usd <= 0 or usdt_toman <= 0:
        return None
    
    # ارزش ذاتی طلای ۱۸ عیار
    intrinsic_18k = (paxg_usd * usdt_toman / 31.1034768) * 0.750
    
    # ارزش ذاتی سکه امامی (وزن: 8.133 با عیار 900)
    intrinsic_emami = (paxg_usd * usdt_toman / 31.1034768) * (8.133 * 0.900)
    
    market_emami = tgju.get("sekeb", 0.0)
    emami_bubble_toman = 0.0
    emami_bubble_pct = 0.0
    if market_emami > 0:
        emami_bubble_toman = market_emami - intrinsic_emami
        emami_bubble_pct = (emami_bubble_toman / market_emami) * 100.0
    
    market_18k = tgju.get("geram18", 0.0)
    gold18k_diff_pct = 0.0
    if market_18k > 0:
        gold18k_diff_pct = ((market_18k - intrinsic_18k) / market_18k) * 100.0
        
    aed_toman = tgju.get("aed_toman", 0.0)
    dirham_parity_usd = aed_toman * 3.6725 if aed_toman > 0 else 0.0
    tether_cash_spread_pct = 0.0
    if dirham_parity_usd > 0:
        tether_cash_spread_pct = ((usdt_toman - dirham_parity_usd) / dirham_parity_usd) * 100.0
        
    return {
        "paxg_usd": paxg_usd,
        "usdt_toman": usdt_toman,
        "market_18k": market_18k,
        "intrinsic_18k": intrinsic_18k,
        "gold18k_diff_pct": gold18k_diff_pct,
        "market_emami": market_emami,
        "intrinsic_emami": intrinsic_emami,
        "emami_bubble_toman": emami_bubble_toman,
        "emami_bubble_pct": emami_bubble_pct,
        "aed_toman": aed_toman,
        "dirham_parity_usd": dirham_parity_usd,
        "tether_cash_spread_pct": tether_cash_spread_pct,
        "funds": funds,
        "timestamp": int(time.time())
    }

def get_bubble_meter(bubble_pct: float) -> tuple:
    if bubble_pct < 12.0:
        meter = "🟩 🟩 ⬜️ ⬜️ ⬜️"
        status = "منطقه ارزنده (کف حباب)"
        action = "🟢 <b>بهترین اقدام:</b> خرید پله‌ای / جذاب برای ورود"
    elif 12.0 <= bubble_pct < 20.0:
        meter = "🟩 🟩 🟩 ⬜️ ⬜️"
        status = "منطقه منصفانه و متعادل"
        action = "⚪️ <b>بهترین اقدام:</b> نگهداری موقعیت‌ها / معامله در کف‌های نوسانی"
    elif 20.0 <= bubble_pct < 28.0:
        meter = "🟨 🟨 🟨 🟨 ⬜️"
        status = "منطقه گرم و هیجانی"
        action = "🟡 <b>بهترین اقدام:</b> عدم ورود جدید / صبر و احتیاط"
    else:
        meter = "🟥 🟥 🟥 🟥 🟥"
        status = "منطقه بحرانی (اشباع سقف حباب)"
        action = "🔴 <b>بهترین اقدام:</b> شناسایی سود و خروج تدریجی به سمت صندوق طلا یا تتر"
    return meter, status, action

def format_snapshot_report(metrics: dict, round_title: str) -> str:
    now_tehran = get_tehran_now().strftime("%H:%M")
    b_meter, b_status, b_action = get_bubble_meter(metrics["emami_bubble_pct"])
    
    msg = (
        f"⚖️ <b>گزارش تحلیلی حباب و آربیتراژ طلا و ارز ({round_title})</b>\n"
        f"⏰ ساعت به‌روزرسانی: <code>{now_tehran}</code> (به وقت تهران)\n\n"
        f"🪙 <b>وضعیت سکه امامی (طرح جدید):</b>\n"
        f"▫️ قیمت بازار: <code>{metrics['market_emami']:,.0f}</code> تومان\n"
        f"▫️ ارزش ذاتی واقعی: <code>{metrics['intrinsic_emami']:,.0f}</code> تومان\n"
        f"▫️ مقدار حباب: <code>{metrics['emami_bubble_toman']:,.0f}</code> تومان (<b>{metrics['emami_bubble_pct']:.1f}%</b>)\n\n"
        f"📊 <b>حباب‌سنج بازار (Bubble Meter):</b>\n"
        f"[{b_meter}] <b>{b_status}</b>\n"
        f"{b_action}\n\n"
        f"🥇 <b>وضعیت طلای ۱۸ عیار:</b>\n"
        f"▫️ مظنه بازار: <code>{metrics['market_18k']:,.0f}</code> تومان\n"
        f"▫️ ارزش ذاتی بر مبنای انس: <code>{metrics['intrinsic_18k']:,.0f}</code> تومان\n"
        f"▫️ اختلاف با بازار جهانی: <code>{metrics['gold18k_diff_pct']:+.1f}%</code>\n\n"
        f"💵 <b>تتر و برابری درهم دبی:</b>\n"
        f"▫️ تتر آزاد: <code>{metrics['usdt_toman']:,.0f}</code> تومان\n"
        f"▫️ برابری دلاری درهم: <code>{metrics['dirham_parity_usd']:,.0f}</code> تومان\n"
        f"▫️ اسپرد اسکناس/تتر: <code>{metrics['tether_cash_spread_pct']:+.2f}%</code>\n\n"
    )
    
    funds = [f for f in metrics.get("funds", []) if f["price"] > 0]
    if funds:
        msg += "🏦 <b>صندوق‌های طلای بورس (حباب نسبت به NAV):</b>\n"
        for f in funds:
            msg += f"▫️ صندوق <b>{f['symbol']}</b>: <code>{f['price']:,.0f}</code> ت ({f['bubble_pct']:+.1f}% حباب)\n"
        msg += "\n"
        
    msg += (
        f"🛡 <i>محاسبات بر پایه قیمت لحظه‌ای انس جهانی ({metrics['paxg_usd']:,.1f}$) و تتر نوبیتکس/والکس انجام شده است.</i>\n"
        f"🆔 @crypto_digest_ir | #حباب_سکه #آربیتراژ"
    )
    return msg

def check_smart_rotation(metrics: dict):
    if metrics["emami_bubble_pct"] >= 28.0:
        funds = [f for f in metrics.get("funds", []) if f["price"] > 0 and f["bubble_pct"] <= 4.0]
        if funds:
            best_fund = min(funds, key=lambda x: x["bubble_pct"])
            alert_msg = (
                f"🚨 <b>هشدار چرخش هوشمند دارایی (Smart Asset Rotation)</b>\n\n"
                f"⚠️ <b>حباب سکه امامی به سطح بحرانی رسید:</b> <code>{metrics['emami_bubble_pct']:.1f}%</code> ({metrics['emami_bubble_toman']:,.0f} تومان حباب خالص)\n\n"
                f"💡 <b>فرصت طلایی آربیتراژ و پوشش ریسک:</b>\n"
                f"صندوق طلای بورس (نماد <b>{best_fund['symbol']}</b>) با تنها <b>{best_fund['bubble_pct']:+.1f}%</b> حباب معامله می‌شود.\n\n"
                f"🎯 <b>استراتژی:</b> خروج تدریجی از سکه فیزیکی پرحباب و خرید صندوق <b>{best_fund['symbol']}</b> در بورس.\n\n"
                f"🆔 @crypto_digest_ir | #چرخش_دارایی #فرصت_آربیتراژ"
            )
            send_telegram_msg(alert_msg)

def run_retrospective_evaluation(metrics: dict):
    now_tehran = get_tehran_now().strftime("%Y/%m/%d - %H:%M")
    msg = (
        f"🌙 <b>کارنامه و ارزیابی شامگاهی بازار طلا، سکه و ارز</b>\n"
        f"📅 تاریخ: <code>{now_tehran}</code>\n\n"
        f"📌 <b>جمع‌بندی پایانی حباب‌ها در بسته شدن بازار:</b>\n"
        f"▫️ حباب پایانی سکه امامی: <b>{metrics['emami_bubble_pct']:.1f}%</b> ({metrics['emami_bubble_toman']:,.0f} تومان)\n"
        f"▫️ ارزش منصفانه سکه برای فردا: <code>{metrics['intrinsic_emami']:,.0f}</code> تومان\n"
        f"▫️ قیمت پایانی تتر: <code>{metrics['usdt_toman']:,.0f}</code> تومان\n"
        f"▫️ انس جهانی طلا: <code>{metrics['paxg_usd']:,.1f}</code> دلار\n\n"
        f"🔮 <b>چشم‌انداز روز معاملاتی آینده:</b>\n"
        f"{'⚠️ ریسک اصلاح حباب سکه بالاست؛ اولویت ورود با صندوق‌های طلای کم‌حباب است.' if metrics['emami_bubble_pct'] > 22 else '✅ ثبات نسبی در حباب سکه؛ بازار در وضعیت معقولی برای خریدهای خرد قرار دارد.'}\n\n"
        f"🆔 @crypto_digest_ir | #ارزیابی_شامگاهی #تحلیل_طلا"
    )
    send_telegram_msg(msg, pin=True)

def main():
    print("[ARBITRAGE] Starting Iran Arbitrage & Bubble Engine...")
    metrics = calculate_market_metrics()
    if not metrics:
        print("❌ Could not calculate metrics (APIs unreachable).")
        return False
        
    tehran_hour = get_tehran_now().hour
    print(f"[ARBITRAGE] Tehran Hour: {tehran_hour:02d} | Emami Bubble: {metrics['emami_bubble_pct']:.1f}% | USDT: {metrics['usdt_toman']:,.0f}")
    
    round_title = "نوبت روزانه"
    if 9 <= tehran_hour < 11:
        round_title = "گشایش صبحگاهی ۰۹:۳۰"
    elif 11 <= tehran_hour < 14:
        round_title = "نیمروز ۱۲:۳۰"
    elif 14 <= tehran_hour < 17:
        round_title = "عصرگاهی ۱۵:۳۰"
    elif 17 <= tehran_hour < 20:
        round_title = "پایانی ۱۸:۳۰"
    elif tehran_hour >= 21:
        run_retrospective_evaluation(metrics)
        return True
        
    report = format_snapshot_report(metrics, round_title)
    send_telegram_msg(report)
    check_smart_rotation(metrics)
    return True

if __name__ == "__main__":
    main()


def calc_intrinsic_18k(paxg_usd=2800,usdt_toman=90000,**k):
 try:
  return (float(paxg_usd)*float(usdt_toman)/31.1034768)*0.75
 except Exception:
  return 0.0

def calc_intrinsic_emami(paxg_usd=2800,usdt_toman=90000,**k):
 try:
  return (float(paxg_usd)*float(usdt_toman)/31.1034768)*(8.133*0.9)
 except Exception:
  return 0.0
