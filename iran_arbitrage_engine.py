import os
import json
import requests
from datetime import datetime
from telegram_utils import send_telegram_message

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
STATE_FILE = os.path.join(DATA_DIR, "arbitrage_state.json")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.tgju.org/"
}

def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_state(state):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

def fetch_gold_ounce_usd():
    """دریافت قیمت زنده انس طلا از چند منبع زنده بدون دیتای فیک"""
    # 1. Binance PAXG
    try:
        r = requests.get("https://data-api.binance.vision/api/v3/ticker/price?symbol=PAXGUSDT", timeout=5, headers=HEADERS)
        if r.status_code == 200:
            val = float(r.json().get("price", 0))
            if val > 1000:
                return val
    except Exception:
        pass

    # 2. XT.com PAXG
    try:
        r = requests.get("https://fapi.xt.com/future/market/v1/public/q/ticker?symbol=paxg_usdt", timeout=5, headers=HEADERS)
        if r.status_code == 200:
            res = r.json().get("result", {})
            val = float(res.get("p", 0) or res.get("price", 0) or res.get("c", 0))
            if val > 1000:
                return val
    except Exception:
        pass

    # 3. TGJU ONS
    try:
        r = requests.get("https://call1.tgju.org/ajax.json", timeout=6, headers=HEADERS)
        if r.status_code == 200:
            data = r.json()
            ons_str = data.get("current", {}).get("ons", {}).get("p", "").replace(",", "")
            if ons_str:
                val = float(ons_str)
                if val > 1000:
                    return val
    except Exception:
        pass
    return None

def fetch_usdt_toman():
    """دریافت قیمت زنده تتر از صرافی‌های والکس و نوبیتکس و TGJU"""
    # 1. Wallex
    try:
        r = requests.get("https://api.wallex.ir/v1/markets", timeout=5, headers=HEADERS)
        if r.status_code == 200:
            p = float(r.json()["result"]["symbols"]["USDTTMN"]["stats"]["lastPrice"])
            if p > 10000:
                return p
    except Exception:
        pass

    # 2. Nobitex
    try:
        r = requests.get("https://api.nobitex.ir/market/stats", timeout=5, headers=HEADERS)
        if r.status_code == 200:
            p = float(r.json()["stats"]["usdt-rls"]["latest"]) / 10.0
            if p > 10000:
                return p
    except Exception:
        pass

    # 3. TGJU Dollar
    try:
        r = requests.get("https://call1.tgju.org/ajax.json", timeout=6, headers=HEADERS)
        if r.status_code == 200:
            p_str = r.json().get("current", {}).get("price_dollar_rl", {}).get("p", "").replace(",", "")
            if p_str:
                p = float(p_str) / 10.0
                if p > 10000:
                    return p
    except Exception:
        pass
    return None

def fetch_tgju_data():
    """دریافت قیمت سکه امامی، طلای ۱۸ عیار، دلار و درهم از TGJU"""
    try:
        r = requests.get("https://call1.tgju.org/ajax.json", timeout=7, headers=HEADERS)
        if r.status_code == 200:
            curr = r.json().get("current", {})
            def parse_val(key, is_rial=True):
                val_str = curr.get(key, {}).get("p", "").replace(",", "")
                if not val_str:
                    return None
                val = float(val_str)
                return (val / 10.0) if is_rial else val

            return {
                "dollar_cash": parse_val("price_dollar_rl", is_rial=True),
                "aed_toman": parse_val("price_aed", is_rial=True),
                "gold_18k": parse_val("geram18", is_rial=True),
                "emami_coin": parse_val("sekeb", is_rial=True)
            }
    except Exception:
        pass
    return {}

def get_market_data():
    paxg = fetch_gold_ounce_usd()
    usdt = fetch_usdt_toman()
    tgju = fetch_tgju_data()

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
        "emami_market": emami_coin
    }

def calculate_metrics(data):
    paxg = data["paxg_usd"]
    usdt = data["usdt_toman"]
    coin_market = data["emami_market"]
    gold_market = data["gold_18k_market"]

    # محاسبات استاندارد طلا و سکه
    gold_18k_intrinsic = (paxg * usdt / 31.1034768) * 0.750
    coin_intrinsic = (paxg * usdt / 31.1034768) * (8.133 * 0.900)

    coin_bubble_toman = coin_market - coin_intrinsic
    coin_bubble_pct = (coin_bubble_toman / coin_market) * 100.0

    gold_bubble_toman = gold_market - gold_18k_intrinsic
    gold_bubble_pct = (gold_bubble_toman / gold_market) * 100.0

    dirham_usd_parity = None
    if data.get("aed_toman"):
        dirham_usd_parity = data["aed_toman"] * 3.6725

    tether_dollar_diff = None
    if data.get("dollar_cash_toman"):
        tether_dollar_diff = usdt - data["dollar_cash_toman"]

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

