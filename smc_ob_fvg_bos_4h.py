#!/usr/bin/env python3
"""4H SMC alerts adapted from Super OrderBlock / FVG / BoS Tools.

Original TradingView concept: makuchaku & eFe, Pine v5, MPL-2.0.
This is an independent Python implementation of the documented detection rules,
not a byte-for-byte Pine port and not a claim of exact chart parity.
Alerts are informational only; no exchange orders are placed.
"""
from __future__ import annotations
import hashlib, html, json, os, time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "https://fapi.xt.com"
STEP = 4 * 60 * 60 * 1000
SYMBOLS = (
    "gssg_usdt", "aero_usdt", "icp_usdt", "ena_usdt", "cys_usdt",
    "strk_usdt", "morpho_usdt", "ckb_usdt", "openai_usdt",
    "skyai_usdt", "frax_usdt", "asp_usdt",
)
STATE = Path("data/smc_ob_fvg_bos_4h_state.json")
REPORT = Path("artifacts/smc_ob_fvg_bos_4h_report.json")
SETTINGS = {
    "timeframe": "4h",
    "order_blocks": {"enabled": True, "border": "solid", "transparency": 80, "max_boxes": 10},
    "fvg": {"enabled": True, "structure_breaking": True, "border": "solid", "transparency": 80, "max_boxes": 10},
    "rejection_blocks": {"enabled": False, "border": "solid", "transparency": 80, "max_boxes": 10},
    "pivots": {"enabled": True, "lookup": 1},
    "bos": {"enabled": True, "manual_box_length": 3, "border": "solid", "transparency": 80, "max_boxes": 10},
    "high_volume_bar": {"enabled": True, "ema_period": 12, "multiplier": 1.5},
    "qualitative": {"ppdd": True, "stacked_ob_fvg": True},
    "labels": {"ob": "tiny", "fvg": "tiny", "rjb": "tiny", "bos": "tiny"},
}

def get_json(url, params=None):
    if params:
        url += ("&" if "?" in url else "?") + urlencode(params)
    req = Request(url, headers={"Accept":"application/json","User-Agent":"crypto-digest-smc4h/1"})
    with urlopen(req, timeout=25) as r:
        data=json.loads(r.read().decode())
    if not isinstance(data,dict) or data.get("returnCode") not in (0,"0",None):
        raise RuntimeError(f"XT API error: {str(data)[:200]}")
    return data.get("result")

def candles(symbol, limit=240):
    rows=get_json(BASE+"/future/market/v1/public/q/kline", {"symbol":symbol,"interval":"4h","limit":limit})
    if not isinstance(rows,list):
        raise RuntimeError("Invalid 4h candle response")
    out={}
    for x in rows:
        try:
            t=int(x["t"]); t=t*1000 if t<10**11 else t
            b={"t":t,"o":float(x["o"]),"h":float(x["h"]),"l":float(x["l"]),
               "c":float(x["c"]),"v":float(x.get("a") or x.get("v") or 0)}
            if b["l"]>0 and b["h"]>=b["l"] and b["l"]<=min(b["o"],b["c"])<=max(b["o"],b["c"])<=b["h"]:
                out[t]=b
        except (KeyError,TypeError,ValueError):
            continue
    now=int(time.time()*1000)
    return [out[t] for t in sorted(out) if t+STEP<=now]

def ema(values, n):
    if len(values)<n: return []
    v=sum(values[:n])/n; out=[None]*(n-1)+[v]; k=2/(n+1)
    for x in values[n:]:
        v += k*(x-v); out.append(v)
    return out

def atr(bars, n=14):
    if len(bars)<n+1: return None
    tr=[]
    for i,b in enumerate(bars):
        prev=bars[i-1]["c"] if i else b["c"]
        tr.append(max(b["h"]-b["l"],abs(b["h"]-prev),abs(b["l"]-prev)))
    if len(tr)<n: return None
    v=sum(tr[:n])/n
    for x in tr[n:]: v=(v*(n-1)+x)/n
    return v

