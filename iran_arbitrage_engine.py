import os
import json
import requests
from datetime import datetime
from telegram_utils import send_message

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
STATE_FILE = os.path.join(DATA_DIR, "arbitrage_state.json")
ROTATION_STATE_FILE = os.path.join(DATA_DIR, "rotation_state.json")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.tgju.org/"
}

def load_json(filepath):
    if os.path.exists(filepath):
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_json(filepath, data):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def fetch_gold_ounce_usd():
    for url, parser in [
        ("https://data-api.binance.vision/api/v3/ticker/price?symbol=PAXGUSDT", lambda d: float(d.get("price", 0))),
        ("https://fapi.xt.com/future/market/v1/public/q/ticker?symbol=paxg_usdt", lambda d: float(d.get("result", {}).get("p", 0) or d.get("result", {}).get("price", 0)))
    ]:
        try:
            r = requests.get(url, timeout=5, headers=HEADERS)
            if r.status_code == 200:
                val = parser(r.json())
                if val > 1000:
                    return val
        except Exception:
            pass
    return None

def fetch_usdt_toman():
    try:
        r = requests.get("https://api.wallex.ir/v1/markets", timeout=5, headers=HEADERS)
        if r.status_code == 200:
            p = float(r.json()["result"]["symbols"]["USDTTMN"]["stats"]["lastPrice"])
            if p > 10000:
                return p
    except Exception:
        pass
    try:
        r = requests.get("https://api.nobitex.ir/market/stats", timeout=5, headers=HEADERS)
        if r.status_code == 200:
            p = float(r.json()["stats"]["usdt-rls"]["latest"]) / 10.0
            if p > 10000:
                return p
    except Exception:
        pass
    return None

def fetch_tgju_data():
    try:
        r = requests.get("https://call1.tgju.org/ajax.json", timeout=6, headers=HEADERS)
        if r.status_code == 200:
            curr = r.json().get("current", {})
            def parse_v(k):
                s = curr.get(k, {}).get("p", "").replace(",", "")
                return (float(s) / 10.0) if s else None
            return {
                "dollar_cash": parse_v("price_dollar_rl"),
                "aed_toman": parse_v("price_aed"),
                "gold_18k": parse_v("geram18"),
                "emami_coin": parse_v("sekeb")
            }
    except Exception:
        pass
    return {}

def fetch_rahavard_gold_funds():
    funds = {}
    try:
        r = requests.get("https://rahavard365.com/api/web/v1/markets/gold", timeout=6, headers=HEADERS)
        if r.status_code == 200:
            items = r.json().get("data", [])
            for item in items[:5]:
                sym = item.get("symbol_fa", "")
                last_p = item.get("close_price", 0) / 10.0
                if sym and last_p > 0:
                    funds[sym] = last_p
    except Exception:
        pass
    return funds

def get_market_data():
    paxg = fetch_gold_ounce_usd()
    usdt = fetch_usdt_toman()
    tgju = fetch_tgju_data()
    rahavard_funds = fetch_rahavard_gold_funds()

    dollar_cash = tgju.get("dollar_cash") or usdt
    aed_toman = tgju.get("aed_toman")
    gold_18k = tgju.get("gold_18k")
    emami_coin = tgju.get("emami_coin")

    if not paxg or not usdt or not gold_18k or not emami_coin:
        return None

    return {
        "paxg_usd": paxg,
        "usdt_toman": usdt,
        "dollar_cash_toman": dollar_cash,
        "aed_toman": aed_toman,
        "gold_18k_market": gold_18k,
        "emami_market": emami_coin,
        "rahavard_funds": rahavard_funds
    }

