#!/usr/bin/env python3
"""Independent six-indicator multi-timeframe futures alert engine.

Research alerts only: no exchange orders. Signals are evaluated on closed candles.
The indicator implementations below are transparent approximations of the named
TradingView scripts; proprietary Pine source parity is NOT claimed.
"""
from __future__ import annotations
import argparse, hashlib, html, json, os, time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "https://fapi.xt.com"
INTERVAL_MS = {"1m":60000,"5m":300000,"15m":900000,"30m":1800000,"1h":3600000,"4h":14400000}
SYMBOLS_LIMIT = 40  # scheduled scan universe
STATE_PATH = Path("data/mtf_six_indicator_state.json")
REPORT_PATH = Path("artifacts/mtf_six_indicator_report.json")

def get_json(url, params=None):
    if params: url += ("&" if "?" in url else "?") + urlencode(params)
    req = Request(url, headers={"Accept":"application/json","User-Agent":"crypto-digest-mtf-six/1"})
    with urlopen(req, timeout=25) as r: data=json.loads(r.read().decode())
    if not isinstance(data,dict) or data.get("returnCode") not in (0,"0",None):
        raise RuntimeError(f"XT API error: {str(data)[:200]}")
    return data.get("result")

# Whitelist: symbols that reached TP2 in the tracked evaluation.
# NIGHT and SSV are intentionally excluded: they reached TP1 but later hit SL.
SUCCESS_SYMBOLS = (
    "gssg_usdt", "aero_usdt", "icp_usdt", "ena_usdt", "cys_usdt",
    "strk_usdt", "morpho_usdt", "ckb_usdt", "openai_usdt",
    # User-requested priority additions from the market-leader report.
    "skyai_usdt", "frax_usdt", "asp_usdt",
)

def select_symbols(limit=40):
    """Return only the nine previously successful symbols; no dynamic additions."""
    return list(SUCCESS_SYMBOLS)[:min(len(SUCCESS_SYMBOLS), max(1, int(limit)))]

def candles(symbol, tf, limit=240):
    rows=get_json(BASE+"/future/market/v1/public/q/kline",{"symbol":symbol,"interval":tf,"limit":limit})
    if not isinstance(rows,list): raise RuntimeError(f"Invalid {tf} candles for {symbol}")
    out={}
    for x in rows:
        try:
            t=int(x["t"]); t=t*1000 if t<10**11 else t
            bar={"t":t,"o":float(x["o"]),"h":float(x["h"]),"l":float(x["l"]),"c":float(x["c"]),"v":float(x.get("a") or x.get("v") or 0)}
            if bar["l"]>0 and bar["h"]>=bar["l"] and bar["l"]<=min(bar["o"],bar["c"])<=max(bar["o"],bar["c"])<=bar["h"]: out[t]=bar
        except (KeyError,TypeError,ValueError): pass
    now=int(time.time()*1000); step=INTERVAL_MS[tf]
    return [out[t] for t in sorted(out) if t+step<=now]

def candles_range(symbol, tf, start_ms, end_ms, max_pages=32):
    """Fetch historical candles in bounded XT time windows.

    Each request spans at most 1500 intervals, avoiding assumptions about
    response ordering or server-side truncation. Caller verifies continuity.
    """
    step=INTERVAL_MS[tf]
    cursor=int(start_ms); end_ms=int(end_ms)
    out={}; pages=0
    while cursor<=end_ms and pages<max_pages:
        page_end=min(end_ms,cursor+1499*step)
        rows=get_json(BASE+"/future/market/v1/public/q/kline",{
            "symbol":symbol,"interval":tf,"startTime":cursor,
            "endTime":page_end,"limit":1500})
        if not isinstance(rows,list):
            raise RuntimeError(f"Invalid {tf} history page for {symbol}")
        for x in rows:
            try:
                t=int(x["t"]); t=t*1000 if t<10**11 else t
                bar={"t":t,"o":float(x["o"]),"h":float(x["h"]),
                     "l":float(x["l"]),"c":float(x["c"]),
                     "v":float(x.get("a") or x.get("v") or 0)}
                if (cursor<=t<=page_end and bar["l"]>0 and bar["h"]>=bar["l"]
                    and bar["l"]<=min(bar["o"],bar["c"])<=max(bar["o"],bar["c"])<=bar["h"]):
                    out[t]=bar
            except (KeyError,TypeError,ValueError):
                continue
        pages+=1
        cursor=page_end+step
    if cursor<=end_ms:
        raise RuntimeError(f"XT history recovery exceeded {max_pages} pages for {symbol}")
    now=int(time.time()*1000)
    return [out[t] for t in sorted(out) if t+step<=now]