def run_arbitrage_report(is_evening_eval=False):
    data = get_market_data()
    if not data:
        print("[ARBITRAGE] Essential live market data unreachable. Aborting without fallback.")
        return False

    metrics = calculate_metrics(data)
    state = load_state()
    today_str = datetime.utcnow().strftime("%Y-%m-%d")

    if state.get("date") != today_str:
        state = {
            "date": today_str,
            "snapshots": []
        }

    now_tehran = datetime.utcnow().strftime("%H:%M")
    snapshot = {
        "time": now_tehran,
        "coin_bubble_pct": metrics["coin_bubble_pct"],
        "coin_market": data["emami_market"],
        "usdt": data["usdt_toman"],
        "gold_18k": data["gold_18k_market"]
    }
    state["snapshots"].append(snapshot)
    save_state(state)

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
            f"▫️ گرم طلای ۱۸ عیار: <code>{data['gold_18k_market']:,.0f} تومان</code> (ارزش ذاتی: <code>{metrics['gold_18k_intrinsic']:,.0f}</code>)\n"
            f"▫️ تتر صرافی‌ها: <code>{data['usdt_toman']:,.0f} تومان</code>\n\n"
            f"💡 <i>ارزیابی تحلیلی: ورود به سکه امامی در حباب بالای ۲۰٪ با ریسک بالا ارزیابی می‌شود؛ حباب زیر ۱۲٪ محدوده کم‌ریسک خرید صندوق‌ها و طلاست.</i>\n\n"
            f"🆔 @crypto_digest_ir | #ارزیابی_شامگاهی #حباب_سکه"
        )
        send_telegram_message(msg, pin=True)
    else:
        diff_str = ""
        if metrics["tether_dollar_diff"] is not None:
            diff_str = f"▫️ اختلاف تتر و اسکناس: <code>{metrics['tether_dollar_diff']:+,.0f} تومان</code>\n"

        parity_str = ""
        if metrics["dirham_usd_parity"] is not None:
            parity_str = f"▫️ نرخ برابری درهم امارات: <code>{metrics['dirham_usd_parity']:,.0f} تومان</code>\n"

        msg = (
            f"⚖️ <b>پالس لحظه‌ای آربیتراژ و حباب طلا، سکه و ارز</b>\n\n"
            f"🪙 <b>سکه طرح جدید (امامی):</b>\n"
            f"▫️ قیمت بازار: <code>{data['emami_market']:,.0f} تومان</code>\n"
            f"▫️ ارزش ذاتی واقعی: <code>{metrics['coin_intrinsic']:,.0f} تومان</code>\n"
            f"▫️ حباب سکه: <b>%{metrics['coin_bubble_pct']:.2f}</b> (<code>{metrics['coin_bubble_toman']:,.0f} تومان</code>)\n\n"
            f"🥇 <b>طلای ۱۸ عیار (هر گرم):</b>\n"
            f"▫️ قیمت بازار: <code>{data['gold_18k_market']:,.0f} تومان</code>\n"
            f"▫️ ارزش ذاتی واقعی: <code>{metrics['gold_18k_intrinsic']:,.0f} تومان</code>\n"
            f"▫️ حباب گرم طلا: <b>%{metrics['gold_18k_bubble_pct']:.2f}</b>\n\n"
            f"💵 <b>دلار، تتر و ارز منطقه‌ای:</b>\n"
            f"▫️ تتر زنده: <code>{data['usdt_toman']:,.0f} تومان</code>\n"
            f"▫️ انس جهانی طلا: <code>${data['paxg_usd']:,.2f}</code>\n"
            f"{parity_str}"
            f"{diff_str}\n"
            f"🆔 @crypto_digest_ir | #حباب_سکه #طلا_۱۸_عیار #آربیتراژ_تتر"
        )
        send_telegram_message(msg, pin=False)

    print(f"[ARBITRAGE] Report dispatched successfully (Evening={is_evening_eval}).")
    return True

if __name__ == "__main__":
    is_evening = "--evening" in os.sys.argv
    run_arbitrage_report(is_evening_eval=is_evening)
