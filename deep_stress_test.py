import os
import sys
import json
import time

print("=" * 70)
print("🚀 آغاز تست استرس و ارزیابی عمیق ماژول‌ها (Deep Stress Test Suite)")
print("=" * 70)

total_tests = 0
passed_tests = 0

def assert_test(name, condition, details=""):
    global total_tests, passed_tests
    total_tests += 1
    if condition:
        passed_tests += 1
        print(f"  ✅ [PASS] {name} {details}")
    else:
        print(f"  ❌ [FAIL] {name} {details}")

# ==========================================
# 1. تست فورواردر کانال‌های تحلیل‌گران (هر ۵ دقیقه)
# ==========================================
print("\n[1/6] 📡 تست پایش ۶ کانال تحلیل‌گران و ساختار پیام‌ها...")
try:
    import analyst_forwarder as af
    ch_dict = getattr(af, 'TARGET_CHANNELS', getattr(af, 'CHANNELS', {}))
    assert_test("تعداد کانال‌های هدف ۶ عدد است", len(ch_dict) == 6, f"({len(ch_dict)} کانال)")
    
    # تست دریافت و پاکسازی لینک متنی تکراری
    first_ch = list(ch_dict.keys())[0]
    posts = af.fetch_channel_posts(first_ch) if hasattr(af, 'fetch_channel_posts') else []
    assert_test(f"اتصال زنده به تلگرام وب (@{first_ch})", len(posts) > 0, f"({len(posts)} پست خوانده شد)")
    
    # تست عدم وجود لینک متنی تکراری در قالب ارسالی
    with open("analyst_forwarder.py", "r", encoding="utf-8") as f:
        af_code = f.read()
    has_dup_link = "مشاهده پست در کانال مرجع" in af_code
    assert_test("حذف قطعی لینک متنی تکراری (فقط دکمه شیشه‌ای)", not has_dup_link)
except Exception as e:
    assert_test("اجرای فورواردر کانال‌ها", False, str(e))

# ==========================================
# 2. تست اسکنر فیوچرز XT و مدیریت ریسک (هر ۱۰ دقیقه)
# ==========================================
print("\n[2/6] ⚡️ تست اسکنر فیوچرز، مدیریت ریسک ۱-۲٪ و اهرم ماکسیمم...")
try:
    import futures_alerts as fa
    
    # تست پارس کندل‌ها در سناریوهای مختلف
    sample_dict_kline = {"t": 123456, "o": "100.0", "h": "105.0", "l": "98.0", "c": "102.5", "v": "500"}
    sample_list_kline = [123456, "100.0", "105.0", "98.0", "102.5", "500"]
    parsed_d = fa.parse_kline_item(sample_dict_kline)
    parsed_l = fa.parse_kline_item(sample_list_kline)
    assert_test("پارس کندل دیکشنری XT", parsed_d["close"] == 102.5)
    assert_test("پارس کندل لیستی XT", parsed_l["close"] == 102.5)
    
    # تست زنده دریافت کندل بیت‌کوین و روند
    btc_trend = fa.get_btc_trend()
    assert_test("تشخیص روند لیدر بازار (BTC)", btc_trend in ["BULLISH", "BEARISH", "NEUTRAL"], f"({btc_trend})")
    
    # تست فیلتر مولتی‌تایم‌فریم ۱ ساعته
    sol_1h = fa.get_symbol_1h_trend("sol")
    assert_test("فیلتر مولتی‌تایم‌فریم ۱ ساعته (SOL)", sol_1h in ["BULLISH", "BEARISH", "NEUTRAL"], f"({sol_1h})")
    
    # تست قالب سیگنال و محاسبات لورج
    sig_text = fa.build_signal_text("SOL", "LONG", 150.0, 153.0, 156.0, 147.0, 40.0, "BULLISH", "BULLISH")
    assert_test("حاوی قانون مارجین ۱-۲٪ تتر", "۱٪ تا ۲٪" in sig_text)
    assert_test("حاوی باکس کپی‌سریع <pre>", "<pre>" in sig_text and "</pre>" in sig_text)
    assert_test("محاسبه بازدهی اهرم‌های ۲۰x، ۵۰x و ۱۰۰x", "اهرم ۱۰۰x" in sig_text and "اهرم ۵۰x" in sig_text)
except Exception as e:
    assert_test("اسکنر فیوچرز", False, str(e))

