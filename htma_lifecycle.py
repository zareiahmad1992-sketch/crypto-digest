#!/usr/bin/env python3
"""HTMA Telegram signals and simulated position lifecycle; no exchange orders."""
from __future__ import annotations
import json, os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from htma_markittick import CORE_SYMBOLS, DEFAULT_TIMEFRAME, INTERVAL_MS, _telegram_send, calculate, fetch_candles, format_signal, closed_candles, validate_candles

EXTRA_SYMBOLS = ["shib_usdt","wif_usdt","sei_usdt","tia_usdt","jup_usdt","strk_usdt","zeta_usdt","zro_usdt","ena_usdt","pendle_usdt","mnt_usdt","ondo_usdt","fet_usdt","grt_usdt","sand_usdt","mana_usdt","ldo_usdt"]
UNIVERSE = list(dict.fromkeys(CORE_SYMBOLS + EXTRA_SYMBOLS))
STATE_PATH = Path("data/htma_position_state.json")
EQUITY = float(os.getenv("ACCOUNT_EQUITY_USD","200"))
RISK_FRACTION = float(os.getenv("HTMA_RISK_FRACTION","0.01"))
LEVERAGE = int(os.getenv("TARGET_LEVERAGE","10"))
ALLOC = (1/3,1/3,1/3)
TARGET_R = (1.0,2.0,3.0)

def load_state(path=STATE_PATH):
    if not path.exists(): return {"version":1,"symbols":{},"updated_at":None}
    try:
        s=json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(s,dict) or s.get("version")!=1 or not isinstance(s.get("symbols"),dict): raise ValueError("bad schema")
        return s
    except Exception as e: raise RuntimeError(f"Position state unreadable; refusing reset: {e}") from e

def canonical_trace_id(position, fallback_symbol=None):
    symbol=str(position.get("symbol") or fallback_symbol or "").strip().lower()
    timeframe=str(position.get("timeframe") or "").strip().lower()
    direction=str(position.get("direction") or "").strip().upper()
    stamp=position.get("entry_ts",position.get("timestamp_ms"))
    if stamp is None:
        try: stamp=str(position.get("trade_id") or "").rsplit(":",1)[1]
        except IndexError: return None
    try: stamp=int(stamp)
    except (TypeError,ValueError): return None
    if not symbol or not timeframe or direction not in {"LONG","SHORT"} or stamp<=0: return None
    return f"HTMA-{symbol.upper().replace('_','')}-{timeframe.upper()}-{direction}-{stamp}"


def migrate_state(state):
    """Migrate IDs and dedup records only; this function never sends notifications."""
    sent=state.setdefault("sent_signal_ids",[])
    if not isinstance(sent,list): raise RuntimeError("Invalid sent_signal_ids state; refusing to reset")
    known={str(x) for x in sent}; migrated=0
    for symbol,slot in state.get("symbols",{}).items():
        if not isinstance(slot,dict): continue
        records=[]
        if isinstance(slot.get("active"),dict): records.append(slot["active"])
        history=slot.get("history",[])
        if not isinstance(history,list): raise RuntimeError(f"Invalid history for {symbol}")
        records.extend(x for x in history if isinstance(x,dict))
        for p in records:
            trace=canonical_trace_id(p,symbol)
            if not trace: continue
            if p.get("trace_id")!=trace or p.get("signal_id")!=trace:
                p["trace_id"]=trace; p["signal_id"]=trace; migrated+=1
            stamp=int(p.get("entry_ts") or 0)
            if stamp: slot["last_signal_ts"]=max(int(slot.get("last_signal_ts") or 0),stamp)
            if trace not in known: sent.append(trace); known.add(trace)
    state["sent_signal_ids"]=sent[-5000:]
    return migrated


