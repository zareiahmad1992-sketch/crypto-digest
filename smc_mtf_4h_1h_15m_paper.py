#!/usr/bin/env python3
"""Independent 4H/1H/15M SMC paper scanner; never places exchange orders.

Universe is selected once from XT USDT-M perpetual tickers by 24h turnover,
then screened for spread and extreme 24h range. Baseline 4H and MTF signals
are recorded separately so their forward outcomes can be compared.
"""
from __future__ import annotations
import hashlib, html, json, os, time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "https://fapi.xt.com"
UNIVERSE_FILE = Path("data/smc_mtf_universe.json")
STATE_FILE = Path("data/smc_mtf_paper_state.json")
REPORT_FILE = Path("artifacts/smc_mtf_paper_latest.json")
LIMIT = 240
FEE_PER_SIDE = float(os.getenv("SMC_FEE_PER_SIDE", "0.0005"))
SLIPPAGE_PER_SIDE = float(os.getenv("SMC_SLIPPAGE_PER_SIDE", "0.0002"))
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
        if len(chosen) == 20:
            break

    if len(chosen) < 20:
        raise RuntimeError(f"Only {len(chosen)} crypto USDT perpetuals passed liquidity, stability and 40-closed-bar history checks; refusing to fill with non-crypto or invalid symbols")
    return {"version":2,"selected_at_ms":int(time.time()*1000),
            "selection_method":"XT USDT-M active crypto perpetuals only; per-symbol metadata verified, top 24h turnover, spread <=0.30%, 24h range <=35%, >=40 closed candles on 4h/1h/15m",
            "metadata_rejected":metadata_rejected,"history_rejected":history_rejected,"symbols":chosen}

def load_universe():
    if UNIVERSE_FILE.exists():
        data=json.loads(UNIVERSE_FILE.read_text())
        if data.get("version") == 2 and len(data.get("symbols",[])) == 20:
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
            "risk":risk,"zone_low":zone["low"],"zone_high":zone["high"],"bar_ms":cur["t"],"close":cur["c"],"stacked":bool(ob and fvg and ob["side"]==side and fvg["side"]==side)}

def htf_bias(bars,side):
    if len(bars)<30:return False
    e=ema([x["c"] for x in bars],20)
    return bool(e and e[-1] is not None and ((bars[-1]["c"]>e[-1]) if side=="LONG" else (bars[-1]["c"]<e[-1])))

def net_r(trade,exit_price):
    d=1 if trade["side"]=="LONG" else -1
    gross=d*(exit_price-trade["entry"])/trade["risk"]
    costs=(FEE_PER_SIDE+SLIPPAGE_PER_SIDE)*(trade["entry"]+exit_price)/trade["risk"]
    return gross-costs

def update_trades(state, symbol, bars):
    """Track limit-entry fills, then exits; never assume an OB/FVG midpoint filled."""
    for trade in state["trades"]:
        if trade["symbol"] != symbol or trade["status"] not in {"PENDING", "OPEN"}:
            continue
        for b in bars:
            if b["t"] <= trade["last_bar_ms"]:
                continue
            long = trade["side"] == "LONG"
            if trade["status"] == "PENDING":
                trade["pending_bars"] = trade.get("pending_bars", 0) + 1
                touched = b["l"] <= trade["entry"] if long else b["h"] >= trade["entry"]
                if not touched:
                    trade["last_bar_ms"] = b["t"]
                    if trade["pending_bars"] >= trade.get("pending_expiry_bars", 24):
                        trade["status"] = "EXPIRED_NO_FILL"
                        trade["expired_bar_ms"] = b["t"]
                        break
                    continue
                trade["status"] = "OPEN"
                trade["fill_bar_ms"] = b["t"]
            stop = trade["sl"]
            hit_sl = b["l"] <= stop if long else b["h"] >= stop
            hit_tp1 = b["h"] >= trade["tp1"] if long else b["l"] <= trade["tp1"]
            hit_tp2 = b["h"] >= trade["tp2"] if long else b["l"] <= trade["tp2"]
            # Conservative same-candle ordering: stop before either target.
            if hit_sl:
                trade["net_r"] = round(net_r(trade, stop), 5)
                trade["exit_price"] = stop
                trade["status"] = "CLOSED_BE" if trade["tp1_hit"] else "CLOSED_SL"
                trade["exit_bar_ms"] = b["t"]
            elif hit_tp2:
                trade["net_r"] = round(net_r(trade, trade["tp2"]), 5)
                trade["exit_price"] = trade["tp2"]
                trade["status"] = "CLOSED_TP2"
                trade["exit_bar_ms"] = b["t"]
            elif hit_tp1 and not trade["tp1_hit"]:
                trade["tp1_hit"] = True
                trade["sl"] = trade["entry"]
            trade["last_bar_ms"] = b["t"]
            if trade["status"] not in {"PENDING", "OPEN"}:
                break