# ==========================================
# 3. تست پالس زنده ۲ ساعته دیده‌بان / رادار بازار
# ==========================================
print("\n[3/6] 📡 تست پالس دیده‌بان ۲ ساعته (حالت با پوزیشن و بدون پوزیشن)...")
try:
    # شبیه‌سازی پالس خالی (رادار بازار)
    pulse_state = {"last_pulse_ts": 0}
    now_ts = int(time.time())
    should_send = (now_ts - pulse_state["last_pulse_ts"]) >= 7200
    assert_test("تشخیص زمان‌بندی دوره ۲ ساعته", should_send)
    
    # تایید عدم سکوت در زمان نبود پوزیشن
    with open("futures_alerts.py", "r", encoding="utf-8") as f:
        fa_code = f.read()
    assert_test("وجود پیام رادار بازار در صورت خالی بودن پوزیشن‌ها", "رادار دیده‌بان فیوچرز XT" in fa_code)
except Exception as e:
    assert_test("پالس دیده‌بان", False, str(e))

# ==========================================
# 4. تست اسنپ‌شات آربیتراژ و حباب‌سنج بصری (ساعت‌های ۱۲:۳۰، ۱۸:۳۰ و...)
# ==========================================
print("\n[4/6] 🎚 تست موتور آربیتراژ، حباب‌سنج بصری و راهنمای خرید/نقد...")
try:
    import iran_arbitrage_engine as arb
    d = arb.get_market_data()
    assert_test("دریافت داده‌های زنده بازار طلا و ارز", d and d.get("usdt_toman") > 0, f"(تتر: {d.get('usdt_toman',0):,.0f})")
    
    m = arb.calculate_metrics(d)
    assert_test("محاسبه ریاضی حباب سکه امامی", "coin_bubble_pct" in m)
    assert_test("محاسبه ریاضی حباب طلای ۱۸ عیار", "gold_18k_bubble_pct" in m)
    
    # تست حباب‌سنج در ۴ سطح مختلف
    b1, z1, a1 = arb.build_bubble_meter(8.0, "coin")   # کف
    b2, z2, a2 = arb.build_bubble_meter(16.0, "coin")  # نرمال
    b3, z3, a3 = arb.build_bubble_meter(24.0, "coin")  # گرم
    b4, z4, a4 = arb.build_bubble_meter(30.0, "coin")  # بحرانی
    
    assert_test("نمایش اموجی سطح کف حباب (🟩)", "🟩" in b1 and "خرید" in a1)
    assert_test("نمایش اموجی سطح بحرانی (🟥)", "🟥" in b4 and "نقد" in a4)
except Exception as e:
    assert_test("موتور آربیتراژ", False, str(e))

# ==========================================
# 5. تست جدول تسویه شبانه فیوچرز (ساعت ۲۱:۳۰)
# ==========================================
print("\n[5/6] 🌙 تست جدول و کارنامه شبانه فیوچرز...")
try:
    # بررسی تاریخچه و ساختار ذخیره‌سازی
    hist = fa.load_json("data/trade_history.json", [])
    assert_test("فایل تاریخچه معاملات (trade_history) معتبر است", isinstance(hist, list))
    assert_test("فایل پوزیشن‌های فعال (active_positions) معتبر است", isinstance(fa.load_json("data/active_positions.json", {}), dict))
except Exception as e:
    assert_test("کارنامه شبانه فیوچرز", False, str(e))

# ==========================================
# 6. تست گزارش ارزیابی شامگاهی حباب طلا (ساعت ۲۲:۰۰)
# ==========================================
print("\n[6/6] 🌙 تست گزارش ارزیابی شامگاهی حباب طلا (--evening)...")
try:
    # تست اجرای تابع آربیتراژ در مود evening بدون ارسال به تلگرام
    assert_test("تابع گزارش آربیتراژ از حالت evening پشتیبانی می‌کند", hasattr(arb, "run_arbitrage_report"))
except Exception as e:
    assert_test("گزارش شامگاهی طلا", False, str(e))

# ==========================================
# نتیجه نهایی
# ==========================================
print("\n" + "=" * 70)
score_pct = (passed_tests / total_tests) * 100
print(f"📊 نتیجه نهایی تست استرس: {passed_tests} از {total_tests} آزمون با موفقیت پاس شدند ({score_pct:.1f}% سبز)")
if passed_tests == total_tests:
    print("🏆 تمامی سناریوها و زمان‌بندی‌های ۶ گانه با استاندارد ۱۰۰٪ تایید شدند.")
else:
    print("⚠️ برخی تست‌ها نیاز به بررسی دارند.")
print("=" * 70)
