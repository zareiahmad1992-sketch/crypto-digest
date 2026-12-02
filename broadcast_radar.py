# -*- coding: utf-8 -*-
import os
import json
import html
import urllib.request
import urllib.error

os.environ["BOT_TOKEN"] = "9156762955:AAHXLK1__cJO3RXfK-loGLB5cyIu3X7kH1w"
os.environ["CHANNEL_ID"] = "-1004304924585"

import futures_alerts
futures_alerts.BOT_TOKEN = os.environ["BOT_TOKEN"]
futures_alerts.CHANNEL_ID = os.environ["CHANNEL_ID"]

print("=" * 65)
print("🚀 در حال اسکن لایو بازار فیوچرز XT و ارسال گزارش به کانال...")
print("=" * 65)

# ۱. دریافت روند بیت‌کوین و قیمت زنده
btc_trend = futures_alerts.get_1h_trend("btc_usdt")
live_btc = futures_alerts.get_ticker_price("btc_usdt")
if live_btc <= 0:
    klines_temp = futures_alerts.get_klines("btc_usdt", "15m", 2)
    if klines_temp:
        live_btc = float(klines_temp[-1]["close"])

news_res = futures_alerts.check_news_guard()
news_ok = news_res[0] if isinstance(news_res, tuple) else bool(news_res)
news_msg = news_res[1] if isinstance(news_res, tuple) and len(news_res) > 1 else "عادی / بدون رویداد پرریسک"

# ۲. اسکن تک‌تک نمادها
symbols = ["btc_usdt", "eth_usdt", "sol_usdt", "bnb_usdt", "xrp_usdt", "doge_usdt", "ada_usdt", "avax_usdt", "link_usdt", "near_usdt"]
diagnostics = {}
found_signals = []

for sym in symbols:
    diag = {}
    setup = futures_alerts.scan_symbol_setup(sym, btc_trend, diag=diag)
    diagnostics[sym] = diag
    p = diag.get("price", 0.0)
    r = diag.get("reason", "عدم تایید شرایط تکنیکال")
    if setup:
        found_signals.append(setup)
        print(f"  ⚡️ [سیگنال فعال] {sym.upper():<10} | قیمت: ${p:<9.2f} | جهت: {setup.get('side')}")
    else:
        print(f"  🔎 [دیدبان رادار] {sym.upper():<10} | قیمت: ${p:<9.2f} | علت: {r}")

# ۳. ارسال پیام نهایی به تلگرام
if found_signals:
    for sig in found_signals:
        msg = futures_alerts.format_entry_signal(sig)
        btn = futures_alerts.get_xt_trade_button(sig["symbol"])
        futures_alerts.send_telegram_msg(msg, reply_markup=btn)
        print(f"\n🎉 سیگنال معاملاتی جدید برای {sig['symbol'].upper()} با موفقیت ارسال شد.")
else:
    radar_msg = futures_alerts.format_flat_radar(live_btc, btc_trend, news_msg, diagnostics)
    url_send = f"https://api.telegram.org/bot{os.environ['BOT_TOKEN']}/sendMessage"
    payload = {
        "chat_id": os.environ["CHANNEL_ID"],
        "text": radar_msg,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    req = urllib.request.Request(
        url_send,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            res_data = json.loads(resp.read().decode())
            print(f"\n🎉 گزارش رادار ساعتی بازار با موفقیت ارسال شد! شناسه پیام: {res_data['result']['message_id']}")
    except urllib.error.HTTPError as e:
        print(f"❌ خطای تلگرام: {e.read().decode()}")

print("=" * 65)
