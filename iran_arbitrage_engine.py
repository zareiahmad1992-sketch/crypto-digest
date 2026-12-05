#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Iran Gold, Coin & FX Arbitrage / Bubble Engine (Tehran Timezone UTC+03:30)
- 4 Daily Snapshots: 09:30, 12:30, 15:30, 18:30 Tehran
- 1 Evening Retrospective (Pinned): 22:00 Tehran (jitter-tolerant >= 21:45)
- 4-Tier Visual Bubble Meter + Smart Rotation Alerts (>=28% bourse funds, <12% coin value)
- Zero mock/fallback fake prices: missing feeds produce UNKNOWN and suppress alerts
"""

import os
import sys
import json
import time
import re
import requests
from datetime import datetime, timezone, timedelta
from statistics import median

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
BOT_TOKEN = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN", "")
CHANNEL_ID = os.getenv("CHANNEL_ID") or os.getenv("TELEGRAM_CHANNEL_ID", "")

DATA_DIR = "data"
ARB_STATE_FILE = os.path.join(DATA_DIR, "arbitrage_state.json")
ROTATION_STATE_FILE = os.path.join(DATA_DIR, "rotation_state.json")
LAST_SOURCE_QUALITY = {}

BINANCE_PAXG_URL = "https://data-api.binance.vision/api/v3/ticker/price?symbol=PAXGUSDT"
COINGECKO_PAXG_URL = "https://api.coingecko.com/api/v3/simple/price?ids=pax-gold&vs_currencies=usd"
XT_PAXG_URL = "https://fapi.xt.com/future/market/v1/public/q/ticker?symbol=paxg_usdt"
WALLEX_URL = "https://api.wallex.ir/v1/markets"
NOBITEX_URL = "https://api.nobitex.ir/market/stats"
TGJU_URL = "https://call1.tgju.org/ajax.json"

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "Mozilla/5.0 (CryptoDigestIranArb/2.0)"})


def tehran_now() -> datetime:
    return datetime.now(TEHRAN_TZ)


def calc_intrinsic_18k(paxg_usd: float, usdt_toman: float) -> float:
    if paxg_usd <= 0 or usdt_toman <= 0:
        return 0.0
    return (float(paxg_usd) * float(usdt_toman) / 31.1034768) * 0.750


def calc_intrinsic_emami(paxg_usd: float, usdt_toman: float) -> float:
    if paxg_usd <= 0 or usdt_toman <= 0:
        return 0.0
    return (float(paxg_usd) * float(usdt_toman) / 31.1034768) * (8.133 * 0.900)


def calc_bubble_pct(market_price: float, intrinsic_price: float) -> float:
    if market_price <= 0 or intrinsic_price <= 0:
        return 0.0
    return ((float(market_price) - float(intrinsic_price)) / float(intrinsic_price)) * 100.0


def calc_dirham_usd_parity(aed_toman: float) -> float:
    if aed_toman <= 0:
        return 0.0
    return float(aed_toman) * 3.6725


def get_bubble_meter(bubble_pct: float) -> tuple:
    b = float(bubble_pct)
    if b < 12.0:
        return ("🟩 🟩 ⬜️ ⬜️ ⬜️", "منطقه ارزنده (کف حباب) | بهترین اقدام: خرید پله‌ای")
    if b < 20.0:
        return ("🟩 🟩 🟩 ⬜️ ⬜️", "منطقه منصفانه و متعادل | بهترین اقدام: صبر و نگهداری")
    if b < 28.0:
        return ("🟨 🟨 🟨 🟨 ⬜️", "منطقه گرم و هیجانی | بهترین اقدام: صبر و احتیاط")
    return ("🟥 🟥 🟥 🟥 🟥", "منطقه بحرانی (اشباع سقف) | بهترین اقدام: شناسایی سود و خروج")


def _clean_num(val) -> float:
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = re.sub(r"[^0-9.\-]", "", str(val))
    try:
        return float(s) if s else 0.0
    except Exception:
        return 0.0


def _consensus(values: list, max_disagreement_pct: float, min_sources: int = 2):
    valid = [float(x) for x in values if isinstance(x, (int, float)) and 0 < float(x) < float("inf")]
    if len(valid) < min_sources:
        return 0.0, {"sources_usable": len(valid), "disagreement_pct": None, "status": "INSUFFICIENT_SOURCES"}
    mid = median(valid)
    disagreement = (max(valid) - min(valid)) / mid * 100.0 if mid > 0 else 999.0
    if disagreement > max_disagreement_pct:
        return 0.0, {"sources_usable": len(valid), "disagreement_pct": round(disagreement, 3), "status": "SOURCE_DISAGREEMENT"}
    return mid, {"sources_usable": len(valid), "disagreement_pct": round(disagreement, 3), "status": "CONSENSUS"}


def fetch_paxg_usd() -> float:
    values = []
    sources = []
    try:
        r = SESSION.get(BINANCE_PAXG_URL, timeout=10)
        p = _clean_num(r.json().get("price")) if r.status_code == 200 else 0.0
        if 1000.0 < p < 15000.0:
            values.append(p)
            sources.append("Binance")
    except Exception:
        pass
    try:
        r = SESSION.get(COINGECKO_PAXG_URL, timeout=10)
        p = _clean_num(r.json().get("pax-gold", {}).get("usd")) if r.status_code == 200 else 0.0
        if 1000.0 < p < 15000.0:
            values.append(p)
            sources.append("CoinGecko")
    except Exception:
        pass
    try:
        r = SESSION.get(XT_PAXG_URL, timeout=8)
        res = (r.json().get("result") or {}) if r.status_code == 200 else {}
        p = _clean_num(res.get("c") or res.get("p"))
        if 1000.0 < p < 15000.0:
            values.append(p)
            sources.append("XT")
    except Exception:
        pass
    price, quality = _consensus(values, max_disagreement_pct=1.5, min_sources=2)
    quality["sources"] = sources
    LAST_SOURCE_QUALITY["paxg"] = quality
    return price


def fetch_usdt_toman() -> float:
    values = []
    sources = []
    try:
        r = SESSION.get(WALLEX_URL, timeout=10)
        sym = (r.json().get("result", {}).get("symbols") or {}).get("USDTTMN", {}) if r.status_code == 200 else {}
        p = _clean_num((sym.get("stats") or {}).get("lastPrice"))
        if p > 10000:
            values.append(p)
            sources.append("Wallex")
    except Exception:
        pass
    try:
        r = SESSION.get(NOBITEX_URL, params={"srcCurrency": "usdt", "dstCurrency": "rls"}, timeout=10)
        st = (r.json().get("stats") or {}).get("usdt-rls", {}) if r.status_code == 200 else {}
        p = _clean_num(st.get("latest")) / 10.0
        if p > 10000:
            values.append(p)
            sources.append("Nobitex")
    except Exception:
        pass
    price, quality = _consensus(values, max_disagreement_pct=2.0, min_sources=2)
    quality["sources"] = sources
    LAST_SOURCE_QUALITY["usdt"] = quality
    return price


def fetch_tgju_market() -> dict:
    """Fetch live Emami Coin, 18k Gold, AED Dirham, and USD from TGJU (Rial -> Toman)."""
    out = {"emami": 0.0, "gold18": 0.0, "aed": 0.0, "usd_free": 0.0, "ons": 0.0}
    try:
        r = SESSION.get(TGJU_URL, timeout=12)
        if r.status_code != 200:
            return out
        cur = (r.json().get("current") or {})
        def _toman(key):
            val = _clean_num((cur.get(key) or {}).get("p"))
            return val / 10.0 if val > 0 else 0.0

        out["emami"] = _toman("sekee")
        out["gold18"] = _toman("geram18")
        out["aed"] = _toman("price_aed")
        out["usd_free"] = _toman("price_dollar_rl")
        out["ons"] = _clean_num((cur.get("ons") or {}).get("p"))
    except Exception:
        pass
    return out


def fetch_all_market_data() -> dict:
    paxg = fetch_paxg_usd()
    usdt = fetch_usdt_toman()
    tgju = fetch_tgju_market()


    emami = tgju["emami"]
    gold18 = tgju["gold18"]
    aed = tgju["aed"]

    status = "OK" if (paxg > 0 and usdt > 0 and emami > 0 and gold18 > 0) else "UNKNOWN"
    intr_18k = calc_intrinsic_18k(paxg, usdt)
    intr_emami = calc_intrinsic_emami(paxg, usdt)
    emami_bubble = calc_bubble_pct(emami, intr_emami) if status == "OK" else 0.0
    gold18_bubble = calc_bubble_pct(gold18, intr_18k) if status == "OK" else 0.0
    dirham_usd = calc_dirham_usd_parity(aed) if aed > 0 else 0.0
    usdt_dirham_diff = ((usdt - dirham_usd) / dirham_usd * 100.0) if (usdt > 0 and dirham_usd > 0) else 0.0

    return {
        "status": status,
        "source_quality": LAST_SOURCE_QUALITY.copy(),
        "paxg_usd": paxg,
        "usdt_toman": usdt,
        "emami_toman": emami,
        "gold18_toman": gold18,
        "aed_toman": aed,
        "dirham_usd_toman": dirham_usd,
        "usdt_dirham_diff_pct": round(usdt_dirham_diff, 2),
        "intrinsic_18k": intr_18k,
        "intrinsic_emami": intr_emami,
        "emami_bubble_pct": round(emami_bubble, 2),
        "gold18_bubble_pct": round(gold18_bubble, 2),
    }


def classify_schedule_slot(now_ir: datetime) -> str:
    """
    Jitter-tolerant Tehran schedule router:
    - >= 21:45 Tehran -> RETRO (Evening Retrospective, 22:00 target)
    - 09:00..11:59 -> SNAP_0930
    - 12:00..14:59 -> SNAP_1230
    - 15:00..17:59 -> SNAP_1530
    - 18:00..21:44 -> SNAP_1830
    - else -> SNAP_MANUAL
    """
    hm = now_ir.hour * 60 + now_ir.minute
    if hm >= 21 * 60 + 45:
        return "RETRO"
    if 9 * 60 <= hm < 12 * 60:
        return "SNAP_0930"
    if 12 * 60 <= hm < 15 * 60:
        return "SNAP_1230"
    if 15 * 60 <= hm < 18 * 60:
        return "SNAP_1530"
    if 18 * 60 <= hm < 21 * 60 + 45:
        return "SNAP_1830"
    return "SNAP_MANUAL"


def evaluate_rotation_signal(bubble_pct: float, prev_signal: str) -> tuple:
    """
    Returns (new_signal_state, should_alert, alert_text).
    Triggers smart rotation alert when crossing >=28% (bourse gold funds) or <12% (value zone).
    """
    b = float(bubble_pct)
    if b >= 28.0:
        sig = "ROTATE_TO_BOURSE_FUNDS"
        if prev_signal != sig:
            msg = (
                "🚨 <b>هشدار چرخش هوشمند سرمایه (آربیتراژ حباب بحرانی)</b>\n"
                "━━━━━━━━━━━━━━━━━━━━━\n"
                f"🔴 حباب سکه امامی به سطح بحرانی <code>{b:+.1f}%</code> رسید!\n"
                "💡 <b>استراتژی پیشنهادی آربیتراژ:</b>\n"
                "• خروج پله‌ای از سکه فیزیکی پرحباب\n"
                "• چرخش نقدینگی به سمت <b>صندوق‌های طلای بورسی</b> (عیار / لوتوس / کهربا) یا طلای ۱۸ عیار با حباب نزدیک به صفر\n"
                "━━━━━━━━━━━━━━━━━━━━━\n"
                "🆔 @crypto_digest_ir\n"
                "#آربیتراژ_طلا #چرخش_سرمایه #حباب_سکه"
            )
            return (sig, True, msg)
        return (sig, False, "")
    if b < 12.0:
        sig = "BUY_COIN_VALUE_ZONE"
        if prev_signal != sig:
            msg = (
                "💎 <b>هشدار منطقه ارزنده سکه (کف حباب)</b>\n"
                "━━━━━━━━━━━━━━━━━━━━━\n"
                f"🟢 حباب سکه امامی به سطح جذاب <code>{b:+.1f}%</code> کاهش یافت.\n"
                "💡 <b>استراتژی پیشنهادی:</b>\n"
                "• سکه امامی نسبت به ارزش ذاتی در محدوده کف حباب قرار دارد و گزینه مناسبی برای خرید پله‌ای است.\n"
                "━━━━━━━━━━━━━━━━━━━━━\n"
                "🆔 @crypto_digest_ir\n"
                "#آربیتراژ_طلا #کف_حباب #سکه_امامی"
            )
            return (sig, True, msg)
        return (sig, False, "")
    return ("NEUTRAL", False, "")


def format_snapshot_message(m: dict, now_ir: datetime) -> str:
    meter, advice = get_bubble_meter(m["emami_bubble_pct"])
    t_str = now_ir.strftime("%H:%M")
    d_str = now_ir.strftime("%Y/%m/%d")
    quality = m.get("source_quality", {})
    paxg_q = quality.get("paxg", {})
    usdt_q = quality.get("usdt", {})
    quality_line = (
        f"🧪 کیفیت داده: PAXG {paxg_q.get('sources_usable', 0)} منبع / اختلاف {paxg_q.get('disagreement_pct')}% | "
        f"USDT {usdt_q.get('sources_usable', 0)} منبع / اختلاف {usdt_q.get('disagreement_pct')}%\n"
    )
    dirham_line = (
        f"🇦🇪 دلار برابری درهم دبی: <code>{m['dirham_usd_toman']:,.0f}</code> تومان "
        f"(اختلاف تتر: <code>{m['usdt_dirham_diff_pct']:+.2f}%</code>)\n"
        if m["dirham_usd_toman"] > 0 else ""
    )
    return (
        f"⚖️ <b>رادار آربیتراژ و حباب‌سنج طلا، سکه و ارز</b>\n"
        f"📅 <code>{d_str}</code> | ⏰ ساعت <code>{t_str}</code> تهران\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🟡 <b>انس جهانی (PAXG):</b> <code>${m['paxg_usd']:,.1f}</code>\n"
        f"💵 <b>تتر آزاد (USDT):</b> <code>{m['usdt_toman']:,.0f}</code> تومان\n"
        f"{quality_line}"
        f"{dirham_line}"
        f"✨ <b>گرم طلای ۱۸ عیار:</b> <code>{m['gold18_toman']:,.0f}</code> تومان\n"
        f"   ▫️ ارزش ذاتی: <code>{m['intrinsic_18k']:,.0f}</code> | حباب: <code>{m['gold18_bubble_pct']:+.1f}%</code>\n"
        f"🪙 <b>سکه تمام امامی:</b> <code>{m['emami_toman']:,.0f}</code> تومان\n"
        f"   ▫️ ارزش ذاتی: <code>{m['intrinsic_emami']:,.0f}</code> | حباب: <code>{m['emami_bubble_pct']:+.1f}%</code>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🌡 <b>شاخص دماسنج حباب سکه:</b>\n"
        f"{meter}\n"
        f"📌 <b>{advice}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🆔 @crypto_digest_ir\n"
        f"#حباب_سکه #طلای_۱۸عیار #تتر #آربیتراژ"
    )


def format_retrospective_message(m: dict, snapshots: list, now_ir: datetime) -> str:
    meter, advice = get_bubble_meter(m["emami_bubble_pct"])
    d_str = now_ir.strftime("%Y/%m/%d")
    t_str = now_ir.strftime("%H:%M")

    trend_lines = []
    if snapshots:
        first = snapshots[0]
        d_usdt = m["usdt_toman"] - float(first.get("usdt", m["usdt_toman"]))
        d_coin = m["emami_toman"] - float(first.get("coin_market", m["emami_toman"]))
        d_bub = m["emami_bubble_pct"] - float(first.get("coin_bubble_pct", m["emami_bubble_pct"]))
        trend_lines.append(f"📈 <b>تغییرات نسبت به صبح ({first.get('time', '09:30')}):</b>")
        trend_lines.append(f"• تتر آزاد: <code>{d_usdt:+,.0f}</code> تومان")
        trend_lines.append(f"• سکه امامی: <code>{d_coin:+,.0f}</code> تومان")
        trend_lines.append(f"• تغییر حباب سکه: <code>{d_bub:+.2f}%</code>")
        bubbles = [float(s.get("coin_bubble_pct", 0.0)) for s in snapshots] + [m["emami_bubble_pct"]]
        trend_lines.append(f"• کف/سقف حباب امروز: <code>{min(bubbles):+.1f}%</code> تا <code>{max(bubbles):+.1f}%</code>")
    else:
        trend_lines.append("ℹ️ <i>اسنپ‌شات پایانی روز با نرخ‌های لحظه‌ای ثبت شد.</i>")

    trend_block = "\n".join(trend_lines)
    return (
        f"🌙 <b>جمع‌بندی شبانه بازار طلا، سکه و ارز ایران</b> 📌\n"
        f"📅 <code>{d_str}</code> | ⏰ ساعت <code>{t_str}</code> تهران\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"💵 تتر آزاد: <code>{m['usdt_toman']:,.0f}</code> تومان\n"
        f"✨ گرم ۱۸ عیار: <code>{m['gold18_toman']:,.0f}</code> تومان (حباب <code>{m['gold18_bubble_pct']:+.1f}%</code>)\n"
        f"🪙 سکه امامی: <code>{m['emami_toman']:,.0f}</code> تومان (حباب <code>{m['emami_bubble_pct']:+.1f}%</code>)\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"{trend_block}\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🌡 <b>وضعیت حباب در پایان روز:</b>\n"
        f"{meter}\n"
        f"📌 <b>{advice}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🆔 @crypto_digest_ir\n"
        f"#جمع‌بندی_شبانه #آربیتراژ_طلا #حباب_سکه"
    )


def send_telegram(text: str, pin: bool = False) -> bool:
    bot_token = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN") or BOT_TOKEN
    channel_id = os.getenv("CHANNEL_ID") or os.getenv("TELEGRAM_CHANNEL_ID") or CHANNEL_ID
    if not bot_token or not channel_id:
        print(f"[TG-LOCAL-ARB] (pin={pin}) {text[:180].replace(chr(10), ' ')}...")
        return False

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": channel_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    for attempt in range(1, 4):
        try:
            r = SESSION.post(url, json=payload, timeout=15)
            if r.status_code == 200:
                msg_id = r.json().get("result", {}).get("message_id")
                if pin and msg_id:
                    try:
                        SESSION.post(
                            f"https://api.telegram.org/bot{bot_token}/pinChatMessage",
                            json={"chat_id": channel_id, "message_id": msg_id, "disable_notification": True},
                            timeout=10,
                        )
                    except Exception:
                        pass
                return True
            if r.status_code == 429:
                time.sleep(3)
                continue
            if r.status_code == 400 and ("parse" in r.text.lower() or "entities" in r.text.lower()):
                plain = dict(payload)
                plain.pop("parse_mode", None)
                plain["text"] = re.sub(r"<[^>]+>", "", text)
                r_fb = SESSION.post(url, json=plain, timeout=15)
                if r_fb.status_code == 200:
                    return True
            time.sleep(1.5 * attempt)
        except Exception:
            time.sleep(1.5 * attempt)
    return False


def load_json(path: str, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default


def save_json(path: str, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def main():
    now_ir = tehran_now()
    today_str = now_ir.strftime("%Y-%m-%d")
    has_tg = bool(os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN")) and bool(
        os.getenv("CHANNEL_ID") or os.getenv("TELEGRAM_CHANNEL_ID")
    )
    can_persist = has_tg or os.getenv("ALLOW_LOCAL_STATE_WRITE") == "1"

    m = fetch_all_market_data()
    print(
        f"[*] Iran Arb {now_ir.strftime('%Y-%m-%d %H:%M')} Tehran | status={m['status']} "
        f"| PAXG=${m['paxg_usd']} | USDT={m['usdt_toman']:,.0f} | Emami={m['emami_toman']:,.0f} ({m['emami_bubble_pct']:+.2f}%)"
    )

    if m["status"] != "OK":
        print("[!] Live market data incomplete (UNKNOWN) -> suppressing report & rotation alerts.")
        return

    state = load_json(ARB_STATE_FILE, {"date": today_str, "snapshots": [], "sent_slots": [], "retro_sent": False})
    if state.get("date") != today_str:
        state = {"date": today_str, "snapshots": [], "sent_slots": [], "retro_sent": False}

    slot = "RETRO" if "--retro" in sys.argv else classify_schedule_slot(now_ir)
    force = "--force" in sys.argv

    snap_entry = {
        "time": now_ir.strftime("%H:%M"),
        "slot": slot,
        "coin_bubble_pct": m["emami_bubble_pct"],
        "coin_market": m["emami_toman"],
        "usdt": m["usdt_toman"],
        "gold_18k": m["gold18_toman"],
        "paxg_usd": m["paxg_usd"],
    }

    if slot == "RETRO":
        if not state.get("retro_sent") or force:
            msg = format_retrospective_message(m, state.get("snapshots", []), now_ir)
            delivered = send_telegram(msg, pin=True)
            if can_persist and (delivered or force):
                state["retro_sent"] = True
                state.setdefault("snapshots", []).append(snap_entry)
                save_json(ARB_STATE_FILE, state)
                print("[+] Evening Retrospective delivered & pinned.")
        else:
            print("[*] Evening Retrospective already sent today; skipping duplicate.")
    else:
        if slot not in state.get("sent_slots", []) or slot == "SNAP_MANUAL" or force:
            msg = format_snapshot_message(m, now_ir)
            delivered = send_telegram(msg, pin=False)
            if can_persist and (delivered or force):
                state.setdefault("snapshots", []).append(snap_entry)
                if slot not in state.setdefault("sent_slots", []):
                    state["sent_slots"].append(slot)
                save_json(ARB_STATE_FILE, state)
                print(f"[+] Snapshot {slot} delivered & saved.")
        else:
            print(f"[*] Snapshot {slot} already sent today; skipping duplicate.")

    # Smart Rotation Check (only on valid OK data)
    rot_state = load_json(ROTATION_STATE_FILE, {"last_signal": "NEUTRAL"})
    new_sig, should_alert, rot_msg = evaluate_rotation_signal(m["emami_bubble_pct"], rot_state.get("last_signal", "NEUTRAL"))
    if should_alert:
        delivered_rot = send_telegram(rot_msg, pin=False)
        if can_persist and delivered_rot:
            rot_state["last_signal"] = new_sig
            rot_state["updated_at"] = now_ir.strftime("%Y-%m-%d %H:%M")
            save_json(ROTATION_STATE_FILE, rot_state)
            print(f"[+] Smart rotation alert sent: {new_sig}")
    elif can_persist and new_sig != rot_state.get("last_signal"):
        rot_state["last_signal"] = new_sig
        save_json(ROTATION_STATE_FILE, rot_state)


if __name__ == "__main__":
    main()
