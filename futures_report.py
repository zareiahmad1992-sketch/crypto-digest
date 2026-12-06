#!/usr/bin/env python3
"""
گزارش عملکرد موتور فیوچرز از روی data/trade_history.json

  python futures_report.py --period day  --send     # کارنامه امروز (به وقت تهران)
  python futures_report.py --period week --send     # ۷ روز اخیر
  python futures_report.py --period all  --print    # کل تاریخچه + تحلیل یادگیری
"""

import os
import sys
import json
import time
import argparse
import html
from collections import defaultdict
from datetime import datetime, timezone, timedelta

import futures_alerts as fa

TEHRAN = timezone(timedelta(hours=3, minutes=30))
WIN_T, LOSS_T = 0.1, -0.1
MIN_SAMPLE = 30
INCLUDE_MIGRATED = True


def load(period: str, now_ms: int = None) -> list:
    h = [t for t in fa.load_history() if "r_net" in t and "close_ms" in t]
    if not INCLUDE_MIGRATED:
        h = [t for t in h if not str(t.get("id", "")).startswith("L")]
    now_ms = now_ms or fa.now_ms()
    if period == "day":
        start = fa.tehran_day_start_ms()
    elif period == "week":
        start = now_ms - 7 * 86400_000
    else:
        start = 0
    return [t for t in h if t.get("close_ms", 0) >= start]


def stats(trades: list) -> dict:
    n = len(trades)
    rs = [t["r_net"] for t in trades]
    wins = [r for r in rs if r > WIN_T]
    losses = [r for r in rs if r < LOSS_T]
    flats = n - len(wins) - len(losses)
    gp, gl = sum(r for r in rs if r > 0), -sum(r for r in rs if r < 0)
    eq, peak, mdd = 0.0, 0.0, 0.0
    for t in sorted(trades, key=lambda x: x["close_ms"]):
        eq += t["r_net"]
        peak = max(peak, eq)
        mdd = max(mdd, peak - eq)
    return {
        "n": n, "wins": len(wins), "losses": len(losses), "flats": flats,
        "win_rate": 100.0 * len(wins) / n if n else 0.0,
        "total_r": sum(rs), "total_usd": sum(t.get("pnl_usd", 0.0) for t in trades),
        "expectancy": sum(rs) / n if n else 0.0,
        "avg_win": sum(wins) / len(wins) if wins else 0.0,
        "avg_loss": sum(losses) / len(losses) if losses else 0.0,
        "pf": gp / gl if gl > 0 else (float("inf") if gp > 0 else 0.0),
        "max_dd": mdd,
        "best": max(trades, key=lambda t: t["r_net"]) if trades else None,
        "worst": min(trades, key=lambda t: t["r_net"]) if trades else None,
        "avg_hold_h": sum(t.get("hold_min", 0) for t in trades) / n / 60.0 if n else 0.0,
    }


def group_stats(trades, keyfn):
    g = defaultdict(list)
    for t in trades:
        k = keyfn(t)
        if k is not None:
            g[k].append(t)
    return {k: stats(v) for k, v in g.items()}


def bucket(v, edges, labels):
    for e, l in zip(edges, labels):
        if v < e:
            return l
    return labels[-1]


