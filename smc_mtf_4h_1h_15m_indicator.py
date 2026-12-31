#!/usr/bin/env python3
"""Live SMC indicator scanner: closed-candle 4H structure, 1H alignment, 15M trigger."""
from __future__ import annotations
import hashlib, html, json, os, time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "https://fapi.xt.com"
UNIVERSE_FILE = Path("data/smc_mtf_indicator_universe.json")
UNIVERSE_SIZE = 50
STATE_FILE = Path("data/smc_mtf_indicator_state.json")
REPORT_FILE = Path("artifacts/smc_mtf_indicator_latest.json")
LIMIT = 240
EXCLUDED = {"usdc","usdt","dai","tusd","usde","fdusd","busd","eur","xaut","paxg"}
NON_CRYPTO_BASES = {"ant","xau","xag","nvda","googlx","googl","tsla","aapl","msft","amzn","meta","mstr","coin","brkb","spy","usoil","xpt","xpd","dxy"}
NON_CRYPTO_MARKERS = ("stock","equity","shares","share token","tokenized stock","gold","silver","crude oil",
                      "natural gas","anthropic","nvidia","alphabet","google","tesla","apple","microsoft",
                      "amazon","meta platforms","coinbase","berkshire","nasdaq","dow jones","pbc"," etf","rwa")

def get_json(path, params=None):
    url = BASE + path
    if params:
        url += "?" + urlencode(params)
    req = Request(url, headers={"Accept":"application/json","User-Agent":"crypto-digest-smc-mtf/1"})
    with urlopen(req, timeout=25) as response:
        data = json.loads(response.read().decode())
    if isinstance(data, dict) and data.get("returnCode") not in (0, "0", None):
        raise RuntimeError(f"XT API error: {str(data)[:240]}")
    return data.get("result") if isinstance(data, dict) else data

def is_crypto_contract(symbol, metadata):
    """Accept only active USDT-margined perpetuals with crypto-like metadata."""
    if not isinstance(metadata, dict):
        return False
    base = symbol.lower().split("_", 1)[0]
    if base in EXCLUDED or base in NON_CRYPTO_BASES:
        return False
    if str(metadata.get("symbol", "")).lower() != symbol.lower():
        return False
    if str(metadata.get("quoteCoin", "")).lower() != "usdt":
        return False
    if str(metadata.get("contractType", "")).lower() != "perpetual":
        return False
    if str(metadata.get("tradeSwitch", "")).lower() not in {"true", "1"}:
        return False
    searchable = " ".join(str(metadata.get(k, "")) for k in
                          ("baseCoin", "enName", "enDesc", "enRemark", "cnName", "cnDesc", "cnRemark"))
    searchable += " " + " ".join(str(x) for x in metadata.get("labels", []) or [])
    searchable += " " + " ".join(str(x) for x in metadata.get("plates", []) or [])
    searchable = searchable.lower()
    return not any(marker in searchable for marker in NON_CRYPTO_MARKERS)