def record_signal(state, symbol, model, sig, entry_bar_ms, bias_origin_ms=None):
    key = f'{symbol}:{model}:{sig["side"]}:{sig["bar_ms"]}:{entry_bar_ms}'
    if key in state["seen"]:
        return None
    state["seen"].append(key)
    state["trades"].append({
        "id": key, "symbol": symbol, "model": model, "side": sig["side"],
        "entry": sig["entry"], "sl": sig["sl"], "tp1": sig["tp1"], "tp2": sig["tp2"],
        "risk": sig["risk"], "entry_bar_ms": entry_bar_ms,
        "pending_bars": 0, "pending_expiry_bars": 24,
        "tp1_hit": False, "status": "PENDING", "net_r": None,
        "last_bar_ms": entry_bar_ms - 15 * 60 * 1000,
        "bias_origin_ms": bias_origin_ms,
    })
    return key


def stats(trades, model):
    rows = [x for x in trades if x["model"] == model and x["status"] in {"CLOSED_SL", "CLOSED_BE", "CLOSED_TP2"}]
    rs = [x["net_r"] for x in rows]
    wins = sum(1 for value in rs if value > 0)
    gross_win = sum(value for value in rs if value > 0)
    gross_loss = abs(sum(value for value in rs if value < 0))
    equity = peak = 0
    max_dd = 0
    for value in rs:
        equity += value
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
    matching = [x for x in trades if x["model"] == model]
    return {
        "closed": len(rows),
        "filled_open": sum(1 for x in matching if x["status"] == "OPEN"),
        "pending_entry": sum(1 for x in matching if x["status"] == "PENDING"),
        "expired_without_fill": sum(1 for x in matching if x["status"] == "EXPIRED_NO_FILL"),
        "wins": wins,
        "win_rate_pct": round(100 * wins / len(rows), 2) if rows else None,
        "net_r": round(sum(rs), 5),
        "profit_factor": round(gross_win / gross_loss, 4) if gross_loss else (None if not gross_win else "infinite"),
        "max_drawdown_r": round(max_dd, 5),
    }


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
    )


def mtf_alert_key(symbol, bias, sig):
    entry_bar_ms = sig["bar_ms"] + 15 * 60 * 1000
    return f'{symbol}:4h1h15m:{bias["side"]}:{bias["origin_bar_ms"]}:{sig["bar_ms"]}:{entry_bar_ms}'