def calculate_metrics(data):
    paxg = data["paxg_usd"]
    usdt = data["usdt_toman"]
    coin_market = data["emami_market"]
    gold_market = data["gold_18k_market"]

    gold_18k_intrinsic = (paxg * usdt / 31.1034768) * 0.750
    coin_intrinsic = (paxg * usdt / 31.1034768) * (8.133 * 0.900)

    coin_bubble_toman = coin_market - coin_intrinsic
    coin_bubble_pct = (coin_bubble_toman / coin_market) * 100.0

    gold_bubble_toman = gold_market - gold_18k_intrinsic
    gold_bubble_pct = (gold_bubble_toman / gold_market) * 100.0

    dirham_usd_parity = (data["aed_toman"] * 3.6725) if data.get("aed_toman") else None
    tether_dollar_diff = (usdt - data["dollar_cash_toman"]) if data.get("dollar_cash_toman") else None

    return {
        "gold_18k_intrinsic": gold_18k_intrinsic,
        "gold_18k_bubble_toman": gold_bubble_toman,
        "gold_18k_bubble_pct": gold_bubble_pct,
        "coin_intrinsic": coin_intrinsic,
        "coin_bubble_toman": coin_bubble_toman,
        "coin_bubble_pct": coin_bubble_pct,
        "dirham_usd_parity": dirham_usd_parity,
        "tether_dollar_diff": tether_dollar_diff
    }

def build_bubble_meter(bubble_pct: float, kind: str = "coin"):
    if kind == "coin":
        low_action = "خرید سکه امامی از محل تتر یا طلای آب‌شده (فرصت شکار اهرم طلا)"
        hold_action = "نگهداری سکه فعلی؛ ورود پلکانی با حجم کم"
        warm_action = "از خرید جدید سکه پرهیز کنید؛ آماده نقد کردن باشید"
        high_action = "نقد کردن سکه و سوئیچ به طلای آب‌شده یا صندوق‌های طلای بورس (عیار، کهربا، طلا)"
    else:
        low_action = "خرید گرم طلای ۱۸ عیار (قیمت ارزنده نسبت به انس جهانی)"
        hold_action = "نگهداری طلای موجود؛ ورود پلکانی با حجم کم"
        warm_action = "خرید جدید طلا را متوقف کنید؛ فقط نگهداری"
        high_action = "نقد کردن طلای فیزیکی و سوئیچ به تتر یا صندوق‌های درآمد ثابت"

    if bubble_pct < 12.0:
        bars = "🟩 🟩 ⬜️ ⬜️ ⬜️"
        zone = "منطقه ارزنده (کف حباب)"
        advice = f"🟢 <b>بهترین اقدام: خرید</b> — {low_action}"
    elif bubble_pct < 20.0:
        bars = "🟩 🟩 🟩 ⬜️ ⬜️"
        zone = "منطقه منصفانه و متعادل"
        advice = f"🟡 <b>بهترین اقدام: صبر و نگهداری</b> — {hold_action}"
    elif bubble_pct < 28.0:
        bars = "🟨 🟨 🟨 🟨 ⬜️"
        zone = "منطقه گرم و هیجانی"
        advice = f"🟠 <b>بهترین اقدام: صبر و احتیاط</b> — {warm_action}"
    else:
        bars = "🟥 🟥 🟥 🟥 🟥"
        zone = "منطقه بحرانی (هیجان سقف)"
        advice = f"🔴 <b>بهترین اقدام: نقد کردن</b> — {high_action}"

    return bars, zone, advice

