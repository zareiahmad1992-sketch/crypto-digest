"""Send a read-only BTC paper/research status report to Telegram."""
import os
import sys
import requests

def build_report():
    return "\n".join([
        "🧪 BTC LAB | PAPER / SHADOW STATUS",
        "",
        "وضعیت زیرساخت: سبز — تمام تست‌های CI مربوط به کنترل ریسک، تأیید ورود، دفترکل، Paper Session، کنترل Fill و بازیابی پس از Restart پاس شده‌اند.",
        "",
        "نتیجه پژوهش تاریخی (نه عملکرد زنده):",
        "• افق ۱h: دقت 62.31% در برابر خط مبنای خنثی 67.09%",
        "• افق ۴h: دقت 61.29% در برابر خط مبنای خنثی 66.04%",
        "• افق ۱۲h: دقت 57.45% در برابر خط مبنای خنثی 62.11%",
        "• بازپخش Mark Price: 26 از 27 سناریو منفی؛ یک مورد فقط +0.015R",
        "• هر ۲۷ سناریوی تأیید ورود نیز منفی بودند.",
        "",
        "داده آینده‌نگر: آخرین مشاهده ثبت‌شده صفر نمونه واجد شرایط داشت؛ دریافت زنده با محدودیت HTTP 451 مواجه شد. بنابراین هنوز نتیجه اجرای آینده‌نگر قابل ارزیابی نیست.",
        "",
        "تصمیم: NO-GO برای معامله واقعی؛ فقط پایش و Paper/Shadow. هیچ سفارش واقعی ارسال نشده است.",
        "برای ورود به هر معامله، تأیید صریح کاربر همچنان الزامی است.",
    ])

def main():
    if os.getenv("PAPER_TELEGRAM_MODE") != "1":
        raise SystemExit("BLOCKED: PAPER_TELEGRAM_MODE must equal 1")
    token = os.getenv("BOT_TOKEN", "").strip()
    chat_id = os.getenv("CHANNEL_ID", "").strip()
    if not token or not chat_id:
        raise SystemExit("BLOCKED: Telegram credentials are not configured")
    session = requests.Session()
    base = "https://api.telegram.org/bot" + token
    me = session.get(base + "/getMe", timeout=12)
    me_data = me.json()
    if me.status_code != 200 or me_data.get("ok") is not True:
        raise SystemExit("FAIL: Telegram bot authentication failed")
    sent = session.post(base + "/sendMessage", json={
        "chat_id": chat_id, "text": build_report(),
        "disable_web_page_preview": True,
    }, timeout=12)
    data = sent.json()
    if sent.status_code != 200 or data.get("ok") is not True:
        raise SystemExit("FAIL: Telegram rejected the paper status report")
    print("SUCCESS: paper status report delivered; message_id=" + str(data["result"]["message_id"]))

if __name__ == "__main__":
    main()