def audit_signal(state,signal_id,symbol,timeframe,direction,stamp,status,detail=None):
    audit=state.setdefault("signal_audit",[])
    if not isinstance(audit,list): raise RuntimeError("Invalid signal_audit state; refusing to reset")
    record=next((x for x in audit if x.get("signal_id")==signal_id),None)
    if record is None:
        record={"signal_id":signal_id,"symbol":symbol,"timeframe":timeframe,
                "direction":direction,"candle_timestamp_ms":int(stamp)}
        audit.append(record)
    record["status"]=status
    if status=="sent":
        record["delivered_at_ms"]=int(datetime.now(timezone.utc).timestamp()*1000)
    if detail: record["detail"]=str(detail)[:240]
    state["signal_audit"]=audit[-5000:]
    return record


def daily_summary_message(state, local_date):
    audit=state.get("signal_audit",[])
    sent_today=[]
    for item in audit:
        if item.get("status")=="sent":
            stamp=int(item.get("delivered_at_ms") or item.get("candle_timestamp_ms") or 0)
            if stamp and datetime.fromtimestamp(stamp/1000,timezone.utc).astimezone(ZoneInfo("Asia/Yerevan")).date().isoformat()==local_date:
                sent_today.append(item)
    closed=[]
    for slot in state.get("symbols",{}).values():
        for p in slot.get("history",[]):
            stamp=int(p.get("exit_ts") or 0)
            if stamp and datetime.fromtimestamp(stamp/1000,timezone.utc).astimezone(ZoneInfo("Asia/Yerevan")).date().isoformat()==local_date:
                closed.append(p)
    wins=sum(float(p.get("realized_r",0))>0 for p in closed)
    losses=sum(float(p.get("realized_r",0))<0 for p in closed)
    net_r=sum(float(p.get("realized_r",0)) for p in closed)
    active=sum(bool(slot.get("active")) for slot in state.get("symbols",{}).values())
    result_icon="🟢" if net_r>0 else "🔴" if net_r<0 else "⚪"
    return "\n".join([
        "🌙 <b>گزارش روزانه HTMA | جمع‌بندی پایان روز</b>",
        f"📅 <b>{local_date}</b>  ·  منطقه زمانی: Yerevan",
        "━━━━━━━━━━━━━━━━━━",
        "📨 <b>فعالیت امروز</b>",
        f"⚡ سیگنال‌های ارسال‌شده: <b>{len(sent_today)}</b>",
        f"📦 موقعیت‌های بسته‌شده: <b>{len(closed)}</b>",
        f"🟢 سودده: <b>{wins}</b>   🔴 زیان‌ده: <b>{losses}</b>",
        f"{result_icon} خالص نتیجه: <b>{net_r:+.3f}R</b>  |  برآورد: <b>{net_r*EQUITY*RISK_FRACTION:+.2f} USD</b>",
        f"🧭 موقعیت‌های در حال پیگیری: <b>{active}</b>",
        "━━━━━━━━━━━━━━━━━━",
        "🧪 تمام نتایج شبیه‌سازی‌اند؛ کارمزد، لغزش و Funding کسر نشده‌اند.",
        "🚫 هیچ سفارش واقعی ثبت نمی‌شود.",
        "🔔 @crypto_digest_ir"
    ])

def maybe_send_daily_summary(state, now_ms, sender, token, channel):
    local_now=datetime.fromtimestamp(now_ms/1000,timezone.utc).astimezone(ZoneInfo(os.getenv("HTMA_REPORT_TIMEZONE","Asia/Yerevan")))
    report_date=local_now.date().isoformat()
    if local_now.hour*60+local_now.minute < 23*60+55 or state.get("daily_report_date")==report_date:
        return False
    sender(token,channel,daily_summary_message(state,report_date))
    state["daily_report_date"]=report_date
    return True


def save_state(s,path=STATE_PATH):
    path.parent.mkdir(parents=True,exist_ok=True); s["updated_at"]=datetime.now(timezone.utc).isoformat()
    tmp=path.with_suffix(path.suffix+".tmp"); tmp.write_text(json.dumps(s,ensure_ascii=False,indent=2),encoding="utf-8"); tmp.replace(path)