def insights(trades: list) -> list:
    """نکات یادگیری؛ فقط وقتی نمونه کافی است توصیه می‌کند."""
    out = []
    n = len(trades)
    if n < MIN_SAMPLE:
        out.append(f"نمونه هنوز کم است ({n} از {MIN_SAMPLE} معامله)؛ هیچ فیلتری را بر اساس این آمار تغییر ندهید.")
    if n == 0:
        return out
    losers = [t for t in trades if t["r_net"] < LOSS_T]
    if losers:
        near = [t for t in losers if t.get("mfe_r", 0) >= 0.8]
        if len(near) / len(losers) >= 0.4:
            out.append(f"{100 * len(near) // len(losers)}٪ از معاملات ضررده قبل از SL به +0.8R رسیده‌اند؛ "
                       "TP1 زودتر (مثلاً +1.0R) یا انتقال سریع‌تر SL را بررسی کنید.")
    wins = [t for t in trades if t["r_net"] > WIN_T]
    if wins:
        deep = [t for t in wins if t.get("mae_r", 0) <= -0.7]
        if len(deep) / len(wins) >= 0.4:
            out.append("بسیاری از معاملات سودده قبل از سود، نزدیک SL رفته‌اند؛ ورود روی پولبک (نه کندل مومنتوم) می‌تواند ریسک را کم کند.")
    if n >= MIN_SAMPLE:
        for name, fn in (("حجم", lambda t: t.get("features", {}).get("vol_ratio")),
                         ("RSI", lambda t: t.get("features", {}).get("rsi"))):
            vals = [(fn(t), t["r_net"]) for t in trades if fn(t) is not None]
            if len(vals) >= MIN_SAMPLE:
                vals.sort()
                half = len(vals) // 2
                lo = sum(r for _, r in vals[:half]) / half
                hi = sum(r for _, r in vals[half:]) / (len(vals) - half)
                if abs(hi - lo) > 0.3:
                    out.append(f"میانگین R در نیمه‌ی بالای {name} = {hi:+.2f} و نیمه‌ی پایین = {lo:+.2f}؛ "
                               f"آستانه‌ی فیلتر {name} را بازبینی کنید.")
        sides = group_stats(trades, lambda t: t["side"])
        if len(sides) == 2:
            a, b = sides.get("LONG"), sides.get("SHORT")
            if a and b and a["n"] >= 10 and b["n"] >= 10 and abs(a["expectancy"] - b["expectancy"]) > 0.4:
                out.append(f"تفاوت چشمگیر لانگ ({a['expectancy']:+.2f}R) و شورت ({b['expectancy']:+.2f}R) در هر معامله.")
        syms = group_stats(trades, lambda t: t["symbol"])
        bad = [s for s, v in syms.items() if v["n"] >= 5 and v["total_r"] <= -3.0]
        if bad:
            out.append("نمادهای مشکل‌دار (≥5 معامله و ≤ -3R): " + ", ".join(b.upper() for b in bad) + " — حذف از لیست را بررسی کنید.")
    return out or ["نکته‌ی خاصی دیده نشد."]


def fmt_stats_block(s: dict) -> list:
    pf = "∞" if s["pf"] == float("inf") else f"{s['pf']:.2f}"
    return [
        f"📌 معاملات: {s['n']} | ✅ {s['wins']} | 🛑 {s['losses']} | 🟡 سربه‌سر {s['flats']}",
        f"🎯 وین‌ریت: {s['win_rate']:.0f}% | امید ریاضی: {s['expectancy']:+.2f}R/معامله",
        f"💰 برآیند: <b>{s['total_r']:+.2f}R ({s['total_usd']:+.0f}$)</b> | PF: {pf}",
        f"📉 بیشینه افت: {s['max_dd']:.2f}R | میانگین سود/ضرر: {s['avg_win']:+.2f}R / {s['avg_loss']:+.2f}R",
        f"⌛ میانگین نگهداری: {s['avg_hold_h']:.1f} ساعت",
    ]