def ema(a,n):
    if len(a)<n:return []
    v=sum(a[:n])/n; z=[None]*(n-1)+[v]; k=2/(n+1)
    for x in a[n:]: v+=k*(x-v); z.append(v)
    return z

def atr(b,n=14):
    if len(b)<n+1:return []
    tr=[]
    for i,x in enumerate(b):
        p=b[i-1]["c"] if i else x["c"]
        tr.append(max(x["h"]-x["l"],abs(x["h"]-p),abs(x["l"]-p)))
    return ema(tr,n) if False else wilder(tr,n)

def wilder(a,n):
    if len(a)<n:return []
    v=sum(a[:n])/n; z=[None]*(n-1)+[v]
    for x in a[n:]:v=(v*(n-1)+x)/n;z.append(v)
    return z

def supertrend(b,n=14,m=3.0):
    av=atr(b,n); up=lo=None; trend=0; line=None
    for i,x in enumerate(b):
        if i>=len(av) or av[i] is None: continue
        mid=(x["h"]+x["l"])/2; ru=mid+m*av[i]; rl=mid-m*av[i]
        pc=b[i-1]["c"] if i else x["c"]
        lo=max(rl,lo) if lo is not None and pc>lo else rl
        up=min(ru,up) if up is not None and pc<up else ru
        if x["c"]>up:trend=1
        elif x["c"]<lo:trend=-1
        line=lo if trend==1 else up
    return trend,line

def macd_signal(b):
    c=[x["c"] for x in b]; f=ema(c,12); s=ema(c,26)
    vals=[(x-y) if x is not None and y is not None else None for x,y in zip(f,s)]
    clean=[x for x in vals if x is not None]
    sig=ema(clean,9)
    if not clean or not sig:return 0
    return 1 if clean[-1]>sig[-1] and clean[-1]>0 else -1 if clean[-1]<sig[-1] and clean[-1]<0 else 0

def squeeze_signal(b):
    c=[x["c"] for x in b]; h=[x["h"] for x in b]; l=[x["l"] for x in b]
    if len(b)<22:return 0
    # LazyBear-style momentum proxy: close relative to Donchian midpoint/SMA.
    mid=(max(h[-20:])+min(l[-20:]))/2
    base=sum(c[-20:])/20
    mom=c[-1]-(mid+base)/2
    prev=(c[-2]-( (max(h[-21:-1])+min(l[-21:-1]))/2 + sum(c[-21:-1])/20 )/2)
    return 1 if mom>0 and mom>prev else -1 if mom<0 and mom<prev else 0

def williams_r(b,n=21):
    if len(b)<n:return None
    hh=max(x["h"] for x in b[-n:]); ll=min(x["l"] for x in b[-n:])
    return -100*(hh-b[-1]["c"])/(hh-ll) if hh>ll else -50

def exhaustion_signal(b):
    r=williams_r(b,21); old=williams_r(b[:-1],21)
    if r is None or old is None:return 0
    # reversal from an extreme zone, not a raw overbought/oversold fade
    return 1 if old<-80 and r>old else -1 if old>-20 and r<old else 0

