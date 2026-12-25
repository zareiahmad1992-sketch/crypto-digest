#!/usr/bin/env python3
"""Read-only Python port of Hilbert Transform Moving Average [MarkitTick].

Defaults mirror the supplied Pine v6 code: Fast 0.50, Slow 0.05, no smoothing,
ATR(14), stop 2 ATR, targets 1R/2R/3R. Only closed candles are evaluated.
No exchange order execution exists. Telegram delivery is separately gated off by default.
"""
from __future__ import annotations

import argparse
import html
import json
import math
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = "https://fapi.xt.com"
KLINE = f"{BASE}/future/market/v1/public/q/kline"
DEFAULT_TIMEFRAME = "1h"
INTERVAL_MS = {"5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}
CORE_SYMBOLS = [
    "btc_usdt", "eth_usdt", "bnb_usdt", "xrp_usdt", "sol_usdt",
    "ada_usdt", "doge_usdt", "trx_usdt", "link_usdt",
    "avax_usdt", "ltc_usdt", "bch_usdt", "dot_usdt", "uni_usdt",
    "aave_usdt", "etc_usdt", "xlm_usdt", "hbar_usdt", "atom_usdt",
    "near_usdt", "apt_usdt", "arb_usdt", "op_usdt", "inj_usdt",
    "sui_usdt", "fil_usdt", "icp_usdt", "render_usdt", "stx_usdt",
]
FAST_LIMIT, SLOW_LIMIT = 0.50, 0.05
ATR_LENGTH, STOP_ATR_MULTIPLIER = 14, 2.0
MAX_SIGNAL_AGE_INTERVALS = 1.5
USER_AGENT = "crypto-digest-htma-markittick/1.0"


def _get_json(url: str, params: dict | None = None, timeout: int = 15) -> dict:
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        data = json.loads(response.read().decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"XT returned non-object market data: {type(data).__name__}")
    code=data.get("returnCode")
    if code not in (0,"0",None):
        error=data.get("error") if isinstance(data.get("error"),dict) else {}
        message=str(" ".join(str(x) for x in (
            data.get("msg"), data.get("message"), data.get("msgInfo"),
            error.get("code"), error.get("msg")) if x) or "")[:120]
        raise ValueError(f"XT market-data error returnCode={code!r} message={message!r}")
    return data


SYMBOL_LIST = f"{BASE}/future/market/v3/public/symbol/list"
TICKER_LIST = f"{BASE}/future/market/v1/public/q/tickers"


def normalize_contract_symbol(value: str) -> str:
    return str(value or "").strip().lower().replace("_","").replace("-","").replace("/","")


def fetch_contract_symbols(fetch_json=_get_json) -> set[str]:
    """Return currently available XT USDT-M symbols, with a ticker-list fallback."""
    errors=[]
    for url in (SYMBOL_LIST,TICKER_LIST):
        try:
            payload=fetch_json(url)
            rows=payload.get("result")
            if isinstance(rows,dict):
                rows=next((rows.get(key) for key in ("symbols","list","data")
                           if isinstance(rows.get(key),list)),None)
            if not isinstance(rows,list):
                errors.append(f"{url.rsplit('/',1)[-1]}: result_type={type(rows).__name__}; keys={','.join(sorted(payload.keys()))[:100]}")
                continue
            symbols=set()
            for row in rows:
                if not isinstance(row,dict):
                    continue
                symbol=normalize_contract_symbol(row.get("symbol") or row.get("s") or row.get("pair"))
                if symbol:
                    symbols.add(symbol)
            if symbols:
                return symbols
            errors.append(f"{url.rsplit('/',1)[-1]}: no usable symbols in result[]")
        except Exception as exc:
            errors.append(f"{url.rsplit('/',1)[-1]}: {type(exc).__name__}: {str(exc)[:100]}")
    raise ValueError("XT contract preflight failed: "+" | ".join(errors))


def _timestamp_ms(value) -> int:
    n = int(value)
    if n >= 1_000_000_000_000:
        return n
    if n >= 1_000_000_000:
        return n * 1000
    raise ValueError(f"Unrecognized XT candle timestamp: {value!r}")


def parse_candles(payload: dict, symbol: str) -> list[dict]:
    rows = payload.get("result")
    if not isinstance(rows,list):
        keys=",".join(sorted(str(k) for k in payload.keys()))[:160]
        raise ValueError(f"XT candle result must be a list; result_type={type(rows).__name__}; keys={keys}")
    by_time = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        if str(row.get("s") or symbol).lower() != symbol.lower():
            raise ValueError("XT candle symbol mismatch")
        c = {"timestamp_ms": _timestamp_ms(row["t"]), "open": float(row["o"]),
             "high": float(row["h"]), "low": float(row["l"]), "close": float(row["c"]),
             "volume": float(row.get("a") or row.get("v") or 0.0)}
        if not all(math.isfinite(c[k]) for k in ("open", "high", "low", "close", "volume")):
            raise ValueError(f"Non-finite OHLCV value for {symbol}")
        if c["volume"] < 0 or c["low"] <= 0 or c["high"] < max(c["open"], c["close"]) or c["low"] > min(c["open"], c["close"]):
            raise ValueError(f"Invalid OHLCV candle for {symbol}")
        by_time[c["timestamp_ms"]] = c
    return [by_time[t] for t in sorted(by_time)]


def fetch_candles(symbol: str, timeframe: str = DEFAULT_TIMEFRAME, limit: int = 300,
                  fetch_json=_get_json) -> list[dict]:
    if timeframe not in INTERVAL_MS:
        raise ValueError(f"Unsupported timeframe: {timeframe}")
    payload = fetch_json(KLINE, {"symbol": symbol, "interval": timeframe, "limit": max(150, min(int(limit), 1500))})
    return parse_candles(payload, symbol)


def closed_candles(candles: list[dict], timeframe: str, now_ms: int | None = None) -> list[dict]:
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    step = INTERVAL_MS[timeframe]
    return [c for c in candles if int(c["timestamp_ms"]) + step <= now_ms]


def validate_candles(candles: list[dict], timeframe: str, now_ms: int | None = None) -> tuple[bool, str]:
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    step = INTERVAL_MS[timeframe]
    if len(candles) < 102:
        return False, "insufficient_history"
    ts = [int(c["timestamp_ms"]) for c in candles]
    if ts != sorted(set(ts)):
        return False, "duplicate_or_unordered_candles"
    if ts[-1] + step > now_ms:
        return False, "unclosed_latest_candle"
    if now_ms - (ts[-1] + step) > 2 * step:
        return False, "stale_latest_candle"
    # Validate every candle, not only the newest pair: an internal gap or
    # non-finite OHLCV value can invalidate indicator and position replay.
    for i, candle in enumerate(candles):
        values = [float(candle.get(k, 0.0)) for k in ("open", "high", "low", "close", "volume")]
        if not all(math.isfinite(value) for value in values):
            return False, f"non_finite_ohlcv_at_{i}"
        if values[4] < 0 or values[2] <= 0 or values[1] < max(values[0], values[3]) or values[2] > min(values[0], values[3]):
            return False, f"invalid_ohlcv_at_{i}"
    for previous, current in zip(ts, ts[1:]):
        if current - previous > 1.5 * step:
            return False, "candle_gap"
    return True, "ok"


def _lag(values: list[float], i: int, n: int, default: float = 0.0) -> float:
    return float(values[i - n]) if i - n >= 0 else default


def _wilder_atr(candles: list[dict], period: int = ATR_LENGTH) -> list[float | None]:
    tr = []
    for i, c in enumerate(candles):
        pc = candles[i - 1]["close"] if i else c["close"]
        tr.append(max(c["high"] - c["low"], abs(c["high"] - pc), abs(c["low"] - pc)))
    out = [None] * len(candles)
    if len(tr) < period:
        return out
    value = sum(tr[:period]) / period
    out[period - 1] = value
    for i in range(period, len(tr)):
        value = (value * (period - 1) + tr[i]) / period
        out[i] = value
    return out


def calculate(candles: list[dict], fast_limit: float = FAST_LIMIT, slow_limit: float = SLOW_LIMIT,
              atr_length: int = ATR_LENGTH, stop_atr_multiplier: float = STOP_ATR_MULTIPLIER) -> dict:
    """Port Pine f_engine and confirmed-bar cross logic using no future bars."""
    if not (0.1 <= fast_limit <= 0.9 and 0.01 <= slow_limit <= 0.1 and slow_limit <= fast_limit):
        raise ValueError("Invalid HTMA fast/slow settings")
    if atr_length < 1 or stop_atr_multiplier <= 0 or len(candles) < 102:
        raise ValueError("Invalid settings or fewer than 102 candles")
    rows = sorted(candles, key=lambda x: int(x["timestamp_ms"]))
    px = [(float(c["high"]) + float(c["low"])) / 2 for c in rows]
    sm = [(4 * px[i] + 3 * _lag(px, i, 1) + 2 * _lag(px, i, 2) + _lag(px, i, 3)) / 10
          for i in range(len(px))]
    dt, q1s, i1s, i2s, q2s, res, ims, phases, periods, mas, fas = ([] for _ in range(11))
    for i, price in enumerate(px):
        cf = 0.075 * _lag(periods, i, 1) + 0.54
        d = (0.0962 * sm[i] + 0.5769 * _lag(sm, i, 2) - 0.5769 * _lag(sm, i, 4)
             - 0.0962 * _lag(sm, i, 6)) * cf
        dt.append(d)
        q1 = (0.0962 * d + 0.5769 * _lag(dt, i, 2) - 0.5769 * _lag(dt, i, 4)
              - 0.0962 * _lag(dt, i, 6)) * cf
        i1 = _lag(dt, i, 3)
        q1s.append(q1)
        i1s.append(i1)
        ji = (0.0962 * i1 + 0.5769 * _lag(i1s, i, 2) - 0.5769 * _lag(i1s, i, 4)
              - 0.0962 * _lag(i1s, i, 6)) * cf
        jq = (0.0962 * q1 + 0.5769 * _lag(q1s, i, 2) - 0.5769 * _lag(q1s, i, 4)
              - 0.0962 * _lag(q1s, i, 6)) * cf
        prev_i2, prev_q2 = _lag(i2s, i, 1), _lag(q2s, i, 1)
        i2, q2 = 0.2 * (i1 - jq) + 0.8 * prev_i2, 0.2 * (q1 + ji) + 0.8 * prev_q2
        i2s.append(i2)
        q2s.append(q2)
        re0, im0 = i2 * prev_i2 + q2 * prev_q2, i2 * prev_q2 - q2 * prev_i2
        re, im = 0.2 * re0 + 0.8 * _lag(res, i, 1), 0.2 * im0 + 0.8 * _lag(ims, i, 1)
        res.append(re)
        ims.append(im)
        prev_period = _lag(periods, i, 1)
        raw = 360 / math.degrees(math.atan(im / re)) if im != 0 and re != 0 else prev_period
        clamped = max(min(raw, 1.5 * prev_period), 0.67 * prev_period)
        periods.append(0.2 * max(min(clamped, 50.0), 6.0) + 0.8 * prev_period)
        phase = math.degrees(math.atan(q1 / i1)) if i1 != 0 else _lag(phases, i, 1)
        phases.append(phase)
        delta_phase = max(_lag(phases, i, 1) - phase, 1.0)
        alpha = max(fast_limit / delta_phase, slow_limit)
        prev_ma = _lag(mas, i, 1, price)
        prev_fa = _lag(fas, i, 1, price)
        ma = alpha * price + (1 - alpha) * prev_ma
        fa = 0.5 * alpha * ma + (1 - 0.5 * alpha) * prev_fa
        mas.append(ma)
        fas.append(fa)

    atrs = _wilder_atr(rows, atr_length)
    signals = []
    for i in range(1, len(rows)):
        if i < 50 or atrs[i] is None:
            continue
        direction = "LONG" if mas[i - 1] <= fas[i - 1] and mas[i] > fas[i] else (
            "SHORT" if mas[i - 1] >= fas[i - 1] and mas[i] < fas[i] else None)
        if not direction:
            continue
        entry = float(rows[i]["close"])
        risk = float(atrs[i]) * stop_atr_multiplier
        sign = 1 if direction == "LONG" else -1
        signals.append({
            "direction": direction, "timestamp_ms": int(rows[i]["timestamp_ms"]),
            "entry": entry, "atr": float(atrs[i]), "risk_distance": risk,
            "sl": entry - sign * risk, "tp1": entry + sign * risk,
            "tp2": entry + sign * risk * 2, "tp3": entry + sign * risk * 3,
            "mama": mas[i], "fama": fas[i],
        })
    latest = signals[-1] if signals and signals[-1]["timestamp_ms"] == int(rows[-1]["timestamp_ms"]) else None
    return {"trend": "bullish" if mas[-1] > fas[-1] else "bearish" if mas[-1] < fas[-1] else "neutral",
            "latest_signal": latest, "signals": signals, "atr": atrs[-1],
            "last_bar_timestamp_ms": int(rows[-1]["timestamp_ms"]),
            "parameters": {"fast_limit": fast_limit, "slow_limit": slow_limit,
                           "atr_length": atr_length, "stop_atr_multiplier": stop_atr_multiplier,
                           "targets_r": [1, 2, 3]}}


def _fmt_price(value: float) -> str:
    return f"{float(value):,.10f}".rstrip("0").rstrip(".")


def format_signal(symbol: str, timeframe: str, signal: dict, equity_usd: float = 200.0,
                  risk_fraction: float = 0.01, leverage: int = 10, now_ms: int | None = None) -> str:
    """Follow the existing Persian entry-card layout; no unsupported partial-size claims."""
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    long = signal["direction"] == "LONG"
    head = "🟢 سیگنال خرید (لانگ)" if long else "🔴 سیگنال فروش (شورت)"
    risk_usd = max(0.0, equity_usd * risk_fraction)
    stop_pct = abs(signal["entry"] - signal["sl"]) / signal["entry"] * 100
    close_ms = int(signal["timestamp_ms"]) + INTERVAL_MS[timeframe]
    age_min = max(0.0, (now_ms - close_ms) / 60_000)
    trade_id = f"{symbol}:{timeframe}:{signal['timestamp_ms']}"
    qty = risk_usd / signal["risk_distance"] if signal["risk_distance"] > 0 else 0
    margin = qty * signal["entry"] / max(1, leverage)
    return "\n".join([
        f"⚡️ <b>{head} — HTMA [MarkitTick]</b>",
        f"🪙 <b>{html.escape(symbol.upper().replace('_', '/'))}</b>   🏷 <code>{html.escape(trade_id)}</code>",
        "━━━━━━━━━━━━━━━━━━",
        f"⏱ تایم‌فریم: <b>{timeframe}</b> | کندل تأیید: <code>{datetime.fromtimestamp(close_ms / 1000, timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}</code>",
        f"📍 ورود مرجع: <code>{_fmt_price(signal['entry'])}</code>",
        f"🛑 حد ضرر: <code>{_fmt_price(signal['sl'])}</code>  (ATR{ATR_LENGTH} × {signal['risk_distance'] / signal['atr']:.1f})",
        "", "🎯 <b>اهداف سود</b>",
        f"1️⃣ <code>{_fmt_price(signal['tp1'])}</code>  ← +1R",
        f"2️⃣ <code>{_fmt_price(signal['tp2'])}</code>  ← +2R",
        f"3️⃣ <code>{_fmt_price(signal['tp3'])}</code>  ← +3R",
        "", "📐 <b>مدیریت سرمایه (برآوردی)</b>",
        f"ریسک مبنا: {risk_usd:.2f} USD ({risk_fraction * 100:.1f}% از Equity {equity_usd:.2f} USD) | Cross {leverage}x | مارجین تخمینی {margin:.2f} USD",
        f"فاصله حد ضرر: {stop_pct:.2f}% | سن سیگنال: {age_min:.1f} دقیقه",
        "🧠 تریگر: تقاطع تأییدشده HTMA و HTMA Signal روی کندل بسته‌شده.",
        "⚠️ فقط هشدار تحلیلی است؛ ربات سفارش ثبت نمی‌کند. نتیجه OOS یک‌ساعته هنوز به معیار پذیرش PF≥1.20 نرسیده است.",
        "━━━━━━━━━━━━━━━━━━",
        "🔔 اهداف و حد ضرر در این نسخه فقط در کارت ورود نمایش داده می‌شوند؛ پیام وضعیت معامله هنوز فعال نیست.",
        "🆔 @crypto_digest_ir",
    ])


def _telegram_send(token: str, chat_id: str, message: str, reply_to_message_id: int | None = None) -> dict:
    payload = {"chat_id": chat_id, "text": message, "parse_mode": "HTML",
               "disable_web_page_preview": True}
    if reply_to_message_id is not None:
        payload["reply_parameters"] = {"message_id": int(reply_to_message_id),
                                       "allow_sending_without_reply": True}
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=body,
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=20) as response:
        result = json.loads(response.read().decode("utf-8"))
    if result.get("ok") is not True:
        raise RuntimeError("Telegram sendMessage was rejected")
    return result