def price(x): return f"{float(x):,.10f}".rstrip("0").rstrip(".")
def touch(c,d,l,stop=False): return c["low"]<=l if d=="LONG" and stop else c["high"]>=l if d=="SHORT" and stop else c["high"]>=l if d=="LONG" else c["low"]<=l
def stop_fill(c,d,s): return min(float(s),float(c["open"])) if d=="LONG" else max(float(s),float(c["open"]))
def r_at(p,x): return (float(x)-p["entry"])*(1 if p["direction"]=="LONG" else -1)/p["risk_distance"]
def header(p):
    trace_id=p.get("trace_id") or p["trade_id"]
    direction_icon="🟢" if p["direction"]=="LONG" else "🔴"
    direction_label="لانگ / خرید" if p["direction"]=="LONG" else "شورت / فروش"
    return [
        f"🪙 <b>{p['symbol'].upper().replace('_','/')}</b>  {direction_icon} <b>{direction_label}</b>",
        f"⏱ تایم‌فریم: <b>{p['timeframe']}</b>",
        f"🆔 کد پیگیری: <code>{trace_id}</code>"
    ]

def final_message(p,x,reason,c):
    p["realized_r"]+=p["remaining_fraction"]*r_at(p,x); p["remaining_fraction"]=0
    pnl=p["realized_r"]*EQUITY*RISK_FRACTION
    outcome="سود" if p["realized_r"]>0 else "زیان" if p["realized_r"]<0 else "سر به سر"
    icon="🏆" if p["realized_r"]>0 else "🛑" if p["realized_r"]<0 else "⚖️"
    return "\n".join([
        f"{icon} <b>جمع‌بندی نهایی موقعیت | HTMA</b>",
        "━━━━━━━━━━━━━━━━━━",
        *header(p),
        f"🎬 ورود: <code>{price(p['entry'])}</code>",
        f"🏁 خروج: <code>{price(x)}</code>",
        f"📌 دلیل خروج: <b>{reason}</b>",
        f"🎯 اهداف لمس‌شده: <b>{', '.join(p['milestones']) or 'هیچ‌کدام'}</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"📈 نتیجه: <b>{outcome} | {p['realized_r']:+.3f}R</b>",
        f"💵 برآورد سود/زیان: <b>{pnl:+.2f} USD</b>",
        f"🛡 ریسک اولیه مرجع: {EQUITY*RISK_FRACTION:.2f} USD",
        f"⌛ مدت پیگیری: {max(0,int(c['timestamp_ms'])-p['entry_ts'])//3600000} ساعت",
        "🧪 هزینه‌ها کسر نشده‌اند؛ این موقعیت شبیه‌سازی است.",
        "🚫 هیچ معامله واقعی اجرا نشده است.",
        "🔔 @crypto_digest_ir"
    ])

def status_message(p,m,c):
    event=str(m)
    if "TP1" in event: icon="🥇"
    elif "TP2" in event: icon="🥈"
    elif "TP3" in event: icon="🥉"
    else: icon="🔔"
    return "\n".join([
        f"{icon} <b>آپدیت موقعیت | HTMA</b>",
        "━━━━━━━━━━━━━━━━━━",
        *header(p),
        f"📣 <b>{event}</b>",
        f"💹 قیمت بسته‌شدن کندل: <code>{price(c['close'])}</code>",
        f"🛡 استاپ فعال از کندل بعد: <code>{price(p['active_stop'])}</code>",
        "🎯 <b>نقشه اهداف</b>",
        f"1️⃣ <code>{price(p['targets'][0])}</code>   2️⃣ <code>{price(p['targets'][1])}</code>   3️⃣ <code>{price(p['targets'][2])}</code>",
        f"📊 سود تحقق‌یافته تا این لحظه: <b>{p['realized_r']:+.3f}R</b>",
        "🧪 موقعیت شبیه‌سازی‌شده است؛ سفارش واقعی ثبت نشده."
    ])

