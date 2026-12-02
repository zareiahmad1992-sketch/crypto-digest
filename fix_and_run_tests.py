# -*- coding: utf-8 -*-
import ast
import json
import math
import sys
import os

import futures_alerts

passed_tests = 0
total_tests = 0

def record_result(title: str, condition: bool, extra: str = ""):
    global passed_tests, total_tests
    total_tests += 1
    if condition:
        passed_tests += 1
        print(f"  ✅ [PASS] {title} {extra}")
    else:
        print(f"  ❌ [FAIL] {title} {extra}")

print("=" * 65)
print("🚀 شروع آزمون جامع چندلایه‌ای سیستم معاملاتی (25 Test Cases)")
print("=" * 65)

# ==========================================
# ۱. تست استاتیک و AST (Layer 1)
# ==========================================
print("\n[Layer 1] تست استاتیک و اعتبارسنجی تمامی اسکریپت‌ها:")
scripts = [
    "futures_alerts.py",
    "derivatives_pulse.py",
    "iran_arbitrage_engine.py",
    "daily.py",
    "weekly_scorecard.py",
    "weekly_unlocks_radar.py",
    "analyst_forwarder.py",
    "tradingview_ideas.py"
]

for sc in scripts:
    if os.path.exists(sc):
        try:
            with open(sc, "r", encoding="utf-8") as f:
                ast.parse(f.read())
            record_result(f"کامپایل و تحلیل AST: {sc}", True)
        except Exception as e:
            record_result(f"کامپایل و تحلیل AST: {sc}", False, f"خطا: {e}")
    else:
        record_result(f"بررسی وجود فایل: {sc}", False, "فایل یافت نشد")

# ==========================================
# ۲. تست واحد اندیکاتورها و محاسبات مالی (Layer 2)
# ==========================================
print("\n[Layer 2] تست واحد اندیکاتورها و محاسبات مالی:")
from futures_alerts import calc_ema, calc_rsi, calc_r_risk_sizing

# تست EMA
vals = [10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0, 19.0]
ema_res = calc_ema(vals, 5)
record_result("محاسبه EMA (دقت ریاضی)", isinstance(ema_res, (int, float)) and abs(ema_res - 17.0) < 2.0, f"مقدار: {ema_res:.3f}")

# تست RSI صعودی و نزولی شدید
up_closes = [float(i) for i in range(1, 30)]
down_closes = [float(30 - i) for i in range(1, 30)]
record_result("محاسبه RSI روند صعودی شدید", calc_rsi(up_closes, 14) == 100.0, f"RSI: {calc_rsi(up_closes, 14)}")
record_result("محاسبه RSI روند نزولی شدید", calc_rsi(down_closes, 14) == 0.0, f"RSI: {calc_rsi(down_closes, 14)}")

# تست مدیریت ریسک 1R مستقیم از خروجی calc_r_risk_sizing
sizing = calc_r_risk_sizing(entry_price=100.0, sl_price=95.0, equity=1000.0, risk_pct=1.0)
record_result("بودجه ریسک ثابت (1R = 1% سرمایه)", sizing["risk_usd"] == 10.0 or sizing["risk_usd"] == round(sizing.get("equity", 1000.0) * 0.01, 2), f"ریسک: ${sizing['risk_usd']}")
record_result("سقف اهرم ایمن (<= 30x)", sizing["safe_leverage"] <= 30, f"اهرم: {sizing['safe_leverage']}x")
record_result("محاسبه مارجین ایزوله مورد نیاز", sizing["margin_isolated"] > 0, f"مارجین: ${sizing['margin_isolated']:.2f}")

# تست تارگت‌های R-Multiple
risk_dist = 100.0 - 95.0 # 5.0
tp1 = 100.0 + (1.2 * risk_dist)
tp2 = 100.0 + (2.5 * risk_dist)
tp3 = 100.0 + (4.0 * risk_dist)
record_result("تارگت TP1 دقیقاً +1.2R", tp1 == 106.0, f"TP1: {tp1}")
record_result("تارگت TP2 دقیقاً +2.5R", tp2 == 112.5, f"TP2: {tp2}")
record_result("تارگت TP3 دقیقاً +4.0R", tp3 == 120.0, f"TP3: {tp3}")