def select_universe():
    rows = get_json("/future/market/v1/public/q/agg-tickers")
    if not isinstance(rows, list):
        raise RuntimeError(f"XT agg-tickers returned {type(rows).__name__}, expected list")
    eligible = []
    for row in rows:
        try:
            symbol = str(row.get("s", "")).lower()
            if not symbol.endswith("_usdt"):
                continue
            turnover = float(row.get("v") or 0)
            last = float(row.get("c") or 0)
            high, low = float(row.get("h") or 0), float(row.get("l") or 0)
            bid, ask = float(row.get("bp") or 0), float(row.get("ap") or 0)
            if turnover <= 0 or last <= 0 or high <= 0 or low <= 0 or bid <= 0 or ask <= 0:
                continue
            spread = (ask-bid)/((ask+bid)/2)
            day_range = (high-low)/last
            if spread > 0.003 or day_range > 0.35:
                continue
            eligible.append({"symbol":symbol,"turnover_24h":turnover,
                             "spread_pct":spread*100,"range_24h_pct":day_range*100})
        except (TypeError, ValueError):
            continue
    eligible.sort(key=lambda x:x["turnover_24h"], reverse=True)

    # Check each candidate against XT's single-contract metadata endpoint.
    # Only active USDT perpetual crypto contracts with enough closed history can enter the universe.
    chosen = []
    history_rejected = []
    metadata_rejected = []
    for item in eligible:
        symbol = item["symbol"]
        base = symbol.split("_", 1)[0]
        if base in EXCLUDED or base in NON_CRYPTO_BASES:
            metadata_rejected.append(symbol)
            continue
        try:
            metadata = get_json("/future/market/v1/public/symbol/detail", {"symbol":symbol})
            if isinstance(metadata, list):
                metadata = metadata[0] if metadata else None
            if not is_crypto_contract(symbol, metadata):
                metadata_rejected.append(symbol)
                continue
            item["asset_name"] = str(metadata.get("enName") or metadata.get("baseCoin") or symbol)
            counts = {interval:len(candles(symbol, interval, limit=LIMIT)) for interval in ("4h","1h","15m")}
            if min(counts.values()) < 40:
                history_rejected.append(symbol)
                continue
        except Exception:
            history_rejected.append(symbol)
            continue
        item["history_bars"] = counts
        chosen.append(item)
        if len(chosen) == UNIVERSE_SIZE:
            break

    if len(chosen) < UNIVERSE_SIZE:
        raise RuntimeError(f"Only {len(chosen)} of {UNIVERSE_SIZE} requested crypto USDT perpetuals passed liquidity, stability and 40-closed-bar history checks; refusing to fill with non-crypto or invalid symbols")
    return {"version":3,"selected_at_ms":int(time.time()*1000),
            "selection_method":"XT USDT-M active crypto perpetuals only; top 50 by 24h turnover after metadata verification, spread <=0.30%, 24h range <=35%, >=40 closed candles on 4h/1h/15m",
            "metadata_rejected":metadata_rejected,"history_rejected":history_rejected,"symbols":chosen}

def load_universe():
    if UNIVERSE_FILE.exists():
        data=json.loads(UNIVERSE_FILE.read_text())
        if data.get("version") == 3 and len(data.get("symbols",[])) == UNIVERSE_SIZE:
            return data
    data=select_universe()
    UNIVERSE_FILE.parent.mkdir(parents=True,exist_ok=True)
    UNIVERSE_FILE.write_text(json.dumps(data,indent=2))
    return data

def candles(symbol, interval, limit=LIMIT):
    rows=get_json("/future/market/v1/public/q/kline",{"symbol":symbol,"interval":interval,"limit":limit})
    if not isinstance(rows,list):
        raise RuntimeError(f"Invalid {interval} candle response")
    durations={"15m":900000,"1h":3600000,"4h":14400000}
    step=durations[interval]; now=int(time.time()*1000); out={}
    for x in rows:
        try:
            t=int(x["t"]); t=t*1000 if t<10**11 else t
            bar={"t":t,"o":float(x["o"]),"h":float(x["h"]),"l":float(x["l"]),
                 "c":float(x["c"]),"v":float(x.get("a") or x.get("v") or 0)}
            if bar["l"]>0 and bar["h"]>=bar["l"] and bar["l"]<=min(bar["o"],bar["c"])<=max(bar["o"],bar["c"])<=bar["h"] and t+step<=now:
                out[t]=bar
        except (KeyError,TypeError,ValueError):
            continue
    return [out[t] for t in sorted(out)]

def ema(values,n):
    if len(values)<n: return []
    value=sum(values[:n])/n; out=[None]*(n-1)+[value]; k=2/(n+1)
    for x in values[n:]:
        value += k*(x-value); out.append(value)
    return out