def create_position(sym,tf,sig):
    d=sig["direction"]; sign=1 if d=="LONG" else -1; e=float(sig["entry"]); risk=float(sig["risk_distance"])
    stamp=int(sig["timestamp_ms"])
    trace_id=f"HTMA-{sym.upper().replace('_','')}-{tf.upper()}-{d}-{stamp}"
    return {"trade_id":f"{sym}:{tf}:{stamp}","trace_id":trace_id,"signal_id":trace_id,"symbol":sym,"timeframe":tf,"direction":d,"entry":e,"entry_ts":int(sig["timestamp_ms"]),"risk_distance":risk,"active_stop":float(sig["sl"]),"active_stop_stage":"SL","targets":[e+sign*risk*r for r in TARGET_R],"next_target_index":0,"remaining_fraction":1.0,"realized_r":0.0,"milestones":[],"last_processed_candle_ts":int(sig["timestamp_ms"]),"closed":False}

def advance(p,candles,tf):
    msgs=[]; step=INTERVAL_MS[tf]; last=int(p["last_processed_candle_ts"])
    for c in [x for x in candles if int(x["timestamp_ms"])>last]:
        ts=int(c["timestamp_ms"])
        if ts-last!=step: raise RuntimeError(f"candle_gap:{last}->{ts}")
        d=p["direction"]; stop=float(p["active_stop"]); i=int(p["next_target_index"])
        stop_hit=touch(c,d,stop,True)
        target_hit=i<3 and touch(c,d,float(p["targets"][i]))
        if stop_hit:
            fill=stop_fill(c,d,stop); stage=p.get("active_stop_stage","SL"); reason={"SL":"حد ضرر اولیه","BE":"استاپ سربه‌سر پس از TP1","TP1":"استاپ روی TP1 پس از TP2"}.get(stage,"حد ضرر");
            if target_hit: reason += " (برخورد هم‌زمان؛ استاپ مقدم)";
            msgs.append(final_message(p,fill,reason,c)); p.update(closed=True,exit_ts=ts,exit_price=fill,exit_reason="SL"); p["last_processed_candle_ts"]=ts; return msgs,True
        while i<3 and touch(c,d,float(p["targets"][i])):
            level=float(p["targets"][i]); p["realized_r"]+=ALLOC[i]*TARGET_R[i]; p["remaining_fraction"]=max(0,p["remaining_fraction"]-ALLOC[i]); p["milestones"].append(f"TP{i+1}"); i+=1; p["next_target_index"]=i
            if i==1:
                p["active_stop"]=p["entry"]; p["active_stop_stage"]="BE"; msgs.append(status_message(p,"TP1 لمس شد؛ یک‌سوم فرضی بسته شد. استاپ از کندل بعد روی نقطه ورود.",c))
            elif i==2:
                p["active_stop"]=p["targets"][0]; p["active_stop_stage"]="TP1"; msgs.append(status_message(p,"TP2 لمس شد؛ یک‌سوم فرضی دیگر بسته شد. استاپ از کندل بعد روی TP1.",c))
            else:
                p["remaining_fraction"]=0; p.update(closed=True,exit_ts=ts,exit_price=level,exit_reason="TP3")
                pnl=p["realized_r"]*EQUITY*RISK_FRACTION
                msgs.append("\n".join(["🏁 <b>گزارش نهایی موقعیت HTMA [MarkitTick]</b>",*header(p),f"ورود: <code>{price(p['entry'])}</code> | خروج: <code>{price(level)}</code>","علت خروج: <b>TP3</b>",f"نتیجه: <b>{p['realized_r']:+.3f}R</b> | برآورد: <b>{pnl:+.2f} USD</b>","هزینه‌ها کسر نشده‌اند؛ موقعیت شبیه‌سازی است.","🆔 @crypto_digest_ir"]))
                p["last_processed_candle_ts"]=ts; return msgs,True
        p["last_processed_candle_ts"]=ts; last=ts
    return msgs,False