def check_and_send_rotation_alerts(metrics, data):
    rot_state = load_json(ROTATION_STATE_FILE)
    last_signal = rot_state.get("last_signal")
    bubble = metrics["coin_bubble_pct"]

    if bubble >= 28.0 and last_signal != "SELL_COIN":
        msg = (
            f"🚨 <b>هشدار چرخش دارایی: تخلیه حباب سکه و سوئیچ به طلای امن</b>\n\n"
            f"📊 حباب سکه امامی به رقم بحرانی <b>%{bubble:.2f}</b> رسیده است!\n"
            f"▫️ قیمت بازار سکه: <code>{data['emami_market']:,.0f} تومان</code>\n"
            f"▫️ ارزش طلای واقعی سکه: <code>{metrics['coin_intrinsic']:,.0f} تومان</code>\n\n"
            f"🔄 <b>فرمان استراتژی چرخش دارایی:</b>\n"
            f"تبدیل سکه امامی به <b>طلای ۱۸ عیار / آب‌شده یا صندوق‌های طلای بورس</b>.\n"
            f"💡 <i>هدف: ذخیره سود حباب و جلوگیری از افت ریالی در صورت تخلیه هیجان بازار.</i>\n\n"
            f"🆔 @crypto_digest_ir | #رادار_چرخش_دارایی #سیگنال_سکه"
        )
        send_message(msg, pin=True)
        rot_state["last_signal"] = "SELL_COIN"
        save_json(ROTATION_STATE_FILE, rot_state)

    elif bubble <= 12.0 and last_signal != "BUY_COIN":
        msg = (
            f"💎 <b>سیگنال ورود و چرخش دارایی: شکار سکه در کف حباب</b>\n\n"
            f"📊 حباب سکه امامی به کف ارزنده <b>%{bubble:.2f}</b> کاهش یافت!\n"
            f"▫️ قیمت بازار سکه: <code>{data['emami_market']:,.0f} تومان</code>\n"
            f"▫️ ارزش ذاتی: <code>{metrics['coin_intrinsic']:,.0f} تومان</code>\n\n"
            f"🔄 <b>فرمان استراتژی چرخش دارایی:</b>\n"
            f"تبدیل طلای آب‌شده یا تتر به <b>سکه طرح جدید (امامی)</b>.\n"
            f"💡 <i>منطق: در موج‌های صعودی بعدی، سکه بالاترین بازدهی اهرمی را ثبت می‌کند.</i>\n\n"
            f"🆔 @crypto_digest_ir | #رادار_چرخش_دارایی #فرصت_سکه"
        )
        send_message(msg, pin=True)
        rot_state["last_signal"] = "BUY_COIN"
        save_json(ROTATION_STATE_FILE, rot_state)

