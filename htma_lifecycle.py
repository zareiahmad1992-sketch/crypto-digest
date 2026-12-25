#!/usr/bin/env python3
"""HTMA Telegram signals and simulated position lifecycle; no exchange orders."""
from __future__ import annotations
import json, os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from htma_markittick import CORE_SYMBOLS, DEFAULT_TIMEFRAME, INTERVAL_MS, _telegram_send, calculate, fetch_candles, fetch_contract_symbols, normalize_contract_symbol, format_signal, closed_candles, validate_candles
from htma_short_trend_macd import short_trend_macd_confirmed

# XT lists SHIB's USDT-M perpetual as 1000SHIBUSDT. TONUSDT and ZETAUSDT
# were officially delisted, so they are intentionally not scanned.
EXTRA_SYMBOLS = ["1000shib_usdt","wif_usdt","sei_usdt","tia_usdt","jup_usdt","strk_usdt","zro_usdt","ena_usdt","pendle_usdt","mnt_usdt","ondo_usdt","fet_usdt","grt_usdt","sand_usdt","mana_usdt","ldo_usdt"]
UNIVERSE = list(dict.fromkeys(CORE_SYMBOLS + EXTRA_SYMBOLS))
STATE_PATH = Path("data/htma_position_state.json")
EQUITY = float(os.getenv("ACCOUNT_EQUITY_USD","200"))
RISK_FRACTION = float(os.getenv("HTMA_RISK_FRACTION","0.01"))
LEVERAGE = int(os.getenv("TARGET_LEVERAGE","10"))
# Conservative round-trip execution model; applied to each exited fraction.
FEE_RATE = max(0.0, float(os.getenv("HTMA_FEE_RATE","0.0005")))
SLIPPAGE_RATE = max(0.0, float(os.getenv("HTMA_SLIPPAGE_RATE","0.0003")))
DAILY_LOSS_LIMIT_R = max(0.0, float(os.getenv("HTMA_DAILY_LOSS_LIMIT_R","3.0")))
ALLOW_SHORTS = os.getenv("HTMA_ALLOW_SHORTS","0").strip().lower() in {"1","true","yes","on"}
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
    prefix = "HTMA-TM" if position.get("strategy") == "TREND_MACD" else "HTMA"
    return f"{prefix}-{symbol.upper().replace('_','')}-{timeframe.upper()}-{direction}-{stamp}"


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


def audit_signal(state,signal_id,symbol,timeframe,direction,stamp,status,detail=None,strategy=None):
    audit=state.setdefault("signal_audit",[])
    if not isinstance(audit,list): raise RuntimeError("Invalid signal_audit state; refusing to reset")
    record=next((x for x in audit if x.get("signal_id")==signal_id),None)
    if record is None:
        record={"signal_id":signal_id,"symbol":symbol,"timeframe":timeframe,
                "direction":direction,"candle_timestamp_ms":int(stamp)}
        audit.append(record)
    if strategy:
        record["strategy"] = strategy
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
        if item.get("status")=="sent" and (str(item.get("direction","")).upper()!="SHORT" or item.get("strategy")=="TREND_MACD"):
            stamp=int(item.get("delivered_at_ms") or item.get("candle_timestamp_ms") or 0)
            if stamp and datetime.fromtimestamp(stamp/1000,timezone.utc).astimezone(ZoneInfo("Asia/Yerevan")).date().isoformat()==local_date:
                sent_today.append(item)
    closed=[]
    by_symbol={}
    for symbol,slot in state.get("symbols",{}).items():
        for p in slot.get("history",[]):
            if str(p.get("direction","")).upper() == "SHORT" and p.get("strategy") != "TREND_MACD":
                continue
            stamp=int(p.get("exit_ts") or 0)
            if stamp and datetime.fromtimestamp(stamp/1000,timezone.utc).astimezone(ZoneInfo("Asia/Yerevan")).date().isoformat()==local_date:
                closed.append(p)
                stats=by_symbol.setdefault(symbol,{"trades":0,"wins":0,"losses":0,"net_r":0.0})
                realized=float(p.get("realized_r",0))
                stats["trades"]+=1
                stats["wins"]+=int(realized>0)
                stats["losses"]+=int(realized<0)
                stats["net_r"]+=realized
    wins=sum(float(p.get("realized_r",0))>0 for p in closed)
    losses=sum(float(p.get("realized_r",0))<0 for p in closed)
    net_r=sum(float(p.get("realized_r",0)) for p in closed)
    active=sum(bool(slot.get("active")) and (str(slot["active"].get("direction","")).upper()!="SHORT"
               or slot["active"].get("strategy")=="TREND_MACD")
               for slot in state.get("symbols",{}).values())
    profitable=sorted(((symbol,stats) for symbol,stats in by_symbol.items() if stats["net_r"]>0),
                      key=lambda item:(item[1]["net_r"],item[1]["trades"]),reverse=True)[:5]
    result_icon="🟢" if net_r>0 else "🔴" if net_r<0 else "⚪"
    lines=[
        "🌙 <b>گزارش روزانه HTMA | جمع‌بندی پایان روز</b>",
        f"📅 <b>{local_date}</b>  ·  منطقه زمانی: Yerevan",
        "━━━━━━━━━━━━━━━━━━",
        "📨 <b>فعالیت امروز</b>",
        f"⚡ سیگنال‌های ارسال‌شده: <b>{len(sent_today)}</b>",
        f"📦 موقعیت‌های بسته‌شده: <b>{len(closed)}</b>",
        f"🟢 سودده: <b>{wins}</b>   🔴 زیان‌ده: <b>{losses}</b>",
        f"{result_icon} خالص نتیجه: <b>{net_r:+.3f}R</b>  |  برآورد: <b>{net_r*EQUITY*RISK_FRACTION:+.2f} USD</b>",
        "━━━━━━━━━━━━━━━━━━",
        "🏆 <b>ارزهای سودده امروز (بر اساس R تحقق‌یافته)</b>"
    ]
    if profitable:
        for symbol,stats in profitable:
            coin=str(symbol).upper().replace("_USDT","").replace("_","/")
            medal=" 🏅" if is_backtest_highlight(symbol) else ""
            lines.append(f"• {medal} <b>#{coin}</b>  <b>{stats['net_r']:+.3f}R</b>  |  {stats['trades']} معامله · {stats['wins']} برد / {stats['losses']} باخت")
    else:
        lines.append("ℹ️ امروز ارز با نتیجه خالص مثبت از معاملات بسته‌شده ثبت نشد.")
    profiles=state.get("strong_performer_profiles",{})
    if profiles:
        lines.extend(["━━━━━━━━━━━━━━━━━━","🏆 <b>Strong Performerهای تاریخچه</b>"])
        for symbol,stats in sorted(profiles.items(),key=lambda item:item[1]["net_r"],reverse=True)[:8]:
            coin=str(symbol).upper().replace("_USDT","").replace("_","/")
            lines.append(f"🏆 <b>#{coin}</b>  {stats['net_r']:+.2f}R | {stats['trades']} معامله | WR {stats['win_rate']*100:.0f}% | PF {stats['profit_factor']:.2f}")
    lines.extend([
        f"🧭 موقعیت‌های در حال پیگیری: <b>{active}</b>",
        "━━━━━━━━━━━━━━━━━━",
        "🧪 کارمزد و لغزش برآوردی از R کسر شده‌اند؛ Funding و تفاوت اجرای واقعی لحاظ نشده‌اند.",
        "🚫 هیچ سفارش واقعی ثبت نمی‌شود.",
        "🔔 @crypto_digest_ir"
    ])
    return "\n".join(lines)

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