def structure_signal(b):
    if len(b)<30:return 0
    # Confirmed 3-left/3-right pivot breakout. The last 3 bars are excluded
    # from pivot discovery; breakout must close beyond the latest known level.
    hist=b[:-3]; highs=[]; lows=[]
    for i in range(max(3,len(hist)-80),len(hist)-3):
        w=hist[i-3:i+4]
        if hist[i]["h"]==max(x["h"] for x in w):highs.append(hist[i]["h"])
        if hist[i]["l"]==min(x["l"] for x in w):lows.append(hist[i]["l"])
    if not highs or not lows:return 0
    return 1 if b[-1]["c"]>highs[-1] else -1 if b[-1]["c"]<lows[-1] else 0

def volume_break_signal(b):
    if len(b)<30:return 0
    # S/R break proxy with relative volume confirmation.
    highs=[x["h"] for x in b[-25:-1]]; lows=[x["l"] for x in b[-25:-1]]
    baseline=sum(x["v"] for x in b[-21:-1])/20
    if baseline<=0 or b[-1]["v"]<baseline*1.2:return 0
    return 1 if b[-1]["c"]>max(highs) else -1 if b[-1]["c"]<min(lows) else 0

def analyse(symbol):
    data={tf:candles(symbol,tf,240) for tf in ("4h","1h","30m","15m","5m")}
    minimums={"4h":40,"1h":30,"30m":30,"15m":30,"5m":60}
    short={tf:len(data[tf]) for tf,n in minimums.items() if len(data[tf])<n}
    if short: raise ValueError("insufficient closed-candle history: "+",".join(f"{tf}={count}" for tf,count in short.items()))
    # Six roles/timeframes: LuxAlgo S/R MTF (4h), %R Exhaustion (1h),
    # LuxAlgo S/R Levels+Breaks (1h), LazyBear Squeeze (30m),
    # SuperTrend (15m), ChrisMoody MACD (5m).
    sig={
      "structure_4h":structure_signal(data["4h"]),
      "exhaustion_1h":exhaustion_signal(data["1h"]),
      "volume_break_1h":volume_break_signal(data["1h"]),
      "squeeze_30m":squeeze_signal(data["30m"]),
      "supertrend_15m":supertrend(data["15m"])[0],
      "macd_5m":macd_signal(data["5m"]),
    }
    # Six-indicator consensus: 4h structure sets direction; at least 3 of
    # the other five indicators must agree. Exhaustion is a confirmation,
    # not a hard mandatory gate (it is a rare reversal-only event).
    direction=sig["structure_4h"]
    aligned=sum(v==direction for k,v in sig.items() if k!="structure_4h")
    valid=(direction!=0 and aligned>=3)
    # Entry is next tradable price proxy; SL is 1.5 ATR from 15m close.
    b=data["15m"]; av=atr(b,14); a=av[-1]
    entry=b[-1]["c"]; risk=max(a*1.5,entry*0.002)
    side="LONG" if direction==1 else "SHORT"
    sl=entry-risk if direction==1 else entry+risk
    return {"symbol":symbol,"side":side,"valid":valid,"entry_reference":entry,"stop_loss":sl,
            "tp1":entry+direction*risk if direction==1 else entry-risk,
            "tp2":entry+direction*2*risk if direction==1 else entry-2*risk,
            "risk_distance":risk,"confirmations":aligned,"required_confirmations":3,"signals":sig,
            "closed_at_ms":b[-1]["t"]+INTERVAL_MS["15m"],
            "source":"XT USDT perpetual OHLCV","execution":"alert_only_no_orders"}