def atr(bars,n=14):
    if len(bars)<n+1:return None
    trs=[]
    for i,b in enumerate(bars):
        prev=bars[i-1]["c"] if i else b["c"]
        trs.append(max(b["h"]-b["l"],abs(b["h"]-prev),abs(b["l"]-prev)))
    value=sum(trs[:n])/n
    for x in trs[n:]:value=(value*(n-1)+x)/n
    return value

def pivots(bars,lookup=1):
    highs=[];lows=[]
    for i in range(lookup,len(bars)-lookup):
        w=bars[i-lookup:i+lookup+1]
        if bars[i]["h"]==max(x["h"] for x in w):highs.append(bars[i]["h"])
        if bars[i]["l"]==min(x["l"] for x in w):lows.append(bars[i]["l"])
    return (highs[-1] if highs else None,lows[-1] if lows else None)

def setup(bars):
    if len(bars)<40:return None
    cur,prev=bars[-1],bars[-2]
    bull_ob=bars[-2]["c"]>bars[-2]["o"] and bars[-3]["c"]<bars[-3]["o"] and bars[-2]["c"]>bars[-3]["h"]
    bear_ob=bars[-2]["c"]<bars[-2]["o"] and bars[-3]["c"]>bars[-3]["o"] and bars[-2]["c"]<bars[-3]["l"]
    ob=None
    if bull_ob:ob={"side":"LONG","low":min(bars[-3]["l"],bars[-2]["l"]),"high":bars[-3]["h"]}
    if bear_ob:ob={"side":"SHORT","low":bars[-3]["l"],"high":max(bars[-3]["h"],bars[-2]["h"])}
    fvg=None
    if cur["l"]>bars[-3]["h"]:fvg={"side":"LONG","low":bars[-3]["h"],"high":cur["l"]}
    elif cur["h"]<bars[-3]["l"]:fvg={"side":"SHORT","low":cur["h"],"high":bars[-3]["l"]}
    ph,pl=pivots(bars,1);side=None
    if ph is not None and prev["c"]<=ph<cur["c"]:side="LONG"
    elif pl is not None and prev["c"]>=pl>cur["c"]:side="SHORT"
    zone=ob if ob and ob["side"]==side else (fvg if fvg and fvg["side"]==side else None)
    if not side or not zone:return None
    a=atr(bars)
    if not a:return None
    entry=(zone["low"]+zone["high"])/2
    pad=max(a*.1,cur["c"]*.0005)
    sl=zone["low"]-pad if side=="LONG" else zone["high"]+pad
    risk=abs(entry-sl)
    if risk<=0:return None
    d=1 if side=="LONG" else -1
    return {"side":side,"entry":entry,"sl":sl,"tp1":entry+d*risk,"tp2":entry+d*2*risk,
            "risk":risk,"zone_low":zone["low"],"zone_high":zone["high"],"bar_ms":cur["t"],"bar_close_ms":cur["t"] + (cur["t"]-prev["t"]),"close":cur["c"],"stacked":bool(ob and fvg and ob["side"]==side and fvg["side"]==side)}

def entry_is_still_valid(sig, max_chase_r=0.5):
    """Reject breakout alerts whose reference entry is already materially behind price."""
    if not sig:
        return False
    entry=float(sig["entry"]); close=float(sig["close"]); risk=float(sig["risk"])
    if risk <= 0:
        return False
    if sig["side"] == "LONG":
        return close < float(sig["tp1"]) and close <= entry + max_chase_r*risk and close > float(sig["sl"])
    if sig["side"] == "SHORT":
        return close > float(sig["tp1"]) and close >= entry - max_chase_r*risk and close < float(sig["sl"])
    return False


def htf_bias(bars,side):
    if len(bars)<30:return False
    e=ema([x["c"] for x in bars],20)
    return bool(e and e[-1] is not None and ((bars[-1]["c"]>e[-1]) if side=="LONG" else (bars[-1]["c"]<e[-1])))


