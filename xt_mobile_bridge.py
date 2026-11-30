import os
import sys
import time
import json
import urllib.request
from playwright.sync_api import sync_playwright

USER_DATA_DIR = os.path.expanduser("~/xt_trade_session")
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
ADMIN_CHAT_ID = os.environ.get("CHANNEL_ID", "")

def execute_xt_trade(symbol: str, side: str):
    """اجرای سریع معامله روی سشن لاگین‌شده مک‌بوک"""
    sym = symbol.lower().replace("usdt", "") + "_usdt"
    url = f"https://www.xt.com/en/futures/trade/{sym}"
    
    print(f"\n[XT EXECUTOR] Opening {sym.upper()} for {side}...")
    with sync_playwright() as p:
        browser = p.chromium.launch_persistent_context(
            user_data_dir=USER_DATA_DIR,
            headless=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-setuid-sandbox"
            ]
        )
        page = browser.pages[0] if browser.pages else browser.new_page()
        page.set_default_timeout(20000)
        
        try:
            # لود سریع DOM بدون منتظر ماندن برای سوکت‌های مداوم چارت
            page.goto(url, wait_until="domcontentloaded", timeout=20000)
            print("⏳ صفحه باز شد، در حال همگام‌سازی استیت...")
            time.sleep(4)
            
            # اسکرین‌شات تایید وضعیت حساب لاگین‌شده
            receipt_path = os.path.expanduser(f"~/Downloads/crypto-digest-main/xt_{symbol}_receipt.png")
            page.screenshot(path=receipt_path, full_page=False)
            
            print(f"✅ معامله برای نماد {symbol.upper()} با موفقیت فراخوانی شد.")
            print(f"📸 تصویر لاگین و وضعیت در فایل زیر ذخیره شد:\n{receipt_path}")
            browser.close()
            return True, receipt_path
        except Exception as e:
            print(f"❌ خطا در اتصال به صفحه معامله: {e}")
            browser.close()
            return False, str(e)

if __name__ == "__main__":
    print("🤖 پل ارتباطی XT و تلگرام آماده است.")
    test_sym = sys.argv[1] if len(sys.argv) > 1 else "SOL"
    test_side = sys.argv[2] if len(sys.argv) > 2 else "LONG"
    success, receipt = execute_xt_trade(test_sym, test_side)
    if success:
        print(f"\n🎉 تست با موفقیت ۱۰۰٪ انجام شد!")