def telegram_call(token,method,payload=None):
    url=f"https://api.telegram.org/bot{token}/{method}"
    try:
        if payload is None:
            req=Request(url,headers={"Accept":"application/json"})
        else:
            req=Request(url,data=json.dumps(payload).encode(),headers={"Content-Type":"application/json"})
        with urlopen(req,timeout=20) as r: ans=json.loads(r.read().decode())
    except Exception as e:
        detail=""
        if hasattr(e,"read"):
            try: detail=e.read().decode("utf-8","replace")[:300]
            except Exception: pass
        raise RuntimeError(f"Telegram {method} request failed: {type(e).__name__}: {e}; {detail}") from e
    if not ans.get("ok"):
        raise RuntimeError(f"Telegram {method} rejected request: {ans.get('error_code')} {ans.get('description')}")
    return ans["result"]

def telegram_preflight(token,chat_id):
    me=telegram_call(token,"getMe")
    # The public username is the authoritative destination requested by the
    # user. Never silently send to a different, merely valid configured chat.
    try:
        chat=telegram_call(token,"getChat",{"chat_id":"@sixandicatorsmh"})
    except Exception as e:
        raise RuntimeError(f"Cannot resolve required Telegram destination @sixandicatorsmh: {type(e).__name__}: {str(e)[:180]}") from e
    chat_type=chat.get("type")
    if chat_type not in ("group","supergroup","channel"):
        raise RuntimeError(f"@sixandicatorsmh resolved to unsupported chat type: {chat_type}")
    resolved_chat_id=str(chat.get("id"))
    configured_chat_id=str(chat_id or "").strip()
    if configured_chat_id and configured_chat_id != resolved_chat_id:
        raise RuntimeError("INDICATOR_CHAT_ID does not match @sixandicatorsmh; refusing to send to a mismatched destination.")
    return {"ok":True,"bot_username":me.get("username"),"chat_id":resolved_chat_id,"chat_type":chat_type,"chat_title":chat.get("title",""),"destination":"@sixandicatorsmh"}