def deliver_telegram(report: dict, state_path: str = "data/htma_telegram_state.json",
                     send=_telegram_send, now_ms: int | None = None) -> dict:
    """Fail-closed sender: disabled by default, fresh latest-candle crosses only, deduped."""
    if os.getenv("HTMA_TELEGRAM_SEND_ENABLED", "0").strip().lower() not in {"1", "true", "yes", "on"}:
        return {"sent": 0, "suppressed": True, "reason": "HTMA_TELEGRAM_SEND_ENABLED is off"}
    token, chat_id = os.getenv("BOT_TOKEN", "").strip(), os.getenv("CHANNEL_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("Telegram delivery requires BOT_TOKEN and CHANNEL_ID")
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    path = Path(state_path)
    if path.exists():
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(state, dict):
                raise ValueError("state root must be an object")
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            raise RuntimeError(f"HTMA state corrupt; refusing to reset deduplication: {exc}") from exc
    else:
        state = {}
    sent = 0
    for item in report.get("results", []):
        signal = item.get("latest_signal")
        if not signal:
            continue
        symbol, stamp = str(item["symbol"]).lower(), int(signal["timestamp_ms"])
        previous = int(state.get(symbol, {}).get("last_signal_ts", 0) or 0)
        if stamp <= previous:
            continue
        age = now_ms - (stamp + INTERVAL_MS[report["timeframe"]])
        if age < 0 or age > INTERVAL_MS[report["timeframe"]] * MAX_SIGNAL_AGE_INTERVALS:
            state[symbol] = {"last_signal_ts": stamp, "status": "stale_baselined"}
            continue
        message = format_signal(symbol, report["timeframe"], signal,
                                equity_usd=float(os.getenv("ACCOUNT_EQUITY_USD", "200")),
                                leverage=int(os.getenv("TARGET_LEVERAGE", "10")), now_ms=now_ms)
        response = send(token, chat_id, message)
        state[symbol] = {"last_signal_ts": stamp,
                         "telegram_message_id": response.get("result", {}).get("message_id"),
                         "delivered_at_ms": now_ms}
        sent += 1
    if state:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)
    return {"sent": sent, "suppressed": False}