def enqueue_notification(state, notification_id, kind, text, symbol=None, trade_id=None,
                         signal_id=None, reply_to_message_id=None):
    """Persist a Telegram notification before attempting delivery."""
    outbox=state.setdefault("notification_outbox",[])
    if not isinstance(outbox,list):
        raise RuntimeError("Invalid notification_outbox state; refusing to reset")
    if any(x.get("notification_id")==notification_id for x in outbox if isinstance(x,dict)):
        return False
    outbox.append({
        "notification_id":str(notification_id),"kind":str(kind),"text":str(text),
        "symbol":symbol,"trade_id":trade_id,"signal_id":signal_id,
        "reply_to_message_id":reply_to_message_id,"attempts":0,
        "last_error":None,
        "created_at":datetime.now(timezone.utc).isoformat()
    })
    return True


def is_short_trade(state, trade_id):
    """Identify a SHORT position in active or archived state without exposing it publicly."""
    if not trade_id:
        return False
    for slot in state.get("symbols", {}).values():
        if not isinstance(slot, dict):
            continue
        active = slot.get("active")
        if isinstance(active, dict) and active.get("trade_id") == trade_id:
            return str(active.get("direction", "")).upper() == "SHORT" and active.get("strategy") != "TREND_MACD"
        for position in slot.get("history", []):
            if isinstance(position, dict) and position.get("trade_id") == trade_id:
                return str(position.get("direction", "")).upper() == "SHORT" and position.get("strategy") != "TREND_MACD"
    return False


def flush_notification_outbox(state, sender, token, channel, state_path=STATE_PATH):
    """Deliver persisted notifications; failures remain queued for the next cycle.

    Delivery is at-least-once: if Telegram accepts a message but the response is
    lost before local persistence, a retry can produce a duplicate.
    """
    outbox=state.setdefault("notification_outbox",[])
    if not isinstance(outbox,list):
        raise RuntimeError("Invalid notification_outbox state; refusing to reset")
    delivered=0
    for item in list(outbox):
        if not isinstance(item,dict) or not item.get("notification_id"):
            raise RuntimeError("Invalid notification_outbox record; refusing to discard it")
        # SHORT positions remain fully monitored and archived, but their entry/lifecycle
        # notifications are private shadow records and must never reach Bit-Mahdi.
        if item.get("kind") in {"entry", "lifecycle"} and is_short_trade(state, item.get("trade_id")):
            state.setdefault("shadow_short_notifications", []).append({
                "notification_id": item["notification_id"],
                "kind": item.get("kind"),
                "symbol": item.get("symbol"),
                "trade_id": item.get("trade_id"),
                "suppressed_at": datetime.now(timezone.utc).isoformat(),
            })
            state["shadow_short_notifications"] = state["shadow_short_notifications"][-2000:]
            state["notification_outbox"] = [x for x in outbox if x.get("notification_id") != item["notification_id"]]
            outbox = state["notification_outbox"]
            save_state(state, state_path)
            continue
        try:
            response=sender(token,channel,item["text"],item.get("reply_to_message_id"))
        except Exception as exc:
            item["attempts"]=int(item.get("attempts",0))+1
            item["last_error"]=f"{type(exc).__name__}: {str(exc)[:200]}"
            item["last_attempt_at"]=datetime.now(timezone.utc).isoformat()
            save_state(state,state_path)
            continue
        result=response.get("result",{}) if isinstance(response,dict) else {}
        message_id=result.get("message_id") if isinstance(result,dict) else None
        if item.get("kind")=="entry" and message_id is not None:
            slot=state.get("symbols",{}).get(item.get("symbol"),{})
            active=slot.get("active") if isinstance(slot,dict) else None
            if isinstance(active,dict) and active.get("trade_id")==item.get("trade_id"):
                active["telegram_message_id"]=int(message_id)
        if item.get("signal_id"):
            for record in state.get("signal_audit",[]):
                if isinstance(record,dict) and record.get("signal_id")==item["signal_id"]:
                    record["status"]="sent"
                    record["delivered_at_ms"]=int(datetime.now(timezone.utc).timestamp()*1000)
                    break
        state["notification_outbox"]=[x for x in outbox if x.get("notification_id")!=item["notification_id"]]
        outbox=state["notification_outbox"]
        save_state(state,state_path)
        delivered+=1
    return delivered


def has_pending_position_notification(state, trade_id):
    """Keep position events ordered until all earlier alerts are delivered."""
    return any(isinstance(x,dict) and x.get("kind") in {"entry","lifecycle"}
               and x.get("trade_id")==trade_id
               for x in state.get("notification_outbox",[]))



def price(x): return f"{float(x):,.10f}".rstrip("0").rstrip(".")
def touch(c,d,l,stop=False): return c["low"]<=l if d=="LONG" and stop else c["high"]>=l if d=="SHORT" and stop else c["high"]>=l if d=="LONG" else c["low"]<=l
def stop_fill(c,d,s): return min(float(s),float(c["open"])) if d=="LONG" else max(float(s),float(c["open"]))
def r_at(p,x): return (float(x)-p["entry"])*(1 if p["direction"]=="LONG" else -1)/p["risk_distance"]

