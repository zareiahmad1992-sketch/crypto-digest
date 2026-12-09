"""Send a read-only BTC paper/research status report to Telegram."""
import argparse
import json
import os
from pathlib import Path
import requests

def build_report(forward_report=None):
    lines = [
        "🧪 BTC LAB | PAPER / SHADOW STATUS",
        "",
        "وضعیت زیرساخت: سبز — تست‌های کنترل ریسک، تأیید ورود، دفترکل، Paper Session، کنترل Fill و بازیابی پس از Restart پاس شده‌اند.",
        "",
        "نتیجه پژوهش تاریخی (نه عملکرد زنده):",
        "• افق ۱h: دقت 62.31% در برابر خط مبنای خنثی 67.09%",
        "• افق ۴h: دقت 61.29% در برابر خط مبنای خنثی 66.04%",
        "• افق ۱۲h: دقت 57.45% در برابر خط مبنای خنثی 62.11%",
        "• بازپخش Mark Price: 26 از 27 سناریو منفی؛ یک مورد فقط +0.015R",
        "• هر ۲۷ سناریوی تأیید ورود نیز منفی بودند.",
        "",
        "معماری جدید چندتایم‌فریمی: موتور پژوهشی ۴h+۱h برای هم‌جهتی روند، ۳۰m برای Order Block و ۱۵m برای شکست بسته‌شدن کندل اضافه و CI آن موفق شد.",
        "حد ضرر: سوئینگ تأییدشده ۱۵m با حاشیه ATR؛ TP1/TP2 بر اساس 1R/2R؛ هدف نهایی از Order Block مخالف ۳۰m.",
        "این موتور فعلاً کاندید پژوهشی مستقل است؛ هنوز به دریافت زنده، تأیید تلگرام و Paper Session متصل نشده و هیچ سیگنال اجرایی تولید نمی‌کند.",
        "Order Block یک تشخیص الگوریتمی مبتنی بر displacement و شکست ساختار است، نه اثبات سفارش‌های نهادی."
    ]
    if isinstance(forward_report, dict):
        meta = forward_report.get("metadata", {})
        summary = forward_report.get("summary", {})
        lines += ["", "وضعیت مشاهده آینده‌نگر (فقط داده پس از Freeze):",
                  f"• تعداد مشاهدات: {summary.get('observations_total', summary.get('setups', 0))}",
                  f"• تأییدشده: {summary.get('confirmed', 0)} | بالغ‌شده: {summary.get('matured', 0)} | در انتظار افق: {summary.get('pending_horizon', 0)}",
                  f"• داده آینده‌نگر قابل استفاده: {'بله' if meta.get('prospective_data_available') else 'خیر'}",
                  f"• وضعیت دریافت زنده: {(meta.get('live_tail_collection') or {}).get('status', 'NOT_RECORDED')}",
                  "• این آمار نتیجه سودآوری نیست؛ تا تکمیل نمونه کافی، هیچ ادعای موفقیت معاملاتی نمی‌شود."]
    else:
        lines += ["", "داده آینده‌نگر: آخرین مشاهده ثبت‌شده صفر نمونه واجد شرایط داشت؛ دریافت زنده با محدودیت HTTP 451 مواجه شد. هنوز نتیجه اجرای آینده‌نگر قابل ارزیابی نیست."]
    lines += ["", "تصمیم: NO-GO برای معامله واقعی؛ فقط پایش و Paper/Shadow. هیچ سفارش واقعی ارسال نشده است.",
              "برای ورود به هر معامله، تأیید صریح کاربر همچنان الزامی است."]
    return "\n".join(lines)

def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--forward-report")
    args = parser.parse_args(argv)
    if os.getenv("PAPER_TELEGRAM_MODE") != "1":
        raise SystemExit("BLOCKED: PAPER_TELEGRAM_MODE must equal 1")
    token = os.getenv("BOT_TOKEN", "").strip()
    chat_id = os.getenv("CHANNEL_ID", "").strip()
    if not token or not chat_id:
        raise SystemExit("BLOCKED: Telegram credentials are not configured")
    forward_report = None
    if args.forward_report:
        forward_report = json.loads(Path(args.forward_report).read_text(encoding="utf-8"))
    session = requests.Session()
    base = "https://api.telegram.org/bot" + token
    me = session.get(base + "/getMe", timeout=12)
    me_data = me.json()
    if me.status_code != 200 or me_data.get("ok") is not True:
        raise SystemExit("FAIL: Telegram bot authentication failed")
    sent = session.post(base + "/sendMessage", json={
        "chat_id": chat_id, "text": build_report(forward_report),
        "disable_web_page_preview": True,
    }, timeout=12)
    data = sent.json()
    if sent.status_code != 200 or data.get("ok") is not True:
        raise SystemExit("FAIL: Telegram rejected the paper status report")
    print("SUCCESS: paper status report delivered; message_id=" + str(data["result"]["message_id"]))

if __name__ == "__main__":
    main()