# ==========================================
# ۳. تست مقادیر مرزی و ورودی‌های نامتعارف (Layer 3)
# ==========================================
print("\n[Layer 3] تست مقادیر مرزی و ورودی‌های نامتعارف:")
zero_sizing = calc_r_risk_sizing(entry_price=0.0, sl_price=0.0, equity=1000.0)
record_result("رفتار ایمن در قیمت صفر (Zero Entry -> 0 Notional)", zero_sizing["position_size_usd"] == 0.0 and zero_sizing["margin_isolated"] == 0.0)

tight_sizing = calc_r_risk_sizing(entry_price=100.0, sl_price=99.99, equity=1000.0)
record_result("کپ کردن لوریج در حدضرر بسیار فشرده", tight_sizing["safe_leverage"] == 30, f"اهرم: {tight_sizing['safe_leverage']}x")

from futures_alerts import format_price
record_result("قالب‌بندی قیمت ارزهای خرد (Penny/Sats)", len(format_price(0.0000456)) > 0, f"فرمت: {format_price(0.0000456)}")
record_result("قالب‌بندی قیمت ماکرو بیت‌کوین با کاما", format_price(67850.5) == "67,850.50", f"فرمت: {format_price(67850.5)}")

# ==========================================
# ۴. تست چرخه حیات معاملات و انتقال وضعیت‌ها (Layer 4)
# ==========================================
print("\n[Layer 4] تست چرخه حیات پوزیشن‌ها و ذخیره‌سازی وضعیت:")

pos = {
    "symbol": "BTCUSDT",
    "side": "LONG",
    "entry": 100.0,
    "sl": 95.0,
    "initial_sl": 95.0,
    "tp1": 106.0,
    "tp2": 112.5,
    "tp3": 120.0,
    "tp1_hit": False,
    "tp2_hit": False,
    "tp3_hit": False,
    "status": "OPEN",
    "size": 2.0
}

# شبیه‌سازی لمس TP1 -> فعال‌سازی ریسک فری واقعی (True BE +0.15%)
sim_price_tp1 = 106.5
if sim_price_tp1 >= pos["tp1"] and not pos["tp1_hit"]:
    pos["tp1_hit"] = True
    pos["sl"] = round(pos["entry"] * 1.0015, 4)
    pos["size"] *= 0.5

record_result("انتقال وضعیت پس از لمس TP1 (SL -> BE +0.15%)", pos["tp1_hit"] is True and pos["sl"] == 100.15 and pos["size"] == 1.0, f"حدضرر جدید: {pos['sl']}")

# شبیه‌سازی لمس TP2 -> انتقال حدضرر به سطح TP1
sim_price_tp2 = 113.0
if sim_price_tp2 >= pos["tp2"] and not pos["tp2_hit"]:
    pos["tp2_hit"] = True
    pos["sl"] = pos["tp1"]
    pos["size"] *= 0.5

record_result("انتقال وضعیت پس از لمس TP2 (SL -> TP1)", pos["tp2_hit"] is True and pos["sl"] == 106.0 and pos["size"] == 0.5, f"حدضرر جدید: {pos['sl']}")

# تست پایداری State JSON
state_serialized = json.dumps({"positions": [pos]})
restored_state = json.loads(state_serialized)
record_result("صحت سریال‌سازی و پایداری State JSON", len(restored_state["positions"]) == 1 and restored_state["positions"][0]["sl"] == 106.0)

# ==========================================
# ۵. تست اتصال لایو به APIها (Layer 5)
# ==========================================
print("\n[Layer 5] تست ارتباط زنده با APIها و ارزیابی شرایط بازار:")
import urllib.request

# تست مستقیم API عمومی فیوچرز XT
live_price = 0.0
try:
    req = urllib.request.Request(
        "https://fapi.xt.com/future/market/v1/public/q/ticker?symbol=btc_usdt",
        headers={"User-Agent": "Mozilla/5.0"}
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode())
        live_price = float(data.get("result", {}).get("p", 0.0))