def execution_cost_r(p, exit_price, fraction):
    """Estimated entry+exit fee and slippage, expressed in initial-risk R."""
    qty = EQUITY * RISK_FRACTION / max(float(p["risk_distance"]), 1e-12)
    entry_notional = qty * float(p["entry"]) * fraction
    exit_notional = qty * float(exit_price) * fraction
    cost_usd = (entry_notional + exit_notional) * (FEE_RATE + SLIPPAGE_RATE)
    return cost_usd / max(EQUITY * RISK_FRACTION, 1e-12)

def daily_realized_r(state, now_ms):
    local_date = datetime.fromtimestamp(now_ms/1000, timezone.utc).astimezone(
        ZoneInfo(os.getenv("HTMA_REPORT_TIMEZONE","Asia/Yerevan"))).date().isoformat()
    total = 0.0
    for slot in state.get("symbols", {}).values():
        for position in slot.get("history", []):
            stamp = int(position.get("exit_ts") or 0)
            if stamp and datetime.fromtimestamp(stamp/1000, timezone.utc).astimezone(
                ZoneInfo(os.getenv("HTMA_REPORT_TIMEZONE","Asia/Yerevan"))).date().isoformat() == local_date:
                total += float(position.get("realized_r", 0.0))
    return total

# These symbols are temporarily hidden from NEW Bit-Mahdi entries based on the
# latest closed-trade review. Existing positions are still tracked to completion.
SUPPRESSED_SYMBOLS = {
    # Overall-negative symbols from the latest closed-trade report. A coin is
    # still eligible in a direction only when that direction independently
    # meets the strong-history gate below.
    "trx_usdt", "grt_usdt", "avax_usdt", "xrp_usdt",
    "mnt_usdt", "ena_usdt", "xlm_usdt", "ada_usdt",
    "bch_usdt", "sei_usdt", "dot_usdt", "bnb_usdt",
}
STRONG_PERFORMER_SYMBOLS = set()
STRONG_PERFORMER_DIRECTIONS = set()
DIRECTION_PERFORMANCE_PROFILES = {}


def passes_symbol_performance_gate(symbol, signal):
    """Apply legacy HTMA symbol gates only to the legacy strategy.

    Trend+MACD is an isolated SHORT strategy with its own research and must
    not inherit the legacy HTMA symbol/direction allowlist. Open-position,
    risk, dedupe and closed-candle gates remain shared.
    """
    if signal.get("strategy") == "TREND_MACD":
        return True
    direction = str(signal.get("direction", "")).upper()
    return symbol not in SUPPRESSED_SYMBOLS or is_backtest_highlight(symbol, direction)


def _performance_metrics(trades):
    values = [float(p.get("realized_r", 0.0)) for p in trades]
    wins = [r for r in values if r > 0]
    losses = [-r for r in values if r < 0]
    net = sum(values)
    gross_loss = sum(losses)
    pf = sum(wins) / gross_loss if gross_loss > 0 else (999.0 if wins else 0.0)
    return {"trades": len(trades), "wins": len(wins), "losses": len(losses),
            "win_rate": len(wins) / len(trades) if trades else 0.0,
            "profit_factor": pf, "avg_r": net / len(trades) if trades else 0.0,
            "net_r": net}


def _performance_tier(stats):
    """Conservative descriptive tiers from closed, fee-adjusted simulated trades."""
    n = int(stats.get("trades", 0))
    net_r = float(stats.get("net_r", 0.0))
    win_rate = float(stats.get("win_rate", 0.0))
    pf = float(stats.get("profit_factor", 0.0))
    avg_r = float(stats.get("avg_r", 0.0))
    if (n >= 3 and net_r > 0 and win_rate >= 0.60
            and pf >= 1.50 and avg_r >= 0.20):
        return "excellent"
    if (n >= 4 and net_r > 0 and win_rate >= 0.50
            and pf >= 1.20 and avg_r >= 0.10):
        return "good"
    if (n >= 3 and net_r > 0 and win_rate >= 0.50
            and pf >= 1.05 and avg_r >= 0.05):
        return "relative"
    return None


def refresh_performance_highlights(state):
    """Build strategy- and direction-specific tiers from closed realized history."""
    global STRONG_PERFORMER_SYMBOLS, STRONG_PERFORMER_DIRECTIONS
    global DIRECTION_PERFORMANCE_PROFILES
    profiles = {}
    legacy_directional = {}
    strategy_directional = {}
    direction_profiles = {}
    for symbol, slot in state.get("symbols", {}).items():
        trades = [p for p in slot.get("history", [])
                  if isinstance(p, dict) and p.get("closed") is True]
        legacy_trades = [p for p in trades
                         if str(p.get("strategy") or "HTMA_MARKITTICK") == "HTMA_MARKITTICK"]
        if len(legacy_trades) >= 5:
            stats = _performance_metrics(legacy_trades)
            if (stats["net_r"] > 0 and stats["win_rate"] >= 0.60
                    and stats["profit_factor"] >= 1.50 and stats["avg_r"] >= 0.20):
                profiles[symbol] = stats
        strategies = {str(p.get("strategy") or "HTMA_MARKITTICK") for p in trades}
        for strategy in strategies:
            strategy_trades = [p for p in trades
                               if str(p.get("strategy") or "HTMA_MARKITTICK") == strategy]
            for direction in ("LONG", "SHORT"):
                subset = [p for p in strategy_trades
                          if str(p.get("direction", "")).upper() == direction]
                if not subset:
                    continue
                stats = _performance_metrics(subset)
                tier = _performance_tier(stats)
                key = f"{symbol}:{strategy}:{direction}"
                direction_profiles[key] = {**stats, "tier": tier}
                # Preserve the original strong-only gate exactly; good/relative
                # labels are informational and never unlock a suppressed symbol.
                if (len(subset) >= 3 and stats["net_r"] > 0
                        and stats["win_rate"] >= 0.60
                        and stats["profit_factor"] >= 1.50
                        and stats["avg_r"] >= 0.20):
                    strategy_directional[key] = stats
                    if strategy == "HTMA_MARKITTICK":
                        # Preserve the established legacy state key for existing reports/tests.
                        legacy_directional[f"{symbol}:{direction}"] = stats
    STRONG_PERFORMER_SYMBOLS = set(profiles)
    STRONG_PERFORMER_DIRECTIONS = {
        (key.rsplit(":", 2)[0], key.rsplit(":", 1)[1], key.rsplit(":", 2)[1])
        for key in strategy_directional
    }
    DIRECTION_PERFORMANCE_PROFILES = direction_profiles
    state["strong_performer_profiles"] = profiles
    state["strong_performer_direction_profiles"] = legacy_directional
    state["strong_performer_strategy_direction_profiles"] = strategy_directional
    state["direction_performance_tier_profiles"] = direction_profiles
    return profiles