def entry_message(p,sig,now):
    card=format_signal(p["symbol"],p["timeframe"],sig,equity_usd=EQUITY,risk_fraction=RISK_FRACTION,leverage=LEVERAGE,now_ms=now)
    return "\n".join([
        "🚀 <b>فرصت جدید شناسایی شد!</b>",
        "━━━━━━━━━━━━━━━━━━",
        card,
        "━━━━━━━━━━━━━━━━━━",
        f"🆔 شناسه پیگیری: <code>{p.get('trace_id') or p['trade_id']}</code>",
        "🧭 <b>نحوه پیگیری موقعیت</b>",
        "🥉 خروج فرضی در سه پله مساوی: TP1 / TP2 / TP3",
        "🛡 پس از TP1، استاپ از کندل بعد به نقطه ورود منتقل می‌شود.",
        "🔒 پس از TP2، استاپ از کندل بعد روی TP1 قرار می‌گیرد.",
        "⚠️ در برخورد هم‌زمان هدف و استاپ در یک کندل، استاپ مقدم است.",
        "🧪 صرفاً هشدار و شبیه‌سازی پژوهشی است؛ سفارش واقعی اجرا نمی‌شود.",
        "🔔 @crypto_digest_ir"
    ])

def fetch_with_retry(fetcher,symbol,timeframe,limit):
    last_error=None
    for attempt in range(3):
        try: return fetcher(symbol,timeframe,limit)
        except Exception as exc:
            last_error=exc
            if attempt<2: __import__("time").sleep(1.0*(attempt+1))
    raise last_error