def build_mtf_message(symbol, bias, sig, key):
    direction = "🟢 LONG" if sig["side"] == "LONG" else "🔴 SHORT"
    trace = hashlib.sha256(key.encode()).hexdigest()[:12]
    age = bias.get("age_4h_bars", 0)
    return (
        f'🧭 <b>SMC MTF آزمایشی | {html.escape(symbol.upper())}</b>\\n'
        f'{direction} | تأیید چندتایم‌فریمی\\n'
        f'4H: ساختار تأییدشده؛ اعتبار {age} کندل 4H\\n'
        f'1H: قیمت هم‌جهت با EMA20\\n'
        f'15M: BoS + OB/FVG تازه\\n'
        f'📦 ناحیه سفارش Limit: <code>{sig["zone_low"]:.8g} – {sig["zone_high"]:.8g}</code>\\n'
        f'قیمت سفارش: <code>{sig["entry"]:.8g}</code>\\n'
        f'🛑 SL: <code>{sig["sl"]:.8g}</code>\\n'
        f'🎯 TP1: <code>{sig["tp1"]:.8g}</code> | TP2: <code>{sig["tp2"]:.8g}</code>\\n'
        f'شناسه: <code>{trace}</code>\\n'
        f'⚠️ پژوهشی Paper؛ فقط پس از لمس قیمت سفارش پر می‌شود؛ بدون سفارش واقعی'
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


def replay_history(symbol, bars4, bars1, bars15):
    """Replay the common closed 15M window with only then-available 4H/1H bars."""
    replay_state = normalize_state({})
    funnel = {
        "15m_bars_replayed": 0, "fresh_4h_setups": 0, "fresh_15m_setups": 0,
        "armed_4h_checks": 0, "1h_ema_aligned_checks": 0,
        "direction_matches": 0, "mtf_entries": 0,
    }
    seen_4h_origins = set()
    i4 = i1 = 0
    for i15, bar15 in enumerate(bars15):
        close_ms = bar15["t"] + 15 * 60 * 1000
        while i4 < len(bars4) and bars4[i4]["t"] + 4 * 60 * 60 * 1000 <= close_ms:
            i4 += 1
        while i1 < len(bars1) and bars1[i1]["t"] + 60 * 60 * 1000 <= close_ms:
            i1 += 1
        closed4 = bars4[:i4]
        closed1 = bars1[:i1]
        if len(closed4) >= 40 and len(closed1) >= 30:
            s4 = setup(closed4)
            if s4:
                origin = s4["bar_ms"]
                if origin not in seen_4h_origins:
                    funnel["fresh_4h_setups"] += 1
                    seen_4h_origins.add(origin)
                record_signal(
                    replay_state, symbol, "4H_BASELINE", s4,
                    closed4[-1]["t"] + 4 * 60 * 60 * 1000,
                )
            bias = update_mtf_bias(replay_state, symbol, s4, closed4)
            if bias:
                funnel["armed_4h_checks"] += 1
                if htf_bias(closed1, bias["side"]):
                    funnel["1h_ema_aligned_checks"] += 1

            # Prefix slicing ensures the 15M signal never sees a future candle.
            s15 = setup(bars15[:i15 + 1])
            if s15:
                funnel["fresh_15m_setups"] += 1
            if bias and s15 and bias["side"] == s15["side"]:
                funnel["direction_matches"] += 1
            bias_id = f'{bias["side"]}:{bias["origin_bar_ms"]}' if bias else None
            already_used = bool(bias_id and replay_state["mtf_used_bias"].get(symbol) == bias_id)
            if qualify_mtf(bias, s15, closed1) and not already_used:
                entry_bar_ms = bar15["t"] + 15 * 60 * 1000
                trade_key = record_signal(
                    replay_state, symbol, "4H_1H_15M_MTF", s15, entry_bar_ms,
                    bias_origin_ms=bias["origin_bar_ms"],
                )
                if trade_key:
                    replay_state["mtf_used_bias"][symbol] = bias_id
                    funnel["mtf_entries"] += 1

        update_trades(replay_state, symbol, [bar15])
        funnel["15m_bars_replayed"] += 1

    return {
        "funnel": funnel,
        "comparison": {
            "4H_BASELINE": stats(replay_state["trades"], "4H_BASELINE"),
            "4H_1H_15M_MTF": stats(replay_state["trades"], "4H_1H_15M_MTF"),
        },
        "trades": replay_state["trades"],
    }


def normalize_state(state):
    """Migrate old assumed-fill trades to a separate ledger before fill-aware testing."""
    if not isinstance(state, dict):
        state = {}
    if state.get("schema_version", 1) < 2:
        old_trades = state.get("trades", [])
        old_seen = state.get("seen", [])
        state["legacy_trades"] = list(state.get("legacy_trades", [])) + list(old_trades)
        state["legacy_seen"] = list(state.get("legacy_seen", [])) + list(old_seen)
        state["trades"] = []
        state["seen"] = []
        state["schema_version"] = 2
    for name, kind in (
        ("seen", list), ("trades", list), ("telegram_sent", dict),
        ("telegram_outbox", dict), ("mtf_bias", dict), ("mtf_used_bias", dict),
        ("legacy_trades", list), ("legacy_seen", list),
    ):
        if not isinstance(state.get(name), kind):
            state[name] = kind()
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
    results = []
    history_replays = []
    errors = []
    scan_started_ms = int(time.time() * 1000)
    diagnostics = {
        "symbols_attempted": 0, "symbols_scanned": 0, "symbol_errors": 0,
        "fresh_4h_setups": 0, "fresh_15m_setups": 0, "armed_4h_biases": 0,
        "1h_ema_aligned": 0, "direction_matches": 0, "mtf_entries_recorded": 0,
    }

    for item in universe["symbols"]:
        symbol = item["symbol"]
        diagnostics["symbols_attempted"] += 1
        try:
            b4 = candles(symbol, "4h")
            b1 = candles(symbol, "1h")
            b15 = candles(symbol, "15m")
            if min(len(b4), len(b1), len(b15)) < 40:
                raise ValueError("insufficient closed-candle history")

            history_replays.append({"symbol": symbol, **replay_history(symbol, b4, b1, b15)})

            s4 = setup(b4)
            if s4:
                diagnostics["fresh_4h_setups"] += 1
                record_signal(state, symbol, "4H_BASELINE", s4, b4[-1]["t"] + 4 * 60 * 60 * 1000)

            bias = update_mtf_bias(state, symbol, s4, b4)
            if bias:
                diagnostics["armed_4h_biases"] += 1
                if htf_bias(b1, bias["side"]):
                    diagnostics["1h_ema_aligned"] += 1

            s15 = setup(b15)
            if s15:
                diagnostics["fresh_15m_setups"] += 1

            mtf = None
            if bias and s15 and bias["side"] == s15["side"]:
                diagnostics["direction_matches"] += 1
            bias_id = f'{bias["side"]}:{bias["origin_bar_ms"]}' if bias else None
            already_used = bool(bias_id and state["mtf_used_bias"].get(symbol) == bias_id)

            if qualify_mtf(bias, s15, b1) and not already_used:
                mtf = s15
                entry_bar_ms = b15[-1]["t"] + 15 * 60 * 1000
                trade_key = record_signal(
                    state, symbol, "4H_1H_15M_MTF", mtf, entry_bar_ms,
                    bias_origin_ms=bias["origin_bar_ms"],
                )
                if trade_key:
                    queue_mtf_alert(state, symbol, bias, mtf)
                    state["mtf_used_bias"][symbol] = bias_id
                    diagnostics["mtf_entries_recorded"] += 1

            update_trades(state, symbol, b15)
            results.append({
                "symbol": symbol,
                "bars": {"4h": len(b4), "1h": len(b1), "15m": len(b15)},
                "baseline_4h": s4,
                "armed_4h_bias": bias,
                "mtf_4h_1h_15m": mtf,
                "last_closed_15m_ms": b15[-1]["t"],
            })
            diagnostics["symbols_scanned"] += 1
        except Exception as exc:
            diagnostics["symbol_errors"] += 1
            errors.append({"symbol": symbol, "error": f"{type(exc).__name__}: {str(exc)[:180]}"})

    sent, telegram_errors = send_pending_telegram(token, chat_id, state)
    diagnostics["telegram_sent"] = len(sent)
    diagnostics["telegram_pending"] = len(state["telegram_outbox"])
    diagnostics["telegram_failed_attempts"] = len(telegram_errors)

    replay_trades = [trade for row in history_replays for trade in row["trades"]]
    replay_funnel = {
        name: sum(row["funnel"][name] for row in history_replays)
        for name in (
            "15m_bars_replayed", "fresh_4h_setups", "fresh_15m_setups",
            "armed_4h_checks", "1h_ema_aligned_checks",
            "direction_matches", "mtf_entries",
        )
    }
    historical_replay = {
        "window": "common latest closed 15M history; only closed 4H/1H/15M bars available at each step",
        "symbols_replayed": len(history_replays),
        "funnel": replay_funnel,
        "comparison": {
            "4H_BASELINE": stats(replay_trades, "4H_BASELINE"),
            "4H_1H_15M_MTF": stats(replay_trades, "4H_1H_15M_MTF"),
        },
        "per_symbol": [
            {"symbol": row["symbol"], **row["funnel"], "comparison": row["comparison"]}
            for row in history_replays
        ],
        "trade_ledger": replay_trades,
    }
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2))
    report = {
        "mode": "PAPER_ONLY_NO_ORDERS",
        "run_started_ms": scan_started_ms,
        "run_finished_ms": int(time.time() * 1000),
        "universe": universe,
        "timeframes": ["4h", "1h", "15m"],
        "rules": {
            "baseline": "confirmed 4H BoS + aligned fresh OB or FVG; limit fill required",
            "mtf": "armed 4H BoS/OB/FVG valid up to 6 closed 4H bars + 1H EMA20 directional alignment + fresh 15M BoS/OB/FVG",
            "mtf_one_entry_per_4h_bias": True,
            "limit_order_expiry_15m_bars": 24,
            "fee_per_side": FEE_PER_SIDE,
            "slippage_per_side": SLIPPAGE_PER_SIDE,
            "same_candle_policy": "stop loss has priority over targets after entry fill",
            "tp1": "move stop to breakeven",
        },
        "diagnostics": diagnostics,
        "historical_replay": historical_replay,
        "comparison": {
            "4H_BASELINE": stats(state["trades"], "4H_BASELINE"),
            "4H_1H_15M_MTF": stats(state["trades"], "4H_1H_15M_MTF"),
        },
        "legacy_assumed_fill_trades_excluded": len(state["legacy_trades"]),
        "results": results,
        "errors": errors,
        "telegram_sent": sent,
        "telegram_errors": telegram_errors,
        "telegram_pending": len(state["telegram_outbox"]),
        "telegram_destination": "@sixandicatorsmh",
        "trade_ledger": state["trades"],
    }
    REPORT_FILE.parent.mkdir(parents=True, exist_ok=True)
    REPORT_FILE.write_text(json.dumps(report, indent=2))
    print(
        "SMC MTF paper: "
        f'scanned={diagnostics["symbols_scanned"]}/20 errors={diagnostics["symbol_errors"]} '
        f'4h_setups={diagnostics["fresh_4h_setups"]} 15m_setups={diagnostics["fresh_15m_setups"]} '
        f'armed_bias={diagnostics["armed_4h_biases"]} mtf_entries={diagnostics["mtf_entries_recorded"]} '
        f'telegram_sent={diagnostics["telegram_sent"]} telegram_pending={diagnostics["telegram_pending"]} '
        f'history_4h_setups={replay_funnel["fresh_4h_setups"]} history_15m_setups={replay_funnel["fresh_15m_setups"]} '
        f'history_mtf_entries={replay_funnel["mtf_entries"]}'
    )
    if diagnostics["symbols_scanned"] == 0:
        raise SystemExit("No symbols scanned successfully")


if __name__ == "__main__":
    main()