def latest_confirmed_pivots(bars, lookup=1):
    highs=[]; lows=[]
    # A pivot needs 'lookup' candles on its right, so only confirmed pivots count.
    for i in range(lookup, len(bars)-lookup):
        w=bars[i-lookup:i+lookup+1]
        if bars[i]["h"]==max(x["h"] for x in w): highs.append((i,bars[i]["h"]))
        if bars[i]["l"]==min(x["l"] for x in w): lows.append((i,bars[i]["l"]))
    return (highs[-1] if highs else None, lows[-1] if lows else None)

def analyse(symbol):
    b=candles(symbol)
    if len(b)<40:
        raise ValueError(f"insufficient closed 4h history: {len(b)}/40")
    cur, prev = b[-1], b[-2]
    # Pine rules: OB = opposite candle followed by a close through its extreme.
    bull_ob = b[-2]["c"]>b[-2]["o"] and b[-3]["c"]<b[-3]["o"] and b[-2]["c"]>b[-3]["h"]
    bear_ob = b[-2]["c"]<b[-2]["o"] and b[-3]["c"]>b[-3]["o"] and b[-2]["c"]<b[-3]["l"]
    ob = None
    if bull_ob: ob={"side":"LONG","low":min(b[-3]["l"],b[-2]["l"]),"high":b[-3]["h"],"formed_at":b[-2]["t"]}
    if bear_ob: ob={"side":"SHORT","low":b[-3]["l"],"high":max(b[-3]["h"],b[-2]["h"]),"formed_at":b[-2]["t"]}
    # Three-candle imbalance; only the completed current 4h candle is evaluated.
    bull_fvg = cur["l"]>b[-3]["h"]
    bear_fvg = cur["h"]<b[-3]["l"]
    fvg=None
    if bull_fvg: fvg={"side":"LONG","low":b[-3]["h"],"high":cur["l"],"formed_at":cur["t"]}
    if bear_fvg: fvg={"side":"SHORT","low":cur["h"],"high":b[-3]["l"],"formed_at":cur["t"]}
    p_hi,p_lo=latest_confirmed_pivots(b[:-1],1)
    bos_side=None; bos_level=None
    if p_hi and prev["c"]<=p_hi[1] and cur["c"]>p_hi[1]:
        bos_side="LONG"; bos_level=p_hi[1]
    elif p_lo and prev["c"]>=p_lo[1] and cur["c"]<p_lo[1]:
        bos_side="SHORT"; bos_level=p_lo[1]
    # High-volume bar confirmation from the supplied 12 / 1.5 settings.
    vols=[x["v"] for x in b]; ve=ema(vols,12)
    hvb=bool(ve and ve[-1] is not None and cur["v"]>1.5*ve[-1])
    # Only alert on a BOS aligned with a fresh OB or FVG; a stacked zone is strongest.
    aligned_ob=ob if ob and ob["side"]==bos_side else None
    aligned_fvg=fvg if fvg and fvg["side"]==bos_side else None
    stacked=bool(aligned_ob and aligned_fvg)
    valid=bool(bos_side and (aligned_ob or aligned_fvg))
    zone=aligned_ob or aligned_fvg
    a=atr(b)
    result={"symbol":symbol,"side":bos_side,"valid":valid,"bos_level":bos_level,
            "order_block":aligned_ob,"fvg":aligned_fvg,"stacked_ob_fvg":stacked,
            "high_volume_bar":hvb,"atr14":a,"closed_candle_ms":cur["t"]+STEP,
            "close":cur["c"],"source":"XT USDT perpetual 4h closed OHLCV"}
    if valid and zone and a:
        pad=max(a*0.10,cur["c"]*0.0005)
        entry=(zone["low"]+zone["high"])/2
        sl=zone["low"]-pad if bos_side=="LONG" else zone["high"]+pad
        risk=abs(entry-sl)
        direction=1 if bos_side=="LONG" else -1
        result.update({"entry_zone":[zone["low"],zone["high"]],"entry_reference":entry,
                       "stop_loss":sl,"tp1":entry+direction*risk,"tp2":entry+direction*2*risk,
                       "risk_distance":risk})
    return result