def is_backtest_highlight(symbol, direction=None, strategy="HTMA_MARKITTICK"):
    normalized = str(symbol or "").strip().lower().replace("/", "_")
    strategy = str(strategy or "HTMA_MARKITTICK")
    if direction:
        return (normalized, str(direction).upper(), strategy) in STRONG_PERFORMER_DIRECTIONS
    return any(sym == normalized and strat == strategy
               for sym, _, strat in STRONG_PERFORMER_DIRECTIONS)


def entry_trend_alignment(candles, signal, lookback=6):
    """Return prior closed-candle trend alignment at entry; never inspect the entry candle."""
    stamp = int(signal.get("timestamp_ms") or 0)
    index = next((i for i, candle in enumerate(candles)
                  if int(candle.get("timestamp_ms") or 0) == stamp), None)
    if index is None or index < lookback:
        return None
    prior = candles[index-lookback:index]
    sign = 1 if str(signal.get("direction", "")).upper() == "LONG" else -1
    return (float(prior[-1]["close"]) - float(prior[0]["close"])) * sign > 0


def _direction_profile(symbol, direction, strategy="HTMA_MARKITTICK"):
    normalized = str(symbol or "").strip().lower().replace("/", "_").replace("-", "_")
    strategy = str(strategy or "HTMA_MARKITTICK")
    direction = str(direction or "").strip().upper()
    return DIRECTION_PERFORMANCE_PROFILES.get(f"{normalized}:{strategy}:{direction}")


def _performance_badge(tier):
    return {
        "excellent": "🏆 عالی",
        "good": "🟢 خوب",
        "relative": "🟡 نسبتاً خوب",
    }.get(tier, "")


def direction_performance_label(symbol, direction, strategy="HTMA_MARKITTICK"):
    normalized = str(symbol or "").strip().lower().replace("/", "_").replace("-", "_")
    direction = str(direction or "").strip().upper()
    strategy = str(strategy or "HTMA_MARKITTICK")
    profile = _direction_profile(normalized, direction, strategy)
    strong_directions = {
        d for d in ("LONG", "SHORT")
        if is_backtest_highlight(normalized, d, strategy)
    }
    if strong_directions == {"LONG", "SHORT"}:
        return f"🏆 سابقه موفق این ارز در هر دو جهت LONG و SHORT ثبت شده؛ ارزیابی هر جهت مستقل است."
    if profile:
        trades = int(profile.get("trades", 0))
        tier = profile.get("tier")
        if tier:
            pf = float(profile.get("profit_factor", 0.0))
            pf_text = "∞" if pf >= 999 else f"{pf:.2f}"
            badge = _performance_badge(tier)
            tier_text = {"excellent": "عالی", "good": "خوب", "relative": "نسبتاً خوب"}[tier]
            sample_note = " · ⚠️ نمونه محدود" if trades < 5 else ""
            other_note = ""
            if direction in strong_directions:
                other = "SHORT" if direction == "LONG" else "LONG"
                other_note = f"؛ برای جهت {other} هنوز تأیید نشده"
            return (
                f"{badge} <b>عملکرد {tier_text} در {direction}</b> | "
                f"{trades} معامله بسته · WR {profile['win_rate']*100:.0f}% · "
                f"خالص {profile['net_r']:+.2f}R · PF {pf_text}{sample_note}{other_note}"
            )
        return (
            f"🧪 <b>در دوره ارزیابی {direction}</b> | سابقه کافی/قابل‌اتکا نیست؛ "
            f"فعلاً {trades} معامله بسته ثبت شده و معیار رتبه‌بندی پاس نشده است."
        )
    other = "SHORT" if direction == "LONG" else "LONG"
    other_profile = _direction_profile(normalized, other, strategy)
    if other_profile and other_profile.get("tier"):
        return (
            f"🧪 این ارز در {other} سابقه {_performance_badge(other_profile['tier'])} دارد؛ "
            f"اما عملکرد {direction} هنوز تأیید نشده و در حال ارزیابی است."
        )
    return f"🧪 سابقه کافی برای ارزیابی {direction} وجود ندارد؛ سیگنال در دوره ارزیابی است."


def header(p):
    trace_id=p.get("trace_id") or p["trade_id"]
    direction_icon="🟢" if p["direction"]=="LONG" else "🔴"
    direction_label="لانگ / خرید" if p["direction"]=="LONG" else "شورت / فروش"
    profile = _direction_profile(p.get("symbol"), p.get("direction"), p.get("strategy"))
    highlight_badge = f" {_performance_badge(profile.get('tier'))}" if profile and profile.get("tier") else ""
    if is_backtest_highlight(p.get("symbol"), p.get("direction"), p.get("strategy")):
        highlight_badge += " STRONG"
    strategy_line = "🧭 <b>مسیر مستقل SHORT | Trend + MACD</b>" if p.get("strategy") == "TREND_MACD" else "🧭 <b>HTMA MarkitTick</b>"
    return [
        f"🪙 <b>{p['symbol'].upper().replace('_','/')}</b>{highlight_badge}  {direction_icon} <b>{direction_label}</b>",
        strategy_line,
        f"⏱ تایم‌فریم: <b>{p['timeframe']}</b>",
        f"🆔 کد پیگیری: <code>{trace_id}</code>"
    ]