def telegram(token, method, payload=None):
    url=f"https://api.telegram.org/bot{token}/{method}"
    data=None if payload is None else json.dumps(payload).encode()
    req=Request(url,data=data,headers={"Content-Type":"application/json","Accept":"application/json"})
    with urlopen(req,timeout=20) as response:
        answer=json.loads(response.read().decode())
    if not answer.get("ok"):
        raise RuntimeError(f"Telegram {method}: {answer.get('description')}")
    return answer["result"]


def update_mtf_bias(state, symbol, s4, bars4, max_age_bars=6):
    """Keep a confirmed 4H structural setup armed for up to 24h, until invalidated."""
    biases = state["mtf_bias"]
    latest = bars4[-1]
    if s4 is not None:
        old = biases.get(symbol)
        if old is None or s4["bar_ms"] > old.get("origin_bar_ms", 0) or s4["side"] != old.get("side"):
            biases[symbol] = {
                "side": s4["side"],
                "origin_bar_ms": s4["bar_ms"],
                "zone_low": s4["zone_low"],
                "zone_high": s4["zone_high"],
            }
    bias = biases.get(symbol)
    if bias is None:
        return None
    age_bars = max(0, (latest["t"] - bias["origin_bar_ms"]) // (4 * 60 * 60 * 1000))
    invalidated = (
        latest["c"] < bias["zone_low"] if bias["side"] == "LONG"
        else latest["c"] > bias["zone_high"]
    )
    if age_bars > max_age_bars or invalidated:
        biases.pop(symbol, None)
        return None
    return {**bias, "age_4h_bars": int(age_bars)}


def qualify_mtf(bias, s15, bars1):
    """MTF gate: armed 4H structure + 1H EMA20 alignment + fresh 15M setup."""
    return bool(
        bias and s15 and bias["side"] == s15["side"]
        and htf_bias(bars1, bias["side"])
        and entry_is_still_valid(s15)
    )


def mtf_alert_key(symbol, bias, sig):
    entry_bar_ms = sig["bar_ms"] + 15 * 60 * 1000
    return f'{symbol}:4h1h15m:{bias["side"]}:{bias["origin_bar_ms"]}:{sig["bar_ms"]}:{entry_bar_ms}'



def build_mtf_message(symbol, bias, sig, key):
    direction = "🟢 LONG" if sig["side"] == "LONG" else "🔴 SHORT"
    trace = hashlib.sha256(key.encode()).hexdigest()[:12]
    age = bias.get("age_4h_bars", 0)
    return (
        f'🧭 <b>SMC MTF | {html.escape(symbol.upper())}</b>\n'
        f'{direction} | سیگنال اندیکاتور تأییدشده\n'
        f'4H: ساختار BoS تأییدشده؛ اعتبار {age} کندل 4H\n'
        f'1H: قیمت هم‌جهت با EMA20\n'
        f'15M: BoS + OB/FVG تازه و هم‌جهت\n'
        f'📦 محدودهٔ ورود: <code>{sig["zone_low"]:.8g} – {sig["zone_high"]:.8g}</code>\n'
        f'قیمت مرجع ورود: <code>{sig["entry"]:.8g}</code>\n'
        f'🛑 حد ضرر: <code>{sig["sl"]:.8g}</code>\n'
        f'🎯 هدف ۱: <code>{sig["tp1"]:.8g}</code> | هدف ۲: <code>{sig["tp2"]:.8g}</code>\n'
        f'شناسه سیگنال: <code>{trace}</code>\n'
        f'ℹ️ هشدار اندیکاتور است؛ هیچ سفارش خودکاری به صرافی ارسال نمی‌شود.'
    )


def queue_mtf_alert(state, symbol, bias, sig):
    key = mtf_alert_key(symbol, bias, sig)
    if key in state["telegram_sent"] or key in state["telegram_outbox"]:
        return None
    state["telegram_outbox"][key] = {
        "symbol": symbol,
        "side": sig["side"],
        "bias_origin_ms": bias["origin_bar_ms"],
        "payload": {
            "text": build_mtf_message(symbol, bias, sig, key),
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
        "attempts": 0,
    }
    return key


def send_pending_telegram(token, chat_id, state):
    """Send queued alerts and retain failures for the next scan instead of losing them."""
    sent = []
    errors = []
    for key, item in list(state["telegram_outbox"].items()):
        if key in state["telegram_sent"]:
            state["telegram_outbox"].pop(key, None)
            continue
        try:
            payload = {"chat_id": chat_id, **item["payload"]}
            result = telegram(token, "sendMessage", payload)
            state["telegram_sent"][key] = {
                "message_id": result["message_id"],
                "symbol": item["symbol"],
                "side": item["side"],
                "status": "sent",
            }
            state["telegram_outbox"].pop(key, None)
            sent.append(key)
        except Exception as exc:
            item["attempts"] = item.get("attempts", 0) + 1
            item["last_error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
            errors.append({"key": key, "error": item["last_error"], "attempts": item["attempts"]})
    return sent, errors



def normalize_state(state):
    """Initialize only alert-delivery state; no simulated trade ledger."""
    if not isinstance(state, dict) or state.get("schema_version") != 1:
        state = {}
    for key in ("mtf_bias", "telegram_sent", "telegram_outbox"):
        if not isinstance(state.get(key), dict):
            state[key] = {}
    state["schema_version"] = 1
    return state


def main():
    token = os.getenv("TOKEN_BOT_6ANDIKATOR", "").strip()
    configured = os.getenv("INDICATOR_CHAT_ID", "").strip()
    if not token or not configured:
        raise SystemExit("Missing Six Indicator Telegram secrets")

    chat = telegram(token, "getChat", {"chat_id": "@sixandicatorsmh"})
    if chat.get("type") not in ("group", "supergroup", "channel"):
        raise SystemExit("@sixandicatorsmh is not a Telegram channel")
    chat_id = str(chat["id"])
    if configured != chat_id:
        raise SystemExit("INDICATOR_CHAT_ID does not match @sixandicatorsmh")

    universe = load_universe()
    state = normalize_state(json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {})
    scan_started_ms = int(time.time() * 1000)
    diagnostics = {
        "attempted": 0, "scanned": 0, "errors": 0,
        "fresh_4h_bos_ob_fvg": 0, "active_4h_bias": 0,
        "fresh_15m_bos_ob_fvg": 0, "one_hour_aligned": 0,
        "direction_matches": 0, "qualified_signals": 0,
        "alerts_queued": 0, "entry_price_valid": 0,
    }
    results = []
    errors = []

    for item in universe["symbols"]:
        symbol = item["symbol"]
        diagnostics["attempted"] += 1
        try:
            # candles() excludes all open/incomplete bars; signals only use confirmed candles.
            b4 = candles(symbol, "4h")
            b1 = candles(symbol, "1h")
            b15 = candles(symbol, "15m")
            if min(len(b4), len(b1), len(b15)) < 40:
                raise ValueError("insufficient closed-candle history")

            s4 = setup(b4)
            if s4:
                diagnostics["fresh_4h_bos_ob_fvg"] += 1
            bias = update_mtf_bias(state, symbol, s4, b4)
            if bias:
                diagnostics["active_4h_bias"] += 1
                aligned = htf_bias(b1, bias["side"])
                if aligned:
                    diagnostics["one_hour_aligned"] += 1
            else:
                aligned = False

            s15 = setup(b15)
            if s15:
                diagnostics["fresh_15m_bos_ob_fvg"] += 1
            same_direction = bool(bias and s15 and bias["side"] == s15["side"])
            if same_direction:
                diagnostics["direction_matches"] += 1
            entry_valid = bool(s15 and entry_is_still_valid(s15))
            if entry_valid:
                diagnostics["entry_price_valid"] += 1
            observed_ms = int(time.time() * 1000)

            signal = None
            if qualify_mtf(bias, s15, b1):
                diagnostics["qualified_signals"] += 1
                signal = s15
                key = queue_mtf_alert(state, symbol, bias, signal)
                if key:
                    diagnostics["alerts_queued"] += 1

            results.append({
                "symbol": symbol,
                "closed_bars": {"4h": len(b4), "1h": len(b1), "15m": len(b15)},
                "4h_setup": s4,
                "active_4h_bias": bias,
                "1h_ema20_aligned": aligned,
                "15m_setup": s15,
                "direction_match": same_direction,
                "entry_price_valid": entry_valid,
                "stage_timestamps": {
                    "4h_structure_candle_open_ms": s4.get("bar_ms") if s4 else None,
                    "4h_structure_confirmed_ms": s4.get("bar_close_ms") if s4 else None,
                    "1h_confirmation_candle_close_ms": (b1[-1]["t"] + (b1[-1]["t"]-b1[-2]["t"])) if aligned and len(b1)>1 else None,
                    "15m_trigger_candle_open_ms": s15.get("bar_ms") if s15 else None,
                    "15m_trigger_confirmed_ms": s15.get("bar_close_ms") if s15 else None,
                    "scanner_observed_ms": observed_ms,
                },
                "qualified_signal": signal,
            })
            diagnostics["scanned"] += 1
        except Exception as exc:
            diagnostics["errors"] += 1
            errors.append({
                "symbol": symbol,
                "error": f"{type(exc).__name__}: {str(exc)[:180]}",
            })

    sent, telegram_errors = send_pending_telegram(token, chat_id, state)
    state["last_scan_started_ms"] = scan_started_ms
    state["last_scan_finished_ms"] = int(time.time() * 1000)
    state["last_scan_diagnostics"] = diagnostics
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2))

    report = {
        "mode": "LIVE_INDICATOR_ALERTS_ONLY",
        "target_universe_size": UNIVERSE_SIZE,
        "automatic_exchange_orders": False,
        "destination": "@sixandicatorsmh",
        "timeframes": {
            "4h": "confirmed market structure, BoS and aligned OB/FVG; bias valid up to 6 closed 4H candles",
            "1h": "EMA20 directional confirmation",
            "15m": "fresh confirmed BoS with aligned OB/FVG; alert only if price has not passed TP1 and is within 0.5R of reference entry",
        },
        "universe": universe,
        "run_started_ms": scan_started_ms,
        "run_finished_ms": state["last_scan_finished_ms"],
        "diagnostics": diagnostics,
        "telegram_sent": sent,
        "telegram_pending": len(state["telegram_outbox"]),
        "telegram_errors": telegram_errors,
        "entry_policy": {"max_chase_r": 0.5, "reject_if_tp1_already_reached": True},
        "results": results,
        "scan_errors": errors,
    }
    REPORT_FILE.parent.mkdir(parents=True, exist_ok=True)
    REPORT_FILE.write_text(json.dumps(report, indent=2))
    print(
        "SMC MTF indicator: "
        f'scanned={diagnostics["scanned"]}/{len(universe["symbols"])} errors={diagnostics["errors"]} '
        f'4h_setup={diagnostics["fresh_4h_bos_ob_fvg"]} '
        f'active_bias={diagnostics["active_4h_bias"]} '
        f'1h_aligned={diagnostics["one_hour_aligned"]} '
        f'15m_setup={diagnostics["fresh_15m_bos_ob_fvg"]} '
        f'direction_match={diagnostics["direction_matches"]} '
        f'qualified={diagnostics["qualified_signals"]} '
        f'telegram_sent={len(sent)} pending={len(state["telegram_outbox"])} '
        f'telegram_errors={len(telegram_errors)}'
    )
    if diagnostics["scanned"] == 0:
        raise SystemExit("No symbols scanned successfully")


if __name__ == "__main__":
    main()
