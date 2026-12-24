"""Per-symbol BOSWaves signal lifecycle tracker. No order execution."""
from __future__ import annotations
import argparse, json, os, time, copy, fcntl
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from supertrend_extensions import fetch_candles, calculate, select_top_performers, _telegram_request, _format_price, INTERVAL_MS

STATE = Path("data/boswaves_signal_tracker.json")
TZ = ZoneInfo("Asia/Yerevan")

def load():
    if not STATE.exists():
        return {"schema_version":2,"symbols":{},"history":[],"outbox":[]}
    try:
        x=json.loads(STATE.read_text(encoding="utf-8"))
        if not isinstance(x,dict) or not isinstance(x.get("symbols",{}),dict):
            raise ValueError("invalid lifecycle state shape")
        x.setdefault("schema_version",2); x.setdefault("symbols",{}); x.setdefault("history",[]); x.setdefault("outbox",[])
        return x
    except (OSError, ValueError) as exc:
        backup=STATE.with_suffix(".bak")
        if backup.exists():
            try:
                x=json.loads(backup.read_text(encoding="utf-8"))
                if isinstance(x,dict) and isinstance(x.get("symbols",{}),dict):
                    x.setdefault("schema_version",2); x.setdefault("history",[]); x.setdefault("outbox",[])
                    print("WARNING: recovered lifecycle state from backup")
                    return x
            except (OSError, ValueError):
                pass
        raise RuntimeError(f"Lifecycle state is corrupt and no valid backup exists; refusing to reset: {exc}") from exc

def save(s):
    STATE.parent.mkdir(parents=True,exist_ok=True)
    tmp=STATE.with_suffix(".tmp")
    payload=json.dumps(s,ensure_ascii=False,indent=2)
    tmp.write_text(payload,encoding="utf-8")
    if STATE.exists():
        backup=STATE.with_suffix(".bak.tmp")
        backup.write_text(STATE.read_text(encoding="utf-8"),encoding="utf-8")
        backup.replace(STATE.with_suffix(".bak"))
    tmp.replace(STATE)

def send(text, reply_to_message_id=None):
    token=os.getenv("BOT_TOKEN","").strip(); chat=os.getenv("CHANNEL_ID","").strip()
    if not token or not chat: raise RuntimeError("BOT_TOKEN/CHANNEL_ID missing")
    payload={"chat_id":chat,"text":text,"parse_mode":"HTML","disable_web_page_preview":True}
    if reply_to_message_id is not None:
        payload["reply_parameters"]={"message_id":int(reply_to_message_id),"allow_sending_without_reply":True}
    return _telegram_request(token,payload)

def stop_after_target(trade, target_index):
    """Return the stop level activated from the next candle after a target fill."""
    idx=int(target_index)
    candidate=float(trade["entry"]) if idx==1 else next(
        float(t["price"]) for t in trade["targets"] if int(t["index"])==idx-1
    )
    current=float(trade["stop"])
    return max(current,candidate) if trade["direction"]=="bullish" else min(current,candidate)


def closed_monitor_candles(candles, now_ms, after_ms=0):
    """Return closed 5m bars strictly after the last processed/entry timestamp."""
    step=INTERVAL_MS["5m"]
    return [c for c in candles if int(c["timestamp_ms"]) > int(after_ms)
            and int(c["timestamp_ms"])+step <= int(now_ms)]


def queue_lifecycle(state, trade, message):
    """Persist lifecycle alert before delivery; retry on later cycles if Telegram fails."""
    outbox=state.setdefault("outbox",[])
    event_id=f"{trade['id']}:{len(outbox)}:{abs(hash(message))}"
    if not any(x.get("event_id")==event_id for x in outbox if isinstance(x,dict)):
        outbox.append({"event_id":event_id,"trade_id":trade["id"],"text":message,
                       "reply_to_message_id":trade.get("telegram_message_id")})
        save(state)