def telegram(token, method, payload=None):
    url=f"https://api.telegram.org/bot{token}/{method}"
    data=None if payload is None else json.dumps(payload).encode()
    req=Request(url,data=data,headers={"Content-Type":"application/json","Accept":"application/json"})
    with urlopen(req,timeout=20) as r: ans=json.loads(r.read().decode())
    if not ans.get("ok"): raise RuntimeError(f"Telegram {method}: {ans.get('description')}")
    return ans["result"]

def main():
    token=os.getenv("TOKEN_BOT_6ANDIKATOR","").strip()
    configured=os.getenv("INDICATOR_CHAT_ID","").strip()
    if not token or not configured: raise SystemExit("Missing Six Indicator Telegram secrets")
    chat=telegram(token,"getChat",{"chat_id":"@sixandicatorsmh"})
    if chat.get("type") not in ("group","supergroup","channel"):
        raise SystemExit("Configured @sixandicatorsmh is not a group/channel")
    chat_id=str(chat["id"])
    if configured!=chat_id: raise SystemExit("INDICATOR_CHAT_ID does not match @sixandicatorsmh")
    state=json.loads(STATE.read_text()) if STATE.exists() else {}
    results=[]; errors=[]; sent=[]
    for symbol in SYMBOLS:
        try:
            x=analyse(symbol); results.append(x)
            if not x["valid"]: continue
            key=f'{symbol}:4h:{x["side"]}:{x["closed_candle_ms"]}'
            if key in state: continue
            direction="🟢 LONG" if x["side"]=="LONG" else "🔴 SHORT"
            zone=x["entry_zone"]
            extras=[]
            if x["stacked_ob_fvg"]: extras.append("⭐ OB + FVG هم‌پوشان")
            if x["high_volume_bar"]: extras.append("حجم بالاتر از EMA12 × 1.5")
            if not extras: extras.append("تأیید ساختار + ناحیه تازه")
            msg=(f'🧭 <b>4H SMC | {html.escape(symbol.upper())}</b>\n'
                 f'{direction} | شکست ساختار BoS تأییدشده\n'
                 f'📦 ناحیه ورود: <code>{zone[0]:.8g} – {zone[1]:.8g}</code>\n'
                 f'مرجع ورود: <code>{x["entry_reference"]:.8g}</code>\n'
                 f'🛑 SL: <code>{x["stop_loss"]:.8g}</code>\n'
                 f'🎯 TP1: <code>{x["tp1"]:.8g}</code> | TP2: <code>{x["tp2"]:.8g}</code>\n'
                 f'تأییدها: {html.escape("، ".join(extras))}\n'
                 f'شناسه: <code>{hashlib.sha256(key.encode()).hexdigest()[:12]}</code>\n'
                 f'⏱ فقط کندل بسته ۴ ساعته | هشدار پژوهشی؛ بدون اجرای سفارش')
            sent_msg=telegram(token,"sendMessage",{"chat_id":chat_id,"text":msg,"parse_mode":"HTML","disable_web_page_preview":True})
            state[key]={"message_id":sent_msg["message_id"],"symbol":symbol,"side":x["side"],
                        "closed_candle_ms":x["closed_candle_ms"],"status":"alerted"}
            sent.append(key)
        except Exception as e:
            errors.append({"symbol":symbol,"error":f"{type(e).__name__}: {str(e)[:200]}"})
    STATE.parent.mkdir(parents=True,exist_ok=True); STATE.write_text(json.dumps(state,indent=2))
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    REPORT.write_text(json.dumps({"timeframe":"4h","settings":SETTINGS,"results":results,
                                  "errors":errors,"sent":sent,"telegram_destination":"@sixandicatorsmh"},indent=2))
    print(f"4H SMC scanned={len(results)}/{len(SYMBOLS)} qualifying={sum(x['valid'] for x in results)} sent={len(sent)} errors={len(errors)}")
    for e in errors: print(f"SCAN_ERROR {e['symbol']}: {e['error']}")
    if not results: raise SystemExit("No symbols scanned successfully")

if __name__=="__main__": main()