def stop_diagnostic(p, candle, prior_candles):
    ranges = [max(0.0, float(x["high"])-float(x["low"])) for x in prior_candles[-20:]]
    volumes = [float(x.get("volume",0) or 0) for x in prior_candles[-20:]]
    base_range = sorted(ranges)[len(ranges)//2] if ranges else 0.0
    base_volume = sorted(volumes)[len(volumes)//2] if volumes else 0.0
    current_range = max(0.0, float(candle["high"])-float(candle["low"]))
    range_ratio = current_range/base_range if base_range>0 else None
    volume_ratio = float(candle.get("volume",0) or 0)/base_volume if base_volume>0 else None
    sign = 1 if p["direction"]=="LONG" else -1
    recent = prior_candles[-6:]
    aligned = (float(recent[-1]["close"])-float(recent[0]["close"]))*sign>0 if len(recent)>=2 else None
    local = datetime.fromtimestamp(int(candle["timestamp_ms"])/1000,timezone.utc).astimezone(ZoneInfo("Asia/Yerevan"))
    tags=[]
    if range_ratio is not None and range_ratio>=2.5: tags.append("کندل خروج با دامنه غیرعادی")
    if volume_ratio is not None and volume_ratio>=2.0: tags.append("جهش حجم معاملات")
    if aligned is False: tags.append("روند ۶ کندل قبل با جهت معامله همسو نبود")
    if not tags: tags.append("نشانه واضحی از جهش دامنه/حجم در داده OHLCV دیده نشد")
    return {"range_ratio":range_ratio,"volume_ratio":volume_ratio,"aligned":aligned,"time":local.strftime("%Y-%m-%d %H:%M"),"tags":tags}


def final_message(p,x,reason,c,diagnostic=None):
    remaining = float(p["remaining_fraction"])
    p["realized_r"] += remaining*r_at(p,x) - execution_cost_r(p,x,remaining)
    p["execution_cost_r"] = float(p.get("execution_cost_r",0.0)) + execution_cost_r(p,x,remaining)
    p["remaining_fraction"]=0
    pnl=p["realized_r"]*EQUITY*RISK_FRACTION
    outcome="سود" if p["realized_r"]>0 else "زیان" if p["realized_r"]<0 else "سر به سر"
    icon="🏆" if p["realized_r"]>0 else "🛑" if p["realized_r"]<0 else "⚖️"
    diagnostic_lines=[]
    if diagnostic:
        diagnostic_lines=[
            "🔎 <b>بررسی اولیه علت SL</b>",
            f"🕒 زمان کندل به وقت ایروان: <b>{diagnostic['time']}</b>",
            (f"📏 دامنه کندل نسبت به میانه ۲۰ کندل قبل: <b>{diagnostic['range_ratio']:.2f}x</b>"
             if diagnostic.get("range_ratio") is not None else "📏 نسبت دامنه کندل: داده ناکافی"),
            (f"📊 حجم نسبت به میانه ۲۰ کندل قبل: <b>{diagnostic['volume_ratio']:.2f}x</b>"
             if diagnostic.get("volume_ratio") is not None else "📊 نسبت حجم: داده ناکافی"),
        ]
        diagnostic_lines.extend(f"• {tag}" for tag in diagnostic["tags"])
        diagnostic_lines.append("⚠️ جهش شبیه پامپ/دامپ فقط یک احتمال مبتنی بر OHLCV است؛ خبر یا دستکاری بازار بدون منبع خبری قابل تأیید نیست.")
    lines=[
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
    ]
    lines.extend(diagnostic_lines)
    lines.extend([
        "🧪 کارمزد و لغزش برآوردی کسر شده‌اند؛ Funding لحاظ نشده و این موقعیت شبیه‌سازی است.",
        "🚫 هیچ معامله واقعی اجرا نشده است.",
        "🔔 @crypto_digest_ir"
    ])
    return "\n".join(lines)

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

def create_position(sym,tf,sig,strategy="HTMA_MARKITTICK"):
    d=sig["direction"]; sign=1 if d=="LONG" else -1; e=float(sig["entry"]); risk=float(sig["risk_distance"])
    stamp=int(sig["timestamp_ms"])
    prefix="HTMA-TM" if strategy=="TREND_MACD" else "HTMA"
    trace_id=f"{prefix}-{sym.upper().replace('_','')}-{tf.upper()}-{d}-{stamp}"
    trade_id=f"{sym}:{tf}:{stamp}" + (":trend_macd" if strategy=="TREND_MACD" else "")
    return {"trade_id":trade_id,"trace_id":trace_id,"signal_id":trace_id,"symbol":sym,"timeframe":tf,"direction":d,"strategy":strategy,"entry":e,"entry_ts":int(sig["timestamp_ms"]),"risk_distance":risk,"active_stop":float(sig["sl"]),"active_stop_stage":"SL","targets":[e+sign*risk*r for r in TARGET_R],"next_target_index":0,"remaining_fraction":1.0,"realized_r":0.0,"milestones":[],"last_processed_candle_ts":int(sig["timestamp_ms"]),"execution_cost_r":0.0,"closed":False}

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
            prior_candles=[x for x in candles if int(x["timestamp_ms"])<ts][-20:]
            diagnostic=stop_diagnostic(p,c,prior_candles)
            msgs.append(final_message(p,fill,reason,c,diagnostic)); p.update(closed=True,exit_ts=ts,exit_price=fill,exit_reason="SL"); p["last_processed_candle_ts"]=ts; return msgs,True
        while i<3 and touch(c,d,float(p["targets"][i])):
            level=float(p["targets"][i]); tranche=ALLOC[i]
            cost_r=execution_cost_r(p,level,tranche)
            p["realized_r"]+=tranche*TARGET_R[i]-cost_r
            p["execution_cost_r"]=float(p.get("execution_cost_r",0.0))+cost_r
            p["remaining_fraction"]=max(0,p["remaining_fraction"]-tranche); p["milestones"].append(f"TP{i+1}"); i+=1; p["next_target_index"]=i
            if i==1:
                p["active_stop"]=p["entry"]; p["active_stop_stage"]="BE"; msgs.append(status_message(p,"TP1 لمس شد؛ یک‌سوم فرضی بسته شد. استاپ از کندل بعد روی نقطه ورود.",c))
            elif i==2:
                p["active_stop"]=p["targets"][0]; p["active_stop_stage"]="TP1"; msgs.append(status_message(p,"TP2 لمس شد؛ یک‌سوم فرضی دیگر بسته شد. استاپ از کندل بعد روی TP1.",c))
            else:
                p["remaining_fraction"]=0; p.update(closed=True,exit_ts=ts,exit_price=level,exit_reason="TP3")
                pnl=p["realized_r"]*EQUITY*RISK_FRACTION
                msgs.append("\n".join(["🏁 <b>گزارش نهایی موقعیت HTMA [MarkitTick]</b>",*header(p),f"ورود: <code>{price(p['entry'])}</code> | خروج: <code>{price(level)}</code>","علت خروج: <b>TP3</b>",f"نتیجه: <b>{p['realized_r']:+.3f}R</b> | برآورد: <b>{pnl:+.2f} USD</b>","کارمزد و لغزش برآوردی کسر شده‌اند؛ Funding لحاظ نشده و موقعیت شبیه‌سازی است.","🆔 @crypto_digest_ir"]))
                p["last_processed_candle_ts"]=ts; return msgs,True
        p["last_processed_candle_ts"]=ts; last=ts
    return msgs,False

def entry_message(p,sig,now):
    card=format_signal(p["symbol"],p["timeframe"],sig,equity_usd=EQUITY,risk_fraction=RISK_FRACTION,leverage=LEVERAGE,now_ms=now)
    if p.get("strategy") == "TREND_MACD":
        card = card.replace("HTMA [MarkitTick]", "HTMA SHORT [Trend + MACD]")
    profile = _direction_profile(p.get("symbol"), p.get("direction"), p.get("strategy"))
    tier = profile.get("tier") if profile else None
    if tier == "excellent" or is_backtest_highlight(p.get("symbol"), p.get("direction"), p.get("strategy")):
        grade_line = "🏆 <b>Strong Performer | عملکرد عالی</b>"
    elif tier == "good":
        grade_line = "🟢 <b>عملکرد خوب</b>"
    elif tier == "relative":
        grade_line = "🟡 <b>عملکرد نسبتاً خوب</b>"
    else:
        grade_line = "🧪 <b>سیگنال در دوره ارزیابی</b>"
    highlight_line = [
        grade_line,
        direction_performance_label(p.get("symbol"), p.get("direction"), p.get("strategy")),
        "📊 رتبه‌بندی فقط بر اساس معاملات بسته‌شده همین ارز، همین جهت و همین استراتژی است؛ سابقه کم به‌عنوان عملکرد قطعی معرفی نمی‌شود."
    ]
    return "\n".join([
        "🚀 <b>فرصت جدید شناسایی شد!</b>",
        *highlight_line,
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
        try:
            candles=fetcher(symbol,timeframe,limit)
            if len(candles)>=102:
                return candles
            last_error=RuntimeError(
                f"insufficient_history; candles_received={len(candles)}; required=102; timeframe={timeframe}")
        except Exception as exc:
            last_error=exc
        if attempt<2:
            __import__("time").sleep(1.0*(attempt+1))
    raise last_error

def _new_cycle_signal_metrics():
    return {
        "signals_raw_long": 0, "signals_raw_short": 0,
        "signals_trend_macd_confirmed": 0, "signals_already_sent": 0,
        "signals_stale": 0, "signals_blocked_short_validation": 0,
        "signals_blocked_open_position": 0,
        "signals_blocked_direction_not_proven": 0,
        "signals_blocked_entry_trend": 0, "signals_blocked_daily_loss": 0,
        "signals_superseded": 0, "signals_suppressed": 0,
    }


def _record_cycle_signal_status(metrics, status):
    # These are per-scan counters, not counts of all historical audit rows.
    keys = {
        "already_sent": "signals_already_sent", "stale": "signals_stale",
        "blocked_short_validation": "signals_blocked_short_validation",
        "blocked_open_position": "signals_blocked_open_position",
        "blocked_direction_not_proven": "signals_blocked_direction_not_proven",
        "blocked_entry_trend_not_aligned": "signals_blocked_entry_trend",
        "blocked_daily_loss_limit": "signals_blocked_daily_loss",
        "superseded_by_newer_signal": "signals_superseded",
    }
    if status in keys:
        metrics[keys[status]] += 1
    if status in {
        "blocked_short_validation", "blocked_open_position",
        "blocked_direction_not_proven", "blocked_entry_trend_not_aligned",
        "blocked_daily_loss_limit", "superseded_by_newer_signal",
    }:
        metrics["signals_suppressed"] += 1


def run_cycle(timeframe=DEFAULT_TIMEFRAME,limit=50,state_path=STATE_PATH,now_ms=None,fetcher=fetch_candles,sender=_telegram_send):
    if timeframe not in INTERVAL_MS: raise ValueError("Unsupported timeframe")
    if os.getenv("HTMA_TELEGRAM_SEND_ENABLED","0").lower() not in {"1","true","yes","on"}: raise RuntimeError("Telegram sending disabled")
    token=os.getenv("BOT_TOKEN","").strip(); channel=os.getenv("CHANNEL_ID","").strip()
    if not token or not channel: raise RuntimeError("Missing BOT_TOKEN or CHANNEL_ID")
    now_ms=int(__import__("time").time()*1000) if now_ms is None else int(now_ms)
    requested_symbols=UNIVERSE[:max(1,min(int(limit),len(UNIVERSE)))]
    state=load_state(state_path); state.setdefault("symbols",{})
    refresh_performance_highlights(state)
    symbols=list(requested_symbols); skipped_unavailable=[]; symbol_preflight_error=None
    if os.getenv("HTMA_VALIDATE_SYMBOLS","0").strip().lower() in {"1","true","yes","on"}:
        try:
            available=fetch_contract_symbols()
        except Exception as exc:
            # If the listing endpoint is temporarily unavailable, keep the prior scan
            # universe rather than disabling all alerts; expose the degraded preflight.
            symbol_preflight_error=f"{type(exc).__name__}: {str(exc)[:160]}"
        else:
            active_symbols={sym for sym in requested_symbols
                            if isinstance(state["symbols"].get(sym),dict) and state["symbols"][sym].get("active")}
            symbols=[sym for sym in requested_symbols
                     if normalize_contract_symbol(sym) in available or sym in active_symbols]
            skipped_unavailable=[sym for sym in requested_symbols if sym not in symbols]
            if not symbols:
                raise RuntimeError("No requested symbols are currently listed on XT USDT-M futures")
    migrated_positions=migrate_state(state)
    sent=opened=closed=detected=suppressed=0; trend_alignment_suppressed=0; errors=[]; cycle_metrics=_new_cycle_signal_metrics()
    sent_ids=state["sent_signal_ids"]
    sent_id_set=set(str(x) for x in sent_ids)
    # Retry persisted notifications before advancing any open position.
    sent+=flush_notification_outbox(state,sender,token,channel,state_path)
    for sym in symbols:
        candidate=None
        try:
            candles=closed_candles(fetch_with_retry(fetcher,sym,timeframe,300),timeframe,now_ms); ok,why=validate_candles(candles,timeframe,now_ms)
            if not ok: raise RuntimeError(f"{why}; candles_received={len(candles)}; required=102; timeframe={timeframe}")
            calc=calculate(candles); slot=state["symbols"].setdefault(sym,{"last_signal_ts":0,"active":None,"history":[]})
            if slot.get("active"):
                active=slot["active"]
                # Position monitoring is deliberately independent from signal timeframe.
                # The production workflow sets this to 5m while signal calculation stays 1h.
                monitor_tf=os.getenv("HTMA_POSITION_MONITOR_TIMEFRAME",timeframe).strip().lower()
                if monitor_tf not in INTERVAL_MS:
                    raise RuntimeError(f"Unsupported position monitor timeframe: {monitor_tf}")
                monitor_candles = candles if monitor_tf == timeframe else closed_candles(
                    fetch_with_retry(fetcher,sym,monitor_tf,1500),monitor_tf,now_ms)
                if monitor_tf != timeframe:
                    monitor_ok,monitor_why=validate_candles(monitor_candles,monitor_tf,now_ms)
                    if not monitor_ok:
                        raise RuntimeError(f"position_monitor_{monitor_why}; timeframe={monitor_tf}")
                # New positions become active only after the signal candle closes.
                # This prevents the 5m watcher from counting price movement before entry.
                if int(active.get("last_processed_candle_ts",0)) == int(active.get("entry_ts",0)):
                    active["last_processed_candle_ts"] = int(active["entry_ts"]) + INTERVAL_MS[str(active.get("timeframe",timeframe))]
                # Do not advance a position while any earlier entry/TP/SL alert is pending.
                if not has_pending_position_notification(state,active.get("trade_id")):
                    msgs,done=advance(active,monitor_candles,monitor_tf)
                    for index,msg in enumerate(msgs):
                        if is_short_trade(state, active.get("trade_id")):
                            # Keep every SHORT lifecycle event internally; never publish it to Telegram.
                            shadow = state.setdefault("shadow_short_events", [])
                            shadow.append({
                                "trade_id": active.get("trade_id"), "symbol": sym,
                                "event_index": index, "candle_ts": int(active.get("last_processed_candle_ts", 0)),
                                "recorded_at": datetime.now(timezone.utc).isoformat(),
                            })
                            state["shadow_short_events"] = shadow[-5000:]
                            continue
                        notification_id=f"lifecycle:{active.get('trade_id')}:{active.get('last_processed_candle_ts')}:{index}"
                        enqueue_notification(state,notification_id,"lifecycle",msg,symbol=sym,
                                             trade_id=active.get("trade_id"),
                                             reply_to_message_id=active.get("telegram_message_id"))
                    if msgs:
                        # State advancement and its corresponding alerts become durable together.
                        save_state(state,state_path)
                        sent+=flush_notification_outbox(state,sender,token,channel,state_path)
                    if done:
                        slot["history"].append(active); slot["history"]=slot["history"][-100:]; slot["active"]=None; closed+=1
            all_signals=calc.get("signals") or ([calc["latest_signal"]] if calc.get("latest_signal") else [])
            fresh=[]
            audit_ids={x.get("signal_id") for x in state.get("signal_audit",[]) if isinstance(x,dict)}
            short_route_enabled = os.getenv("HTMA_SHORT_TREND_MACD_ENABLED", "0").strip().lower() in {"1", "true", "yes", "on"}
            short_filter_candles = candles
            if short_route_enabled and any(str(x.get("direction", "")).upper() == "SHORT" for x in all_signals):
                # Keep the existing 300-bar HTMA calculation untouched (protects LONG),
                # but warm up EMA200 with the larger XT history used by research.
                short_filter_candles = closed_candles(
                    fetch_with_retry(fetcher, sym, timeframe, 1500), timeframe, now_ms)
                filter_ok, filter_reason = validate_candles(short_filter_candles, timeframe, now_ms)
                if not filter_ok:
                    raise RuntimeError(f"short_filter_{filter_reason}; timeframe={timeframe}")
            for raw_item in all_signals:
                stamp=int(raw_item["timestamp_ms"])
                direction=str(raw_item["direction"]).upper()
                age=now_ms-(stamp+INTERVAL_MS[timeframe])
                if 0 <= age <= INTERVAL_MS[timeframe]*1.5:
                    cycle_metrics["signals_raw_short" if direction == "SHORT" else "signals_raw_long"] += 1
                strategy = "TREND_MACD" if direction == "SHORT" and short_route_enabled and short_trend_macd_confirmed(short_filter_candles, raw_item) else None
                if strategy == "TREND_MACD" and 0 <= age <= INTERVAL_MS[timeframe]*1.5:
                    cycle_metrics["signals_trend_macd_confirmed"] += 1
                signal_id=(f"HTMA-TM-{sym.upper().replace('_','')}-{timeframe.upper()}-SHORT-{stamp}"
                           if strategy == "TREND_MACD" else
                           f"HTMA-{sym.upper().replace('_','')}-{timeframe.upper()}-{direction}-{stamp}")
                item=dict(raw_item)
                if strategy:
                    item["strategy"] = strategy
                newly_audited = signal_id not in audit_ids
                if newly_audited:
                    detected+=1
                    if signal_id in sent_id_set: initial_status="already_sent"
                    elif age>INTERVAL_MS[timeframe]*1.5:
                        initial_status="stale"
                        _record_cycle_signal_status(cycle_metrics, "stale")
                    else: initial_status="detected"
                    audit_signal(state,signal_id,sym,timeframe,direction,stamp,initial_status,strategy=strategy)
                    audit_ids.add(signal_id)
                if signal_id in sent_id_set:
                    if newly_audited:
                        _record_cycle_signal_status(cycle_metrics, "already_sent")
                elif direction == "SHORT" and not strategy:
                    if 0 <= age <= INTERVAL_MS[timeframe]*1.5:
                        audit_signal(state,signal_id,sym,timeframe,direction,stamp,"blocked_short_validation",
                                     "Legacy/raw HTMA SHORT is disabled; Trend+MACD route did not confirm.")
                        _record_cycle_signal_status(cycle_metrics, "blocked_short_validation")
                        suppressed+=1
                elif stamp>int(slot.get("last_signal_ts",0)) and 0<=age<=INTERVAL_MS[timeframe]*1.5:
                    fresh.append((stamp,signal_id,item))
            if slot.get("active") is not None:
                for stamp,signal_id,item in fresh:
                    audit_signal(state,signal_id,sym,timeframe,item["direction"],stamp,"blocked_open_position",
                                 f"Active position {slot['active'].get('trace_id') or slot['active'].get('trade_id')}")
                    _record_cycle_signal_status(cycle_metrics, "blocked_open_position")
                    suppressed+=1
            elif fresh:
                # Legacy HTMA performance exclusions must not leak into the
                # independently researched Trend+MACD SHORT route.
                eligible = []
                for item in fresh:
                    stamp, signal_id, signal = item
                    direction = str(signal.get("direction", "")).upper()
                    if not passes_symbol_performance_gate(sym, signal):
                        audit_signal(state, signal_id, sym, timeframe, direction, stamp,
                                     "blocked_direction_not_proven",
                                     "Legacy HTMA symbol gate: this direction has not independently passed the legacy strong-history gate.")
                        _record_cycle_signal_status(cycle_metrics, "blocked_direction_not_proven")
                        suppressed += 1
                    else:
                        eligible.append(item)
                fresh = eligible
                # Optional confirmation: prior six CLOSED candles must already align with entry direction.
                # The entry candle and all future candles are excluded to avoid look-ahead.
                require_trend = os.getenv("HTMA_REQUIRE_ENTRY_TREND_ALIGNMENT", "0").strip().lower() in {"1", "true", "yes", "on"}
                if require_trend:
                    trend_eligible = []
                    for item in fresh:
                        stamp, signal_id, signal = item
                        if signal.get("strategy") == "TREND_MACD":
                            # Trend+MACD is the complete SHORT confirmation; do not add
                            # the legacy six-candle filter and silently alter its tested rules.
                            trend_eligible.append(item)
                            continue
                        aligned = entry_trend_alignment(candles, signal)
                        if aligned is False:
                            audit_signal(state, signal_id, sym, timeframe, signal["direction"], stamp,
                                         "blocked_entry_trend_not_aligned",
                                         "Prior six closed candles did not align with the signal direction.")
                            _record_cycle_signal_status(cycle_metrics, "blocked_entry_trend_not_aligned")
                            suppressed += 1
                            trend_alignment_suppressed += 1
                        else:
                            trend_eligible.append(item)
                    fresh = trend_eligible
                # Risk gates are applied before opening a new simulated position.
                daily_r = daily_realized_r(state, now_ms)
                fresh = [item for item in fresh if item[2]["direction"] != "SHORT" or item[2].get("strategy") == "TREND_MACD"]
                if DAILY_LOSS_LIMIT_R > 0 and daily_r <= -DAILY_LOSS_LIMIT_R:
                    for stamp, signal_id, item in fresh:
                        audit_signal(state,signal_id,sym,timeframe,item["direction"],stamp,
                                     "blocked_daily_loss_limit",f"Daily realized result {daily_r:.3f}R")
                    for _ in fresh:
                        _record_cycle_signal_status(cycle_metrics, "blocked_daily_loss_limit")
                    suppressed += len(fresh)
                    fresh = []
                if fresh:
                    fresh.sort(key=lambda x:x[0])
                    for stamp,signal_id,item in fresh[:-1]:
                        audit_signal(state,signal_id,sym,timeframe,item["direction"],stamp,"superseded_by_newer_signal")
                        _record_cycle_signal_status(cycle_metrics, "superseded_by_newer_signal")
                        suppressed+=1
                    stamp,signal_id,sig=fresh[-1]
                    candidate={"signal_id":signal_id,"symbol":sym,"direction":sig["direction"],"stamp":stamp}
                    strategy=sig.get("strategy","HTMA_MARKITTICK")
                    p=create_position(sym,timeframe,sig,strategy=strategy); p["trace_id"]=signal_id; p["signal_id"]=signal_id
                    recovered=stamp!=int(candles[-1]["timestamp_ms"])
                    delivery_detail = ("Recovered from recent closed-candle history. " if recovered else "")
                    if not is_backtest_highlight(sym, sig["direction"], strategy):
                        delivery_detail += "Evaluation entry: direction-specific performance is not yet proven."
                    audit_signal(state,signal_id,sym,timeframe,sig["direction"],stamp,"delivery_pending",
                                 delivery_detail or None,strategy=strategy if strategy=="TREND_MACD" else None)
                    sent_id_set.add(signal_id); sent_ids.append(signal_id); sent_ids[:]=sent_ids[-5000:]
                    slot["active"]=p; slot["last_signal_ts"]=stamp; opened+=1
                    enqueue_notification(state,f"entry:{signal_id}","entry",entry_message(p,sig,now_ms),
                                         symbol=sym,trade_id=p["trade_id"],signal_id=signal_id)
                    # Persist the position and entry alert before making the network call.
                    save_state(state,state_path)
                    sent+=flush_notification_outbox(state,sender,token,channel,state_path)
        except Exception as e:
            if candidate:
                audit_signal(state,candidate["signal_id"],sym,timeframe,candidate["direction"],candidate["stamp"],
                             "delivery_error",f"{type(e).__name__}: {str(e)[:160]}")
            errors.append({"symbol":sym,"error":f"{type(e).__name__}: {str(e)[:160]}"})
    daily_report_sent=maybe_send_daily_summary(state,now_ms,sender,token,channel)
    if daily_report_sent: sent+=1
    save_state(state,state_path)
    return {"timeframe":timeframe,"universe_requested":len(requested_symbols),"symbols_selected":len(symbols),
            "symbols_skipped_unavailable":skipped_unavailable,"symbol_preflight_error":symbol_preflight_error,
            "symbols_processed":len(symbols)-len(errors),
            "signals_detected":detected,"signals_suppressed":suppressed,
            "signals_blocked_entry_trend":trend_alignment_suppressed,
            **cycle_metrics,
            "legacy_positions_migrated":migrated_positions,"daily_report_sent":daily_report_sent,
            "signals_opened":opened,"positions_closed":closed,"telegram_messages_sent":sent,
            "short_trend_macd_enabled":os.getenv("HTMA_SHORT_TREND_MACD_ENABLED","0").strip().lower() in {"1","true","yes","on"},
            "notifications_pending":len(state.get("notification_outbox",[])),
            "active_positions":sum(bool(x.get("active")) for x in state["symbols"].values()),"errors":errors}

def main():
    import argparse
    a=argparse.ArgumentParser(); a.add_argument("--timeframe",choices=sorted(INTERVAL_MS),default="1h"); a.add_argument("--limit",type=int,default=50); args=a.parse_args()
    report=run_cycle(args.timeframe,args.limit); print(json.dumps(report,ensure_ascii=False,indent=2))
    if report["symbols_processed"]==0: raise SystemExit("No symbols processed")
if __name__=="__main__": main()