def flush_outbox(state):
    delivered=0
    outbox=state.setdefault("outbox",[])
    for event in list(outbox):
        payload={"chat_id":os.getenv("CHANNEL_ID","").strip(),"text":event["text"],
                 "parse_mode":"HTML","disable_web_page_preview":True}
        if event.get("reply_to_message_id") is not None:
            payload["reply_parameters"]={"message_id":int(event["reply_to_message_id"]),
                                         "allow_sending_without_reply":True}
        _telegram_request(os.getenv("BOT_TOKEN","").strip(),payload)
        outbox.remove(event)
        save(state)
        delivered+=1
    return delivered


def track():
    state=load(); book=state.setdefault("symbols",{}); history=state.setdefault("history",[])
    universe=select_top_performers(40)
    symbols={x["symbol"] for x in universe}
    symbols.update(k for k,v in book.items() if isinstance(v,dict) and v.get("status")=="open")
    now=int(time.time()*1000); interval="15m"; step=INTERVAL_MS[interval]
    monitor_interval="5m"; monitor_step=INTERVAL_MS[monitor_interval]
    radar_path=Path("data/boswaves_telegram_state.json")
    radar_state=json.loads(radar_path.read_text(encoding="utf-8")) if radar_path.exists() else {}
    sent=0; errors=[]
    for sym in sorted(symbols):
        try:
            candles=fetch_candles(sym,interval,300)
            closed=[c for c in candles if c["timestamp_ms"]+step<=now]
            if len(closed)<102: continue
            last=closed[-1]
            if now-(int(last["timestamp_ms"])+step)>2*step:
                raise RuntimeError("stale closed-candle feed; skipping state advancement")
            calc=calculate(closed); item=book.setdefault(sym,{})
            monitor_raw=fetch_candles(sym,monitor_interval,500)
            monitor_closed=closed_monitor_candles(monitor_raw,now)
            if monitor_closed and now-(monitor_closed[-1]["timestamp_ms"]+monitor_step)>2*monitor_step:
                raise RuntimeError("stale 5m position-monitor feed; skipping lifecycle advancement")
            latest=next((f for f in reversed(calc["flips"]) if f["timestamp_ms"]==last["timestamp_ms"]),None)
            # On first observation, establish a watermark; never replay historical flips.
            if "watermark_ms" not in item:
                item["watermark_ms"]=last["timestamp_ms"]
            elif latest and latest["timestamp_ms"]>int(item["watermark_ms"]):
                # Only one active signal per symbol. A confirmed opposite flip closes the old one.
                if item.get("status")=="open":
                    item["status"]="closed"; item["exit_reason"]="reversal"; item["closed_at_ms"]=last["timestamp_ms"]; history.append(copy.deepcopy(item))
                stop=latest.get("stop_line")
                entry=float(latest["flip_price"]); direction=latest["direction"]
                valid=stop is not None and ((direction=="bullish" and float(stop)<entry) or (direction=="bearish" and float(stop)>entry))
                if valid and latest.get("targets"):
                    trade={"id":f"{sym}:{latest['timestamp_ms']}","symbol":sym,"direction":direction,
                           "entry":entry,"stop":float(stop),"initial_stop":float(stop),"initial_risk":abs(entry-float(stop)),"stop_stage":0,"targets":[{"index":int(t["index"]),"price":float(t["price"]),"hit":False} for t in latest["targets"]],
                           "status":"open","opened_at_ms":latest["timestamp_ms"],"last_checked_ms":latest["timestamp_ms"]+step,
                           "tp_hits":[],"timeframe":interval}
                    delivery=radar_state.get(sym,{}) if isinstance(radar_state,dict) else {}
                    delivery=delivery.get("last_signal_delivery",{}) if isinstance(delivery,dict) else {}
                    if delivery.get("trade_id")==trade["id"] and delivery.get("telegram_message_id"):
                        trade["telegram_message_id"]=int(delivery["telegram_message_id"])
                    item.update(trade)
                    side="LONG 🟢" if direction=="bullish" else "SHORT 🔴"
                    tps="\n".join(f"TP{x['index']}: <code>{_format_price(x['price'])}</code>" for x in trade["targets"])
                    # The radar workflow sends the unique signal message with this same ID.
                    # This tracker only sends later TP/SL lifecycle updates to avoid duplicates.
                item["watermark_ms"]=latest["timestamp_ms"]
            # Evaluate every closed candle after entry, oldest to newest.
            if item.get("status")=="open":
                entry_ts=int(item["opened_at_ms"])
                for c in closed_monitor_candles(monitor_closed,now,max(entry_ts,int(item.get("last_checked_ms",entry_ts)))):
                    ts=int(c["timestamp_ms"])
                    long=item["direction"]=="bullish"
                    sl_hit=(c["low"]<=item["stop"]) if long else (c["high"]>=item["stop"])
                    touched=[t for t in item["targets"] if not t["hit"] and ((c["high"]>=t["price"]) if long else (c["low"]<=t["price"]))]
                    # Conservative intrabar ambiguity: stop wins over all targets.
                    if sl_hit:
                        item["status"]="closed"; item["exit_reason"]="SL"
                        open_price=float(c.get("open",item["stop"]))
                        item["exit_price"]=min(float(item["stop"]),open_price) if long else max(float(item["stop"]),open_price)
                        item["closed_at_ms"]=ts
                        item["post_sl_watch_until_ms"]=ts + 24 * 60 * 60 * 1000
                        item["post_sl_checked_through_ms"]=ts
                        history.append(copy.deepcopy(item))
                        queue_lifecycle(state,item,f"━━━━━━━━━━━━━━━━━━\n🛑 <b>{sym.replace('_','/')} | حد ضرر فعال شد</b>\nشناسه سیگنال: <code>{item['id']}</code>\nقیمت خروج: <code>{_format_price(item['stop'])}</code>\n━━━━━━━━━━━━━━━━━━")
                        sent+=1; item["last_checked_ms"]=ts+monitor_step; break
                    # Target fills are confirmed on candle close. The stop update applies
                    # from the NEXT candle; OHLC cannot establish intrabar ordering.
                    for t in touched:
                        t["hit"]=True; t["hit_at_ms"]=ts; item.setdefault("tp_hits",[]).append(t["index"])
                        idx=int(t["index"])
                        new_stop=stop_after_target(item,idx)
                        moved=abs(new_stop-float(item["stop"]))>1e-12
                        if moved:
                            item["stop"]=new_stop; item["stop_stage"]=max(int(item.get("stop_stage",0)),idx)
                        management=("\n🔒 حد ضرر از کندل بعدی به نقطه ورود منتقل شد." if idx==1 and moved else
                                    f"\n🔒 حد ضرر از کندل بعدی به TP{idx-1} منتقل شد." if moved else "")
                        queue_lifecycle(state,item,f"━━━━━━━━━━━━━━━━━━\n🎯 <b>{sym.replace('_','/')} | TP{idx} لمس شد</b>\nشناسه سیگنال: <code>{item['id']}</code>\nقیمت هدف: <code>{_format_price(t['price'])}</code>{management}\nحد ضرر جدید: <code>{_format_price(item['stop'])}</code>\n━━━━━━━━━━━━━━━━━━")
                        sent+=1
                    item["last_checked_ms"]=ts
                    if all(t["hit"] for t in item["targets"]):
                        item["status"]="closed"; item["exit_reason"]="TP4"; item["exit_price"]=item["targets"][-1]["price"]; item["closed_at_ms"]=ts; history.append(copy.deepcopy(item))
                        queue_lifecycle(state,item,f"🏁 <b>{sym.replace('_','/')} | همه اهداف لمس شدند</b>")
                        sent+=1; break
            # Shadow-monitor an SL exit for 24h. This does not reopen the trade or
            # change its recorded result; it only measures whether price later reached
            # a planned TP after the stop had already closed the signal.
            if item.get("status")=="closed" and item.get("exit_reason")=="SL" and not item.get("post_sl_recovery_tp"):
                checked=int(item.get("post_sl_checked_through_ms",item.get("closed_at_ms",0)))
                until=int(item.get("post_sl_watch_until_ms",checked))
                long=item.get("direction")=="bullish"
                for c in closed:
                    ts=int(c["timestamp_ms"])
                    if ts<=checked or ts>until: continue
                    recovered=next((t for t in item.get("targets",[])
                                    if (c["high"]>=t["price"] if long else c["low"]<=t["price"])),None)
                    if recovered:
                        item["post_sl_recovery_tp"]=int(recovered["index"])
                        item["post_sl_recovery_at_ms"]=ts
                        for saved in reversed(history):
                            if saved.get("id")==item.get("id"):
                                saved["post_sl_recovery_tp"]=int(recovered["index"])
                                saved["post_sl_recovery_at_ms"]=ts
                                break
                        break
                    item["post_sl_checked_through_ms"]=ts
                if int(last["timestamp_ms"])>=until:
                    item["post_sl_watch_complete"]=True
            item["watermark_ms"]=max(int(item.get("watermark_ms",0)),int(last["timestamp_ms"]))
        except Exception as e:
            errors.append({"symbol":sym,"error":str(e)[:200]})
    state["last_run_utc"]=datetime.now(timezone.utc).isoformat()
    save(state)
    flush_outbox(state)
    print(json.dumps({"tracked_symbols":len(symbols),"telegram_messages":sent,"errors":errors},ensure_ascii=False))