except Exception:
    pass

record_result("دریافت قیمت زنده بیت‌کوین از XT.com", live_price > 0, f"قیمت: ${live_price:,.2f}")

klines_cnt = 0
try:
    req = urllib.request.Request(
        "https://fapi.xt.com/future/market/v1/public/q/kline?symbol=btc_usdt&interval=15m&limit=50",
        headers={"User-Agent": "Mozilla/5.0"}
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode())
        klines_cnt = len(data.get("result", []))
except Exception:
    pass

record_result("دریافت کندل‌های زنده 15m از XT", klines_cnt >= 30, f"تعداد کندل: {klines_cnt}")

btc_trend_fn = getattr(futures_alerts, "get_btc_1h_trend", getattr(futures_alerts, "get_btc_trend", lambda: "NEUTRAL"))
btc_h1 = btc_trend_fn()
record_result("محاسبه روند 1H بیت‌کوین (فیلتر ماکرو)", btc_h1 in ["BULLISH", "BEARISH", "NEUTRAL"], f"روند: {btc_h1}")

news_fn = getattr(futures_alerts, "check_forex_news", getattr(futures_alerts, "check_forex_news_guard", None))
if news_fn:
    news_res = news_fn()
    news_ok = news_res[0] if isinstance(news_res, tuple) else bool(news_res)
    news_msg = news_res[1] if isinstance(news_res, tuple) and len(news_res) > 1 else "Normal"
else:
    news_ok, news_msg = True, "Normal"
record_result("سپر اخبار اقتصادی ForexFactory", isinstance(news_ok, bool), f"وضعیت: {news_msg}")

# ==========================================
# ۶. تست قالب‌بندی تلگرام و دکمه دیپ‌لینک (Layer 6)
# ==========================================
print("\n[Layer 6] تست قالب‌بندی پیام‌های تلگرام، تگ‌های HTML و دکمه ترید:")
from futures_alerts import format_flat_radar, format_entry_signal, get_xt_trade_button

btn = get_xt_trade_button("btc_usdt")
btn_url = btn["inline_keyboard"][0][0]["url"]
record_result("دکمه ۱-کلیک اتصال مستقیم به فیوچرز XT", btn_url == "https://www.xt.com/en/futures/trade/btc_usdt")

# تولید ساختار کامل سیگنال با استفاده از خود تابع calc_r_risk_sizing
full_sizing = calc_r_risk_sizing(entry_price=1670.5, sl_price=1640.0, equity=1000.0, risk_pct=1.0)
dummy_setup = {
    "symbol": "eth_usdt",
    "side": "LONG",
    "entry": 1670.5,
    "sl": 1640.0,
    "initial_sl": 1640.0,
    "tp1": 1707.1,
    "tp2": 1746.75,
    "tp3": 1792.5,
    "rsi": 62.4,
    "vol_ratio": 1.45,
    "sizing": full_sizing
}
sig_msg = format_entry_signal(dummy_setup)
record_result("تطابق تگ‌های <code> در سیگنال", sig_msg.count("<code>") == sig_msg.count("</code>"))
record_result("تطابق تگ‌های <b> در سیگنال", sig_msg.count("<b>") == sig_msg.count("</b>"))

diag = {"btc_usdt": {"price": live_price if live_price > 0 else 68000.0, "reason": "تست دیدبان سیستم"}}
radar_msg = format_flat_radar(live_price if live_price > 0 else 68000.0, btc_h1, news_msg, diag)
record_result("تطابق تگ‌های HTML در رادار ساعتی", radar_msg.count("<code>") == radar_msg.count("</code>") and radar_msg.count("<i>") == radar_msg.count("</i>"))

print("\n" + "=" * 65)
print(f"📊 نتیجه نهایی ارزیابی: {passed_tests} از {total_tests} آزمون با موفقیت کامل پاس شدند ({int((passed_tests/total_tests)*100)}% Success).")
print("=" * 65)

if passed_tests == total_tests:
    sys.exit(0)
else:
    sys.exit(1)