def build_report(period: str, trades: list, open_positions: dict = None) -> str:
    title = {"day": "کارنامه روزانه", "week": "کارنامه هفتگی", "all": "کارنامه کل دوره"}[period]
    now = datetime.now(TEHRAN).strftime("%Y-%m-%d %H:%M")
    lines = [f"📈 <b>{title} | موتور فیوچرز</b>", f"🕒 {now}", "━━━━━━━━━━━━━━━━━━"]
    if not trades:
        lines.append("در این بازه معامله‌ی بسته‌شده‌ای ثبت نشده است.")
    else:
        s = stats(trades)
        lines += fmt_stats_block(s)
        if s["best"]:
            lines.append(f"🏆 بهترین: {s['best']['symbol'].upper()} {s['best']['r_net']:+.2f}R | "
                         f"💀 بدترین: {s['worst']['symbol'].upper()} {s['worst']['r_net']:+.2f}R")
        ex = defaultdict(int)
        for t in trades:
            ex[t["exit_reason"]] += 1
        n = len(trades)
        tp1 = sum(1 for t in trades if any(l["name"] == "TP1" for l in t["legs"]))
        tp2 = sum(1 for t in trades if any(l["name"] == "TP2" for l in t["legs"]))
        tp3 = ex.get("TP3", 0)
        lines += ["", f"🎯 رسیدن به TP1: {100 * tp1 // n}% | TP2: {100 * tp2 // n}% | TP3: {100 * tp3 // n}%",
                  "🚪 نوع خروج: " + " | ".join(f"{k}:{v}" for k, v in sorted(ex.items(), key=lambda x: -x[1]))]
        sides = group_stats(trades, lambda t: t["side"])
        for sd, v in sides.items():
            lines.append(f"  • {sd}: {v['n']} معامله | {v['total_r']:+.2f}R | WR {v['win_rate']:.0f}%")
        if period in ("week", "all"):
            days = group_stats(trades, lambda t: t["close_time"][:10])
            lines += ["", "📅 <b>جدول روزانه:</b>"]
            for d in sorted(days)[-14:]:
                v = days[d]
                lines.append(f"  {d[5:]}: {v['n']} معامله | {v['total_r']:+.2f}R")
            syms = group_stats(trades, lambda t: t["symbol"])
            ranked = sorted(syms.items(), key=lambda x: x[1]["total_r"])
            if len(ranked) >= 2:
                lines += ["", "🪙 بهترین: " + ", ".join(f"{k.upper()} {v['total_r']:+.1f}R" for k, v in ranked[-3:][::-1]),
                          "🪙 ضعیف‌ترین: " + ", ".join(f"{k.upper()} {v['total_r']:+.1f}R" for k, v in ranked[:3])]
        if period in ("week", "all"):
            lines += ["", "🧠 <b>یادگیری:</b>"] + [f"  • {html.escape(i, quote=False)}" for i in insights(trades)]
        if period == "all":
            vb = group_stats(trades, lambda t: bucket(t.get("features", {}).get("vol_ratio", 0), [1.5, 2.5], ["1.2-1.5×", "1.5-2.5×", ">2.5×"]))
            rb = group_stats(trades, lambda t: bucket(t.get("features", {}).get("rsi", 50), [40, 50, 60, 70], ["<40", "40-50", "50-60", "60-70", ">70"]))
            hb = group_stats(trades, lambda t: bucket(datetime.fromtimestamp(t["open_ms"] / 1000, TEHRAN).hour, [6, 12, 18], ["00-06", "06-12", "12-18", "18-24"]))
            for nm, g in (("حجم", vb), ("RSI", rb), ("ساعت ورود (تهران)", hb)):
                lines += ["", f"🔬 <b>بر اساس {nm}:</b>"]
                for k in sorted(g):
                    lines.append(f"  {k}: {g[k]['n']} معامله | میانگین {g[k]['expectancy']:+.2f}R | WR {g[k]['win_rate']:.0f}%")
    if open_positions:
        lines += ["", f"🔓 پوزیشن باز: {len(open_positions)} ({', '.join(s.upper() for s in open_positions)})"]
    lines += ["━━━━━━━━━━━━━━━━━━", "🆔 @crypto_digest_ir"]
    return "\n".join(lines)


def send_split(text: str, limit: int = 3900) -> bool:
    chunks, cur = [], ""
    for ln in text.split("\n"):
        if len(cur) + len(ln) + 1 > limit:
            chunks.append(cur)
            cur = ""
        cur += ln + "\n"
    if cur:
        chunks.append(cur)
    return all(fa.tg_send(c) for c in chunks)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--period", choices=["day", "week", "all"], default="day")
    ap.add_argument("--send", action="store_true")
    ap.add_argument("--print", dest="do_print", action="store_true")
    migrated = ap.add_mutually_exclusive_group()
    migrated.add_argument("--with-migrated", action="store_true", help="شامل پوزیشن‌های منتقل‌شده (حالت پیش‌فرض)")
    migrated.add_argument("--exclude-migrated", action="store_true", help="حذف پوزیشن‌های منتقل‌شده از موتور قدیمی")
    a = ap.parse_args()
    global INCLUDE_MIGRATED
    INCLUDE_MIGRATED = not a.exclude_migrated
    trades = load(a.period)
    text = build_report(a.period, trades, fa.load_positions())
    if a.do_print or not a.send:
        print(text)
    if a.send:
        ok = send_split(text)
        print("[+] report sent" if ok else "[!] report send failed")
        sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