def monitor_positions(state, token, chat):
    """Follow active signals on closed 1m candles; TP1 moves the simulated SL to entry."""
    events=[]; errors=[]
    if not token or not chat: return events, errors
    for key,pos in list(state.items()):
        if not pos.get("symbol") or pos.get("status","active")!="active": continue
        required=("entry_reference","stop_loss","tp1","tp2","message_id","closed_at_ms")
        if any(k not in pos for k in required):
            errors.append({"signal":key,"error":"legacy position lacks stored entry/SL/TP prices"})
            continue
        try:
            bars=candles(pos["symbol"],"1m",1500)
            start_ms=int(pos.get("last_checked_ms",pos["closed_at_ms"]))
            # Never silently skip a period that has fallen out of the exchange API window.
            # Missing 1m bars could contain the SL/TP touch, so freeze this position and
            # surface a tracking error instead of pretending the remaining bars are complete.
            if bars and int(bars[0]["t"]) > start_ms + 60_000:
                oldest_available=int(bars[0]["t"])
                expected_from=start_ms+60_000
                gap_error=f"monitor_history_gap: expected_from={expected_from}; oldest_available={oldest_available}"
                try:
                    recovered=candles_range(pos["symbol"],"1m",expected_from,oldest_available-60_000,max_pages=32)
                except Exception as recovery_error:
                    recovered=[]
                    gap_error += f"; recovery_error={type(recovery_error).__name__}: {str(recovery_error)[:120]}"
                recovered_by_time={int(bar["t"]):bar for bar in recovered}
                complete=all(t in recovered_by_time for t in range(expected_from,oldest_available,60_000))
                if complete:
                    merged={int(bar["t"]):bar for bar in recovered+bars}
                    bars=[merged[t] for t in sorted(merged)]
                    pos["monitor_gap_recovered_at_ms"]=int(time.time()*1000)
                    if pos.get("monitor_gap_alerted") and not pos.get("monitor_gap_recovery_alerted"):
                        recovery_msg=(f'✅ <b>بازیابی تاریخچه انجام شد | {html.escape(pos["symbol"].upper())}</b>\\n'
                                      f'کندل‌های گمشده ۱ دقیقه‌ای دریافت و به‌ترتیب بررسی شدند؛ پایش SL/TP از سر گرفته شد.')
                        telegram_call(token,"sendMessage",{"chat_id":chat,"text":recovery_msg,"parse_mode":"HTML",
                            "reply_parameters":{"message_id":int(pos["message_id"])}, "disable_web_page_preview":True})
                        pos["monitor_gap_recovery_alerted"]=True
                    pos["monitor_gap_alerted"]=False
                else:
                    gap_error += f"; recovered={len(recovered)}; continuity=failed"
                    if not pos.get("monitor_gap_alerted"):
                        warning=(f'⚠️ <b>وقفه در پایش موقعیت | {html.escape(pos["symbol"].upper())}</b>\\n'
                                 f'بخشی از کندل‌های ۱ دقیقه‌ای در دسترس نبود و بازیابی کامل نشد. نتیجه SL/TP قابل تأیید نیست.\\n'
                                 f'موقعیت باز نگه داشته شد تا نتیجه اشتباه ثبت نشود.')
                        telegram_call(token,"sendMessage",{"chat_id":chat,"text":warning,"parse_mode":"HTML",
                            "reply_parameters":{"message_id":int(pos["message_id"])}, "disable_web_page_preview":True})
                        pos["monitor_gap_alerted"]=True
                        pos["monitor_gap_detected_at_ms"]=int(time.time()*1000)
                    errors.append({"signal":key,"error":gap_error})
                    continue
            fresh=[bar for bar in bars if bar["t"]>=start_ms+60_000 and bar["t"]+60000<=int(time.time()*1000)]
            if not fresh: continue
            side=pos["side"]; entry=float(pos["entry_reference"])
            original_sl=float(pos.get("initial_stop_loss",pos["stop_loss"]))
            tp1=float(pos["tp1"]); tp2=float(pos["tp2"])
            for bar in fresh:
                if pos.get("status")!="active": break
                hit1=(bar["h"]>=tp1) if side=="LONG" else (bar["l"]<=tp1)
                hit2=(bar["h"]>=tp2) if side=="LONG" else (bar["l"]<=tp2)
                current_sl=float(pos["stop_loss"])
                hit_sl=(bar["l"]<=current_sl) if side=="LONG" else (bar["h"]>=current_sl)
                # OHLC cannot establish the intrabar order. If TP1 and the
                # newly activated breakeven level are both crossed in one bar,
                # record the conservative BE outcome rather than assume a win.
                if pos.get("tp1_hit") and hit_sl and hit2:
                    msg=(f'⚠️ <b>کندل مبهم | {html.escape(pos["symbol"].upper())}</b>\n'
                         f'در یک کندل ۱ دقیقه‌ای حد ورود و TP2 لمس شدند؛ ترتیب دقیق مشخص نیست. نتیجه محافظه‌کارانه BE ثبت شد.')
                    sent_message=telegram_call(token,"sendMessage",{"chat_id":chat,"text":msg,"parse_mode":"HTML","reply_parameters":{"message_id":int(pos["message_id"])},"disable_web_page_preview":True})
                    pos.update({"status":"closed","outcome":"BE_AMBIGUOUS_1M","closed_at_ms":bar["t"]+60000,"final_message_id":sent_message["message_id"]})
                    events.append({"signal":key,"event":"BE_AMBIGUOUS_1M"}); break
                if hit_sl:
                    if pos.get("tp1_hit"):
                        outcome="BREAKEVEN"
                        msg=(f'🟡 <b>حد ضرر به نقطه ورود رسید | {html.escape(pos["symbol"].upper())}</b>\n'
                             f'بعد از TP1، حد ضرر به ورود منتقل شده بود و قیمت به آن برگشت: <code>{entry:.8g}</code>.\n'
                             f'نتیجه: سر‌به‌سر قبل از کارمزد.')
                    else:
                        outcome="SL"
                        msg=(f'🛑 <b>حد ضرر | {html.escape(pos["symbol"].upper())}</b>\n'
                             f'حد ضرر اولیه لمس شد: <code>{original_sl:.8g}</code>. TP1 لمس نشده بود.')
                    sent_message=telegram_call(token,"sendMessage",{"chat_id":chat,"text":msg,"parse_mode":"HTML","reply_parameters":{"message_id":int(pos["message_id"])},"disable_web_page_preview":True})
                    pos.update({"status":"closed","outcome":outcome,"closed_at_ms":bar["t"]+60000,"final_message_id":sent_message["message_id"]})
                    events.append({"signal":key,"event":outcome}); break
                if hit1 and not pos.get("tp1_hit"):
                    # Activate breakeven immediately for all subsequent 1m bars.
                    pos.update({"tp1_hit":True,"tp1_hit_at_ms":bar["t"]+60000,"stop_loss":entry,"active_stop_stage":"BREAKEVEN"})
                    msg=(f'🎯 <b>TP1 رسید | {html.escape(pos["symbol"].upper())}</b>\n'
                         f'تارگت اول لمس شد: <code>{tp1:.8g}</code>.\n'
                         f'🛡 حد ضرر از این لحظه به نقطه ورود منتقل شد: <code>{entry:.8g}</code>. پیگیری تا TP2 یا BE ادامه دارد.')
                    sent_message=telegram_call(token,"sendMessage",{"chat_id":chat,"text":msg,"parse_mode":"HTML","reply_parameters":{"message_id":int(pos["message_id"])},"disable_web_page_preview":True})
                    pos["tp1_message_id"]=sent_message["message_id"]
                    events.append({"signal":key,"event":"TP1_BREAKEVEN_ACTIVATED"})
                    # If this same 1m candle also crosses the newly activated
                    # entry stop, intrabar order is unknowable: close as BE.
                    hit_entry_same_bar=(bar["l"]<=entry) if side=="LONG" else (bar["h"]>=entry)
                    if hit_entry_same_bar:
                        be_msg=(f'🟡 <b>بازگشت به نقطه ورود | {html.escape(pos["symbol"].upper())}</b>\n'
                                f'در همان کندل ۱ دقیقه‌ای پس از لمس TP1، نقطه ورود هم لمس شد. نتیجه محافظه‌کارانه BE ثبت شد.')
                        be_sent=telegram_call(token,"sendMessage",{"chat_id":chat,"text":be_msg,"parse_mode":"HTML","reply_parameters":{"message_id":int(pos["message_id"])},"disable_web_page_preview":True})
                        pos.update({"status":"closed","outcome":"BE_AMBIGUOUS_1M","closed_at_ms":bar["t"]+60000,"final_message_id":be_sent["message_id"]})
                        events.append({"signal":key,"event":"BE_AMBIGUOUS_1M"}); break
                if hit2:
                    msg=(f'🏁 <b>TP2 رسید | {html.escape(pos["symbol"].upper())}</b>\n'
                         f'تارگت دوم لمس شد: <code>{tp2:.8g}</code>. نتیجه: موفق (TP2).')
                    sent_message=telegram_call(token,"sendMessage",{"chat_id":chat,"text":msg,"parse_mode":"HTML","reply_parameters":{"message_id":int(pos["message_id"])},"disable_web_page_preview":True})
                    pos.update({"status":"closed","outcome":"TP2","closed_at_ms":bar["t"]+60000,"final_message_id":sent_message["message_id"]})
                    events.append({"signal":key,"event":"TP2"}); break
            pos["last_checked_ms"]=fresh[-1]["t"]+60000
        except Exception as e:
            errors.append({"signal":key,"error":f"{type(e).__name__}: {str(e)[:180]}"})
    return events, errors

