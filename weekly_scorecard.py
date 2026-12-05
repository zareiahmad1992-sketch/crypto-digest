#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Bulletproof Performance Scoreboard Engine (Tehran Timezone UTC+03:30)
- Daily Nightly Summary (--daily, 23:45 Tehran)
- Weekly Friday Scorecard (--weekly, 22:30 Tehran, pinned)
- Seamlessly normalizes BOTH legacy (SL_LOSS/pnl_pct) and new trade_history schemas
- Displays accurate Win Rate, Net R, Visual Ratio Bar, and Live Open Positions
"""

import os
import sys
import json
import time
import re
import requests
from datetime import datetime, timezone, timedelta

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
BOT_TOKEN = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN", "")
CHANNEL_ID = os.getenv("CHANNEL_ID") or os.getenv("TELEGRAM_CHANNEL_ID", "")

TRADE_HIST_FILE = "data/trade_history.json"
POSITIONS_FILE = "data/futures_positions.json"
LEGACY_POSITIONS_FILE = "data/active_positions.json"
XT_TICKER_URL = "https://fapi.xt.com/future/market/v1/public/q/ticker?symbol="

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "Mozilla/5.0 (CryptoDigestScoreboard/2.0)"})


def tehran_now() -> datetime:
    return datetime.now(TEHRAN_TZ)


def fmt_price(p: float) -> str:
    try:
        p = float(p)
    except Exception:
        return "0"
    if p <= 0:
        return "0"
    if p >= 1000:
        return f"{p:,.2f}"
    if p >= 1:
        return f"{p:.4f}"
    if p >= 0.01:
        return f"{p:.5f}"
    return f"{p:.8f}".rstrip("0").rstrip(".") if p < 0.0001 else f"{p:.7f}"


format_price = fmt_price


def load_trade_history(hist_file: str = TRADE_HIST_FILE) -> list:
    if os.path.exists(hist_file):
        try:
            with open(hist_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return data
        except Exception:
            pass
    return []


def load_active_positions(pos_file: str = POSITIONS_FILE, legacy_file: str = LEGACY_POSITIONS_FILE) -> dict:
    merged = {}
    for path in (legacy_file, pos_file):
        if path and os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                if isinstance(d, dict):
                    for k, v in d.items():
                        if not k.startswith("_") and isinstance(v, dict):
                            merged[k] = v
            except Exception:
                continue
    return merged


def normalize_trade(t: dict) -> dict:
    if not isinstance(t, dict):
        return {}
        if "r_net" in t:  # schema موتور فیوچرز v4 (R خالص بعد از کارمزد)
        ct = str(t.get("close_time") or "")
        return {
            "symbol": str(t.get("symbol") or "UNKNOWN").upper().replace("_USDT", "").replace("USDT", ""),
            "side": str(t.get("side") or "LONG").upper(),
            "entry": float(t.get("entry") or 0.0),
            "exit_price": float(t.get("exit_price") or 0.0),
            "r_multiple": round(float(t["r_net"]), 2),
            "exit_type": str(t.get("exit_reason") or "EXIT").upper(),
            "date": ct[:10],
            "closed_at": ct,
        }    
    raw_sym = str(t.get("symbol") or "UNKNOWN").upper().replace("_USDT", "").replace("USDT", "")
    side = str(t.get("side") or t.get("direction") or "LONG").upper()
    if side not in ("LONG", "SHORT"):
        side = "LONG" if "UP" in side or "BUY" in side else "SHORT"

    exit_type = str(t.get("exit_type") or t.get("result") or "EXIT").upper()
    date_str = str(t.get("date") or "")
    closed_at = str(t.get("closed_at") or "")
    if not date_str and len(closed_at) >= 10:
        date_str = closed_at[:10]

    r_val = t.get("r_multiple")
    pnl_pct = None
    try:
        if t.get("pnl_pct") is not None:
            pnl_pct = float(t.get("pnl_pct"))
    except Exception:
        pnl_pct = None

    if r_val is not None:
        try:
            r_mult = float(r_val)
        except Exception:
            r_mult = 0.0
    else:
        if "SL" in exit_type and "BE" not in exit_type:
            r_mult = -1.0
        elif "LOSS" in exit_type:
            r_mult = -1.0
        elif exit_type in ("BE", "BREAKEVEN", "SL_BE"):
            r_mult = 0.0
        elif "TP3" in exit_type:
            r_mult = 2.23
        elif "TP2" in exit_type:
            r_mult = 1.23
        elif "TP1" in exit_type or "TP" in exit_type:
            r_mult = 1.20
        elif pnl_pct is not None:
            r_mult = -1.0 if pnl_pct < -0.05 else (1.20 if pnl_pct > 0.05 else 0.0)
        else:
            r_mult = 0.0

    return {
        "symbol": raw_sym,
        "side": side,
        "entry": float(t.get("entry") or t.get("entry_price") or 0.0),
        "exit_price": float(t.get("exit_price") or 0.0),
        "r_multiple": round(r_mult, 2),
        "exit_type": exit_type,
        "date": date_str,
        "closed_at": closed_at,
    }


def compute_stats(trades: list) -> dict:
    norm = [normalize_trade(t) for t in trades if isinstance(t, dict)]
    norm = [t for t in norm if t]
    total = len(norm)
    wins = [t for t in norm if t["r_multiple"] > 0.01]
    losses = [t for t in norm if t["r_multiple"] < -0.01]
    bes = [t for t in norm if -0.01 <= t["r_multiple"] <= 0.01]

    net_r = round(sum(t["r_multiple"] for t in norm), 2)
    gross_win = sum(t["r_multiple"] for t in wins)
    gross_loss = abs(sum(t["r_multiple"] for t in losses))
    win_rate = round((len(wins) / total * 100.0), 1) if total > 0 else 0.0
    decisive = len(wins) + len(losses)
    decisive_wr = round((len(wins) / decisive * 100.0), 1) if decisive > 0 else 0.0
    profit_factor = round(gross_win / gross_loss, 2) if gross_loss > 0 else (round(gross_win, 2) if gross_win > 0 else 0.0)
    best_r = max((t["r_multiple"] for t in norm), default=0.0)
    worst_r = min((t["r_multiple"] for t in norm), default=0.0)

    peak = 0.0
    cum = 0.0
    max_dd = 0.0
    for t in norm:
        cum += t["r_multiple"]
        if cum > peak:
            peak = cum
        dd = peak - cum
        if dd > max_dd:
            max_dd = dd

    return {
        "trades": norm,
        "total": total,
        "wins": len(wins),
        "losses": len(losses),
        "bes": len(bes),
        "net_r": net_r,
        "win_rate": win_rate,
        "decisive_wr": decisive_wr,
        "profit_factor": profit_factor,
        "best_r": round(best_r, 2),
        "worst_r": round(worst_r, 2),
        "max_dd_r": round(max_dd, 2),
    }


def visual_ratio_bar(wins: int, losses: int, bes: int, width: int = 10) -> str:
    total = wins + losses + bes
    if total == 0:
        return "⬜️" * width
    w_blocks = round(wins / total * width)
    l_blocks = round(losses / total * width)
    b_blocks = max(0, width - w_blocks - l_blocks)
    while w_blocks + l_blocks + b_blocks > width:
        if w_blocks >= l_blocks and w_blocks > 0:
            w_blocks -= 1
        elif l_blocks > 0:
            l_blocks -= 1
        else:
            b_blocks -= 1
    return ("🟩" * w_blocks) + ("🟥" * l_blocks) + ("⬜️" * b_blocks)


def fetch_live_price(sym: str) -> float:
    base = sym.lower().replace("_usdt", "").replace("usdt", "")
    try:
        r = SESSION.get(f"{XT_TICKER_URL}{base}_usdt", timeout=6)
        if r.status_code == 200:
            res = r.json().get("result")
            if isinstance(res, dict):
                for k in ("c", "p", "last", "price"):
                    if res.get(k) is not None and float(res[k]) > 0:
                        return float(res[k])
    except Exception:
        pass
    return 0.0


def split_message(text: str, limit: int = 3900) -> list:
    if len(text) <= limit:
        return [text]
    chunks, cur, cur_len = [], [], 0
    for line in text.split("\n"):
        if cur and cur_len + len(line) + 1 > limit:
            chunks.append("\n".join(cur))
            cur = [line]
            cur_len = len(line) + 1
        else:
            cur.append(line)
            cur_len += len(line) + 1
    if cur:
        chunks.append("\n".join(cur))
    return chunks


def send_telegram(text: str, pin: bool = False) -> bool:
    bot_token = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN") or BOT_TOKEN
    channel_id = os.getenv("CHANNEL_ID") or os.getenv("TELEGRAM_CHANNEL_ID") or CHANNEL_ID
    if not bot_token or not channel_id:
        print(f"[TG-LOCAL-SCOREBOARD] (pin={pin})")
        print(text)
        return False

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    chunks = split_message(text, 3900)
    first_msg_id = None
    all_ok = True

    for idx, chunk in enumerate(chunks):
        payload = {
            "chat_id": channel_id,
            "text": chunk,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        sent = False
        for attempt in range(1, 4):
            try:
                r = SESSION.post(url, json=payload, timeout=15)
                if r.status_code == 200:
                    data = r.json()
                    if data.get("ok"):
                        if idx == 0:
                            first_msg_id = data.get("result", {}).get("message_id")
                        sent = True
                        break
                if r.status_code == 429:
                    time.sleep(3)
                    continue
                if r.status_code == 400 and ("parse" in r.text.lower() or "entities" in r.text.lower()):
                    plain = dict(payload)
                    plain.pop("parse_mode", None)
                    plain["text"] = re.sub(r"<[^>]+>", "", chunk)
                    r_fb = SESSION.post(url, json=plain, timeout=15)
                    if r_fb.status_code == 200 and r_fb.json().get("ok"):
                        if idx == 0:
                            first_msg_id = r_fb.json().get("result", {}).get("message_id")
                        sent = True
                        break
                time.sleep(1.5 * attempt)
            except Exception:
                time.sleep(1.5 * attempt)
        if not sent:
            all_ok = False

    if pin and first_msg_id:
        try:
            SESSION.post(
                f"https://api.telegram.org/bot{bot_token}/pinChatMessage",
                json={"chat_id": channel_id, "message_id": first_msg_id, "disable_notification": True},
                timeout=10,
            )
        except Exception:
            pass
    return all_ok


def generate_daily_report(
    target_date: str = None,
    trades_override: list = None,
    active_override: dict = None,
    fetch_prices: bool = True,
) -> str:
    if not target_date:
        target_date = tehran_now().strftime("%Y-%m-%d")

    all_trades = trades_override if trades_override is not None else load_trade_history()
    daily_raw = []
    for t in all_trades:
        if not isinstance(t, dict):
            continue
        nt = normalize_trade(t)
        if nt and nt["date"] == target_date:
            daily_raw.append(nt)

    st = compute_stats(daily_raw)
    active_pos = active_override if active_override is not None else load_active_positions()
    r_emoji = "🟢" if st["net_r"] >= 0 else "🔴"
    bar = visual_ratio_bar(st["wins"], st["losses"], st["bes"])

    lines = [
        "📊 <b>گزارش شفاف عملکرد روزانه فیوچرز</b>",
        f"📅 تاریخ: <code>{target_date}</code> (به‌وقت تهران)",
        "━━━━━━━━━━━━━━━━━━━━━",
        f"🔹 <b>کل معاملات بسته‌شده امروز:</b> <code>{st['total']}</code>",
        f"✅ <b>موفق (TP):</b> <code>{st['wins']}</code>  |  ❌ <b>ناموفق (SL):</b> <code>{st['losses']}</code>  |  ⚪️ <b>سربه‌سر (Breakeven):</b> <code>{st['bes']}</code>",
        f"🎯 <b>نرخ موفقیت (Win Rate):</b> <code>{st['win_rate']:.1f}%</code>",
        f"📈 نوار عملکرد: {bar}",
        f"{r_emoji} <b>برآیند خالص امروز:</b> <code>{st['net_r']:+.2f}R</code> <i>(معادل {st['net_r']:+.2f}% رشد حساب با ریسک ۱٪)</i>",
        "━━━━━━━━━━━━━━━━━━━━━",
    ]

    if st["trades"]:
        lines.append("📋 <b>ریز معاملات بسته‌شده امروز:</b>")
        for t in st["trades"][:12]:
            side_tag = "🟢 LONG" if t["side"] == "LONG" else "🔴 SHORT"
            rv = t["r_multiple"]
            res_tag = f"✅ <code>+{rv:.2f}R</code>" if rv > 0 else (f"❌ <code>{rv:.2f}R</code>" if rv < 0 else "⚪️ <code>0.00R (BE)</code>")
            lines.append(f"◾ #{t['symbol']} ({side_tag}) ➔ {res_tag} | <code>{t['exit_type']}</code>")
        if len(st["trades"]) > 12:
            lines.append(f"<i>... و {len(st['trades']) - 12} معامله دیگر ثبت شده در آرشیو.</i>")
    else:
        lines.append("ℹ️ <i>امروز معامله بسته‌شده‌ای ثبت نشد (بازار در حال اسکن یا پوزیشن‌ها باز هستند).</i>")

    if active_pos:
        lines.append("")
        lines.append(f"📡 <b>پوزیشن‌های باز در حال انتقال به فردا ({len(active_pos)} مورد):</b>")
        for sym, p in list(active_pos.items())[:10]:
            coin = str(sym).replace("_usdt", "").upper()
            side = str(p.get("side") or p.get("direction") or "LONG").upper()
            icon = "🟢" if side == "LONG" else "🔴"
            ep = float(p.get("entry") or p.get("entry_price") or 0.0)
            sl = float(p.get("initial_sl") or p.get("sl") or p.get("sl_price") or 0.0)
            cp = fetch_live_price(sym) if fetch_prices else float(p.get("last_price") or 0.0)
            if cp > 0 and ep > 0 and abs(ep - sl) > 1e-12:
                fr = ((cp - ep) / abs(ep - sl)) if side == "LONG" else ((ep - cp) / abs(ep - sl))
                lines.append(f"• {icon} #{coin} ({side}) | ورود: <code>{fmt_price(ep)}</code> | فعلی: <code>{fmt_price(cp)}</code> (<code>{fr:+.2f}R</code>)")
            else:
                lines.append(f"• {icon} #{coin} ({side}) | ورود: <code>{fmt_price(ep)}</code>")

    lines.extend([
        "━━━━━━━━━━━━━━━━━━━━━",
        "🛡 <i>مدیریت سرمایه: ریسک ثابت ۱٪ (1R) | مارجین ایزوله | ثبت خودکار بدون حذف ضررها</i>",
        "🆔 @crypto_digest_ir",
    ])
    return "\n".join(lines)


def generate_weekly_report(
    end_date: str = None,
    trades_override: list = None,
) -> str:
    now_ir = tehran_now()
    if end_date:
        end_dt = datetime.strptime(end_date, "%Y-%m-%d").replace(tzinfo=TEHRAN_TZ)
    else:
        end_dt = now_ir
    start_str = (end_dt - timedelta(days=6)).strftime("%Y-%m-%d")
    end_str = end_dt.strftime("%Y-%m-%d")

    all_trades = trades_override if trades_override is not None else load_trade_history()
    weekly_raw = []
    for t in all_trades:
        if not isinstance(t, dict):
            continue
        nt = normalize_trade(t)
        if nt and start_str <= nt["date"] <= end_str:
            weekly_raw.append(nt)

    st = compute_stats(weekly_raw)
    r_emoji = "🟢" if st["net_r"] >= 0 else "🔴"
    bar = visual_ratio_bar(st["wins"], st["losses"], st["bes"])

    lines = [
        "🏆 <b>کارنامه جامع هفتگی پوزیشن‌های فیوچرز</b> 📌",
        f"📅 بازه: <code>{start_str}</code> تا <code>{end_str}</code> (۷ روز اخیر)",
        "━━━━━━━━━━━━━━━━━━━━━",
        f"📊 <b>کل معاملات بسته‌شده هفته:</b> <code>{st['total']}</code>",
        f"✅ <b>موفق (TP):</b> <code>{st['wins']}</code>  |  ❌ <b>ناموفق (SL):</b> <code>{st['losses']}</code>  |  ⚪️ <b>سربه‌سر (Breakeven):</b> <code>{st['bes']}</code>",
        f"🎯 <b>وین‌ریت هفتگی:</b> <code>{st['win_rate']:.1f}%</code>",
        f"📈 نوار دقت هفته: {bar}",
        f"⚖️ <b>ضریب سود (Profit Factor):</b> <code>{st['profit_factor']:.2f}</code>",
        f"💎 <b>بهترین معامله:</b> <code>{st['best_r']:+.2f}R</code>  |  ⚠️ <b>بدترین:</b> <code>{st['worst_r']:+.2f}R</code>",
        f"📉 <b>حداکثر افت سرمایه (Max DD):</b> <code>-{st['max_dd_r']:.2f}R</code>",
        "━━━━━━━━━━━━━━━━━━━━━",
        f"{r_emoji} <b>برآیند خالص هفته:</b> <code>{st['net_r']:+.2f}R</code>",
        f"💰 <b>تغییر بالانس کل (با ریسک ۱٪ در هر پوزیشن):</b> <code>{st['net_r']:+.2f}%</code>",
        "━━━━━━━━━━━━━━━━━━━━━",
    ]

    if st["trades"]:
        by_day = {}
        for t in st["trades"]:
            by_day.setdefault(t["date"], []).append(t["r_multiple"])
        lines.append("🗓 <b>تفکیک روزانه هفته:</b>")
        for d in sorted(by_day.keys()):
            day_r = sum(by_day[d])
            d_icon = "🟢" if day_r >= 0 else "🔴"
            lines.append(f"• <code>{d}</code>: {len(by_day[d])} معامله ➔ {d_icon} <code>{day_r:+.2f}R</code>")
    else:
        lines.append("ℹ️ <i>در ۷ روز اخیر معامله بسته‌شده‌ای در تاریخچه ثبت نشده است.</i>")

    lines.extend([
        "━━━━━━━━━━━━━━━━━━━━━",
        "⚖️ <i>تمامی بردها و باخت‌ها به صورت تمام‌خودکار و بدون هیچ‌گونه سانسور ثبت و محاسبه می‌شوند.</i>",
        "🆔 @crypto_digest_ir",
    ])
    return "\n".join(lines)


def main():
    if "--weekly" in sys.argv:
        mode = "weekly"
    elif "--daily" in sys.argv:
        mode = "daily"
    else:
        mode = "weekly" if tehran_now().weekday() == 4 else "daily"

    if mode == "daily":
        msg = generate_daily_report()
        send_telegram(msg, pin=False)
        print("[+] Daily Scoreboard completed.")
    else:
        msg = generate_weekly_report()
        send_telegram(msg, pin=True)
        print("[+] Weekly Scorecard completed (pinned).")


if __name__ == "__main__":
    main()