def scan(limit: int = 30, timeframe: str = DEFAULT_TIMEFRAME,
         output: str = "artifacts/htma_markittick.json", fetcher=fetch_candles,
         now_ms: int | None = None) -> dict:
    if timeframe not in INTERVAL_MS:
        raise ValueError(f"Unsupported timeframe: {timeframe}")
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    selected = CORE_SYMBOLS[:max(1, min(int(limit), len(CORE_SYMBOLS)))]
    results, errors = [], []
    for symbol in selected:
        try:
            candles = closed_candles(fetcher(symbol, timeframe, 300), timeframe, now_ms)
            valid, reason = validate_candles(candles, timeframe, now_ms)
            if not valid:
                raise ValueError(reason)
            calc = calculate(candles)
            results.append({"symbol": symbol, "timeframe": timeframe, "closed_candles": len(candles), **calc})
        except Exception as exc:
            errors.append({"symbol": symbol, "error": f"{type(exc).__name__}: {str(exc)[:160]}"})
    report = {"generated_at": datetime.now(timezone.utc).isoformat(), "mode": "read_only_no_orders",
              "indicator": "Hilbert Transform Moving Average [MarkitTick]",
              "universe": selected, "timeframe": timeframe, "results": results, "errors": errors}
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--timeframe", choices=sorted(INTERVAL_MS), default=DEFAULT_TIMEFRAME)
    parser.add_argument("--output", default="artifacts/htma_markittick.json")
    parser.add_argument("--telegram", action="store_true", help="Sender still requires HTMA_TELEGRAM_SEND_ENABLED=1.")
    args = parser.parse_args()
    report = scan(args.limit, args.timeframe, args.output)
    count = sum(bool(x.get("latest_signal")) for x in report["results"])
    print(f"HTMA: {len(report['results'])}/{len(report['universe'])} markets; {count} latest-candle signals; {len(report['errors'])} errors.")
    for item in report["results"]:
        if item.get("latest_signal"):
            print(format_signal(item["symbol"], args.timeframe, item["latest_signal"],
                                equity_usd=float(os.getenv("ACCOUNT_EQUITY_USD", "200"))))
    if args.telegram:
        print(json.dumps(deliver_telegram(report), ensure_ascii=False))
    if not report["results"]:
        raise SystemExit("No successful XT scans; refusing an empty report.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