def run_cycle(timeframe=DEFAULT_TIMEFRAME,limit=50,state_path=STATE_PATH,now_ms=None,fetcher=fetch_candles,sender=_telegram_send):
    if timeframe not in INTERVAL_MS: raise ValueError("Unsupported timeframe")
    if os.getenv("HTMA_TELEGRAM_SEND_ENABLED","0").lower() not in {"1","true","yes","on"}: raise RuntimeError("Telegram sending disabled")
    token=os.getenv("BOT_TOKEN","").strip(); channel=os.getenv("CHANNEL_ID","").strip()
    if not token or not channel: raise RuntimeError("Missing BOT_TOKEN or CHANNEL_ID")
    now_ms=int(__import__("time").time()*1000) if now_ms is None else int(now_ms)
    symbols=UNIVERSE[:max(1,min(int(limit),len(UNIVERSE)))]; state=load_state(state_path); state.setdefault("symbols",{})
    migrated_positions=migrate_state(state)
    sent=opened=closed=detected=suppressed=0; errors=[]
    sent_ids=state["sent_signal_ids"]
    sent_id_set=set(str(x) for x in sent_ids)
    for sym in symbols:
        candidate=None
        try:
            candles=closed_candles(fetch_with_retry(fetcher,sym,timeframe,300),timeframe,now_ms); ok,why=validate_candles(candles,timeframe,now_ms)
            if not ok: raise RuntimeError(f"{why}; candles_received={len(candles)}; required=102; timeframe={timeframe}")
            calc=calculate(candles); slot=state["symbols"].setdefault(sym,{"last_signal_ts":0,"active":None,"history":[]})
            if slot.get("active"):
                msgs,done=advance(slot["active"],candles,timeframe)
                for msg in msgs:
                    sender(token,channel,msg,slot["active"].get("telegram_message_id"))
                    sent+=1
                if done:
                    slot["history"].append(slot["active"]); slot["history"]=slot["history"][-100:]; slot["active"]=None; closed+=1
            all_signals=calc.get("signals") or ([calc["latest_signal"]] if calc.get("latest_signal") else [])
            fresh=[]
            audit_ids={x.get("signal_id") for x in state.get("signal_audit",[]) if isinstance(x,dict)}
            for item in all_signals:
                stamp=int(item["timestamp_ms"])
                signal_id=f"HTMA-{sym.upper().replace('_','')}-{timeframe.upper()}-{item['direction']}-{stamp}"
                age=now_ms-(stamp+INTERVAL_MS[timeframe])
                if signal_id not in audit_ids:
                    detected+=1
                    if signal_id in sent_id_set: initial_status="already_sent"
                    elif age>INTERVAL_MS[timeframe]*1.5: initial_status="stale"
                    else: initial_status="detected"
                    audit_signal(state,signal_id,sym,timeframe,item["direction"],stamp,initial_status)
                    audit_ids.add(signal_id)
                if signal_id in sent_id_set:
                    suppressed+=1
                if signal_id not in sent_id_set and stamp>int(slot.get("last_signal_ts",0)) and 0<=age<=INTERVAL_MS[timeframe]*1.5:
                    fresh.append((stamp,signal_id,item))
            if slot.get("active") is not None:
                for stamp,signal_id,item in fresh:
                    audit_signal(state,signal_id,sym,timeframe,item["direction"],stamp,"blocked_open_position",
                                 f"Active position {slot['active'].get('trace_id') or slot['active'].get('trade_id')}")
                    suppressed+=1
            elif fresh:
                fresh.sort(key=lambda x:x[0])
                for stamp,signal_id,item in fresh[:-1]:
                    audit_signal(state,signal_id,sym,timeframe,item["direction"],stamp,"superseded_by_newer_signal")
                    suppressed+=1
                stamp,signal_id,sig=fresh[-1]
                candidate={"signal_id":signal_id,"symbol":sym,"direction":sig["direction"],"stamp":stamp}
                p=create_position(sym,timeframe,sig); p["trace_id"]=signal_id; p["signal_id"]=signal_id
                recovered=stamp!=int(candles[-1]["timestamp_ms"])
                audit_signal(state,signal_id,sym,timeframe,sig["direction"],stamp,"delivery_pending",
                             "Recovered from recent closed-candle history." if recovered else None)
                delivery=sender(token,channel,entry_message(p,sig,now_ms))
                if isinstance(delivery,dict):
                    message=delivery.get("result") or {}
                    if isinstance(message,dict) and message.get("message_id") is not None:
                        p["telegram_message_id"]=int(message["message_id"])
                sent_id_set.add(signal_id); sent_ids.append(signal_id); sent_ids[:]=sent_ids[-5000:]
                audit_signal(state,signal_id,sym,timeframe,sig["direction"],stamp,"sent",
                             "Recovered from recent closed-candle history." if recovered else None)
                slot["active"]=p; slot["last_signal_ts"]=stamp; opened+=1; sent+=1
        except Exception as e:
            if candidate:
                audit_signal(state,candidate["signal_id"],sym,timeframe,candidate["direction"],candidate["stamp"],
                             "delivery_error",f"{type(e).__name__}: {str(e)[:160]}")
            errors.append({"symbol":sym,"error":f"{type(e).__name__}: {str(e)[:160]}"})
    daily_report_sent=maybe_send_daily_summary(state,now_ms,sender,token,channel)
    if daily_report_sent: sent+=1
    save_state(state,state_path)
    return {"timeframe":timeframe,"universe_requested":len(symbols),"symbols_processed":len(symbols)-len(errors),
            "signals_detected":detected,"signals_suppressed":suppressed,"legacy_positions_migrated":migrated_positions,"daily_report_sent":daily_report_sent,
            "signals_opened":opened,"positions_closed":closed,"telegram_messages_sent":sent,
            "active_positions":sum(bool(x.get("active")) for x in state["symbols"].values()),"errors":errors}

def main():
    import argparse
    a=argparse.ArgumentParser(); a.add_argument("--timeframe",choices=sorted(INTERVAL_MS),default="1h"); a.add_argument("--limit",type=int,default=50); args=a.parse_args()
    report=run_cycle(args.timeframe,args.limit); print(json.dumps(report,ensure_ascii=False,indent=2))
    if report["symbols_processed"]==0: raise SystemExit("No symbols processed")
if __name__=="__main__": main()