def daily_report():
    state=load(); now=datetime.now(TZ); day=now.date().isoformat()
    records=list(state.get("history",[]))
    records.extend(v for v in state.get("symbols",{}).values() if isinstance(v,dict) and v.get("opened_at_ms") and v.get("status")=="open")
    opened=closed=success=failed=partial_then_sl=still_open=post_sl_recovered=0; hit_counts=[0,0,0,0]; rows=[]
    for item in records:
        if not isinstance(item,dict) or not item.get("opened_at_ms"): continue
        local=datetime.fromtimestamp(item["opened_at_ms"]/1000,TZ).date().isoformat()
        if local!=day: continue
        opened+=1
        hits=item.get("tp_hits",[])
        if item.get("post_sl_recovery_tp"): post_sl_recovered+=1
        if item.get("status")=="open": still_open+=1
        else:
            closed+=1
            if item.get("exit_reason")=="TP4": success+=1
            elif item.get("exit_reason")=="SL" and hits: partial_then_sl+=1
            elif item.get("exit_reason")=="SL": failed+=1
        for n in hits:
            if 1<=int(n)<=4: hit_counts[int(n)-1]+=1
        rows.append(f"• {item.get('symbol','').replace('_','/')} — {item.get('direction','').upper()} — {item.get('status')} — {item.get('exit_reason','درحال پیگیری')} — TPها: {','.join(map(str,hits)) or 'هیچ'}" + (f" — بعد از SL تا TP{item['post_sl_recovery_tp']} برگشت" if item.get("post_sl_recovery_tp") else ""))
    text=(f"📊 <b>گزارش روزانه BOSWaves | {day}</b>\n"
          f"سیگنال‌های امروز: <b>{opened}</b>\nبسته‌شده: {closed}\nموفق کامل (TP4): {success}\nSL پیش از هر TP: {failed}\nTP جزئی سپس SL: {partial_then_sl}\nباز: {still_open}\n"
          f"بعد از SL قیمت به TP برگشت: {post_sl_recovered}\n"
          f"برخورد TP1 تا TP4: {' / '.join(map(str,hit_counts))}\n\n"
          + ("\n".join(rows[:35]) if rows else "امروز سیگنال جدیدی ثبت نشده است."))
    send(text)
    print(json.dumps({"date":day,"signals":opened,"closed":closed,"tp4_success":success,"sl_before_tp":failed,"partial_then_sl":partial_then_sl,"open":still_open,"post_sl_recovered":post_sl_recovered}))

if __name__=="__main__":
    p=argparse.ArgumentParser(); p.add_argument("--daily-report",action="store_true"); a=p.parse_args()
    lock_path=STATE.with_suffix(".lock")
    lock_path.parent.mkdir(parents=True,exist_ok=True)
    with lock_path.open("w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        daily_report() if a.daily_report else track()