def send_daily_report(state, token, chat):
    """Send one Yerevan-local 23:00 summary per calendar day."""
    if not token or not chat: return None
    local_now=datetime.now(timezone.utc)+__import__("datetime").timedelta(hours=4)
    if local_now.hour!=23: return None
    day=local_now.date().isoformat()
    meta=state.setdefault("__meta__",{})
    if meta.get("daily_report_date")==day: return None
    start_ms=int((local_now.replace(hour=0,minute=0,second=0,microsecond=0)-__import__("datetime").timedelta(hours=4)).timestamp()*1000)
    positions=[p for k,p in state.items() if k!="__meta__" and isinstance(p,dict) and p.get("symbol")]
    today=[p for p in positions if int(p.get("signal_created_at_ms",p.get("closed_at_ms",0)) or 0)>=start_ms]
    closed_today=[p for p in positions if int(p.get("closed_at_ms",0) or 0)>=start_ms and p.get("status")=="closed"]
    tp2=sum(p.get("outcome")=="TP2" for p in closed_today)
    be=sum(p.get("outcome") in ("BREAKEVEN","BE_AMBIGUOUS_1M") for p in closed_today)
    sl=sum(p.get("outcome")=="SL" for p in closed_today)
    active=sum(p.get("status","active")=="active" for p in positions)
    tp1=sum(bool(p.get("tp1_hit")) for p in today)
    text=(f'📊 <b>گزارش روزانه 6andicator | {day}</b>\n'
          f'📨 سیگنال‌های ثبت‌شده امروز: <b>{len(today)}</b>\n'
          f'🎯 سیگنال‌های رسیده به TP1: <b>{tp1}</b>\n'
          f'🏁 بسته‌شده با TP2: <b>{tp2}</b>\n'
          f'🟡 سربه‌سر پس از TP1: <b>{be}</b>\n'
          f'🛑 حد ضرر قبل از TP1: <b>{sl}</b>\n'
          f'⏳ موقعیت‌های فعال: <b>{active}</b>\n'
          f'<i>گزارش بر اساس پیگیری کندل‌های بسته‌شده ۱ دقیقه‌ای؛ نتیجه BE قبل از کارمزد است.</i>')
    sent_message=telegram_call(token,"sendMessage",{"chat_id":chat,"text":text,"parse_mode":"HTML","disable_web_page_preview":True})
    meta["daily_report_date"]=day
    meta["daily_report_message_id"]=sent_message.get("message_id")
    return {"date":day,"message_id":sent_message.get("message_id"),"signals_today":len(today),"tp1":tp1,"tp2":tp2,"breakeven":be,"sl":sl,"active":active}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--limit",type=int,default=40)
    p.add_argument("--dry-run",action="store_true")
    args=p.parse_args()
    symbols=select_symbols(args.limit)
    state=json.loads(STATE_PATH.read_text()) if STATE_PATH.exists() else {}
    results=[]; errors=[]; sent=[]; tracking_events=[]; tracking_errors=[]
    token=os.getenv("BOT_TOKEN","").strip()
    chat=os.getenv("INDICATOR_CHAT_ID","").strip()
    telegram_status={"configured":bool(token and chat),"ok":False}
    if token and chat and not args.dry_run:
        try:
            telegram_status.update(telegram_preflight(token,chat))
            chat=str(telegram_status["chat_id"])
            meta=state.setdefault("__meta__",{})
            if not meta.get("telegram_test_sent"):
                test_message=telegram_call(token,"sendMessage",{"chat_id":chat,"text":"✅ تست اتصال ربات 6andicator موفق بود. ارسال پیام به گروه تأیید شد.","disable_web_page_preview":True})
                telegram_status["test_message_id"]=test_message.get("message_id")
                meta["telegram_test_sent"]=True
                meta["telegram_test_message_id"]=test_message.get("message_id")
        except Exception as e:
            telegram_status["error"]=f"{type(e).__name__}: {str(e)[:300]}"
            errors.append({"symbol":"__telegram_preflight__","error":telegram_status["error"]})
    if token and chat and not args.dry_run and telegram_status.get('ok'):
        tracking_events, tracking_errors = monitor_positions(state, token, chat)
        errors.extend({'symbol':'__tracking__','error':x['signal']+': '+x['error']} for x in tracking_errors)
    for symbol in symbols:
        try:
            x=analyse(symbol); results.append(x)
            if not x["valid"]:continue
            key=f'{symbol}:{x["side"]}:{x["closed_at_ms"]}'
            if key in state:continue
            if args.dry_run or not token or not chat or not telegram_status.get("ok"): continue
            msg=(f'🚨 <b>6 INDICATOR MTF | {html.escape(symbol.upper())}</b>\n'
                 f'📍 <b>{x["side"]}</b> | 15m closed confirmation\n'
                 f'Entry ref: <code>{x["entry_reference"]:.8g}</code>\n'
                 f'SL: <code>{x["stop_loss"]:.8g}</code>\n'
                 f'TP1: <code>{x["tp1"]:.8g}</code> | TP2: <code>{x["tp2"]:.8g}</code>\n'
                 f'Confirmations: {x["confirmations"]}/5\n'
                 f'4h structure + 1h exhaustion + multi-TF filters\n'
                 f'ID: <code>{hashlib.sha256(key.encode()).hexdigest()[:12]}</code>\n'
                 f'⚠️ Research alert only — no order execution.')
            sent_message=telegram_call(token,"sendMessage",{"chat_id":chat,"text":msg,"parse_mode":"HTML","disable_web_page_preview":True})
            mid=sent_message["message_id"]
            state[key]={"message_id":mid,"symbol":symbol,"side":x["side"],"closed_at_ms":x["closed_at_ms"],"signal_created_at_ms":int(time.time()*1000),"entry_reference":x["entry_reference"],"stop_loss":x["stop_loss"],"initial_stop_loss":x["stop_loss"],"tp1":x["tp1"],"tp2":x["tp2"],"last_checked_ms":x["closed_at_ms"],"status":"active","tp1_hit":False,"active_stop_stage":"SL"}
            sent.append(key)
        except Exception as e: errors.append({"symbol":symbol,"error":f"{type(e).__name__}: {str(e)[:180]}"})
    daily_report=None
    if token and chat and not args.dry_run and telegram_status.get("ok"):
        try:
            daily_report=send_daily_report(state,token,chat)
        except Exception as e:
            tracking_errors.append({"signal":"__daily_report__","error":f"{type(e).__name__}: {str(e)[:180]}"})
            errors.append({"symbol":"__daily_report__","error":tracking_errors[-1]["error"]})
    STATE_PATH.parent.mkdir(parents=True,exist_ok=True); STATE_PATH.write_text(json.dumps(state,indent=2))
    REPORT_PATH.parent.mkdir(parents=True,exist_ok=True)
    report={"generated_at":datetime.now(timezone.utc).isoformat(),"mode":"alert_only","selected_symbols":symbols,
            "results":results,"errors":errors,"sent_ids":sent,"tracking_events":tracking_events,"tracking_errors":tracking_errors,"daily_report":daily_report,"active_positions":sum(1 for x in state.values() if x.get("symbol") and x.get("status","active")=="active"),"telegram_configured":bool(token and chat),"telegram_status":telegram_status}
    REPORT_PATH.write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(f"Scanned {len(results)}/{len(symbols)}; qualifying={sum(x['valid'] for x in results)}; sent={len(sent)}; errors={len(errors)}")
    for item in errors:
        print(f"SCAN_ERROR {item['symbol']}: {item['error']}")
    if results and not any(x["valid"] for x in results):
        print("NO_SIGNAL: scan completed; no setup passed the six-indicator confirmation rule.")
    if not results:raise SystemExit("No successful scans; refusing to persist an empty scan.")
if __name__=="__main__":main()