def run_arbitrage_report(is_evening_eval=False):
    data = get_market_data()
    if not data:
        print("[ARBITRAGE] Essential live market data unreachable. Aborting without fallback.")
        return False

    metrics = calculate_metrics(data)
    state = load_json(STATE_FILE)
    today_str = datetime.utcnow().strftime("%Y-%m-%d")

    if state.get("date") != today_str:
        state = {"date": today_str, "snapshots": []}

    now_tehran = datetime.utcnow().strftime("%H:%M")
    state["snapshots"].append({
        "time": now_tehran,
        "coin_bubble_pct": metrics["coin_bubble_pct"],
        "coin_market": data["emami_market"],
        "usdt": data["usdt_toman"]
    })
    save_json(STATE_FILE, state)

    check_and_send_rotation_alerts(metrics, data)

    coin_bars, coin_zone, coin_advice = build_bubble_meter(metrics["coin_bubble_pct"], "coin")
    gold_bars, gold_zone, gold_advice = build_bubble_meter(metrics["gold_18k_bubble_pct"], "gold")

    if is_evening_eval:
        snaps = state["snapshots"]
        bubbles = [s["coin_bubble_pct"] for s in snaps]
        min_b = min(bubbles)
        max_b = max(bubbles)
        avg_b = sum(bubbles) / len(bubbles)

        msg = (
            f"🌙 <b>ارزیابی و تحلیل شامگاهی حباب و آربیتراژ بازار طلا و ارز</b>\n\n"
            f"📅 تاریخ: <code>{today_str}</code>\n\n"
            f"🪙 <b>کارنامه نوسان حباب سکه امامی امروز:</b>\n"
            f"▫️ کمترین حباب ثبت‌شده: <code>%{min_b:.2f}</code>\n"
            f"▫️ بیشترین حباب ثبت‌شده: <code>%{max_b:.2f}</code>\n"
            f"▫️ میانگین حباب روز: <code>%{avg_b:.2f}</code>\n\n"
            f"📊 <b>وضعیت پایانی بازار:</b>\n"
            f"▫️ سکه امامی: <code>{data['emami_market']:,.0f} تومان</code> (ارزش ذاتی: <code>{metrics['coin_intrinsic']:,.0f}</code>)\n"
            f"🎚 {coin_bars} — {coin_zone}\n"
            f"{coin_advice}\n\n"
            f"▫️ گرم طلای ۱۸ عیار: <code>{data['gold_18k_market']:,.0f} تومان</code> (ارزش ذاتی: <code>{metrics['gold_18k_intrinsic']:,.0f}</code>)\n"
            f"▫️ تتر صرافی‌ها: <code>{data['usdt_toman']:,.0f} تومان</code>\n\n"
            f"💡 <i>این توصیه‌ها بر پایه مدل ریاضی ارزش ذاتی است؛ تصمیم نهایی با شماست.</i>\n\n"
            f"🆔 @crypto_digest_ir | #ارزیابی_شامگاهی #حباب_سکه"
        )
        send_message(msg, pin=True)
    else:
        diff_str = f"▫️ اسپرد تتر و اسکناس: <code>{metrics['tether_dollar_diff']:+,.0f} تومان</code>\n" if metrics["tether_dollar_diff"] is not None else ""
        parity_str = f"▫️ برابری درهم امارات: <code>{metrics['dirham_usd_parity']:,.0f} تومان</code>\n" if metrics["dirham_usd_parity"] is not None else ""

        funds_str = ""
        if data.get("rahavard_funds"):
            f_lines = [f"▫️ {k}: <code>{v:,.0f} ت</code>" for k, v in list(data["rahavard_funds"].items())[:2]]
            funds_str = f"\n🏦 <b>صندوق‌های طلای بورس (ره‌آورد ۳۶۵):</b>\n" + "\n".join(f_lines) + "\n"

        msg = (
            f"⚖️ <b>پالس زنده آربیتراژ، حباب و چرخش دارایی‌ها</b>\n\n"
            f"🪙 <b>سکه طرح جدید (امامی):</b>\n"
            f"▫️ قیمت بازار: <code>{data['emami_market']:,.0f} تومان</code>\n"
            f"▫️ ارزش ذاتی واقعی: <code>{metrics['coin_intrinsic']:,.0f} تومان</code>\n"
            f"▫️ حباب سکه: <b>%{metrics['coin_bubble_pct']:.2f}</b>\n"
            f"🎚 {coin_bars} — {coin_zone}\n"
            f"{coin_advice}\n\n"
            f"🥇 <b>طلای ۱۸ عیار (هر گرم):</b>\n"
            f"▫️ قیمت بازار: <code>{data['gold_18k_market']:,.0f} تومان</code>\n"
            f"▫️ ارزش ذاتی واقعی: <code>{metrics['gold_18k_intrinsic']:,.0f} تومان</code>\n"
            f"▫️ حباب گرم طلا: <b>%{metrics['gold_18k_bubble_pct']:.2f}</b>\n"
            f"🎚 {gold_bars} — {gold_zone}\n"
            f"{gold_advice}\n\n"
            f"💵 <b>دلار، تتر و برابری ارزی:</b>\n"
            f"▫️ تتر زنده: <code>{data['usdt_toman']:,.0f} تومان</code>\n"
            f"▫️ انس جهانی طلا: <code>${data['paxg_usd']:,.2f}</code>\n"
            f"{parity_str}"
            f"{diff_str}"
            f"{funds_str}\n"
            f"💡 <i>توصیه‌ها بر پایه ارزش ذاتی و استراتژی چرخش دارایی؛ تصمیم نهایی با شماست.</i>\n"
            f"🆔 @crypto_digest_ir | #حباب_سکه #طلا_۱۸_عیار #آربیتراژ_تتر"
        )
        send_message(msg, pin=False)

    print(f"[ARBITRAGE] Report dispatched successfully (Evening={is_evening_eval}).")
    return True

if __name__ == "__main__":
    is_evening = "--evening" in os.sys.argv
    run_arbitrage_report(is_evening_eval=is_evening)
