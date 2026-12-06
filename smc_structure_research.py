#!/usr/bin/env python3
"""No-lookahead SMC structure / liquidity / OB / Fibonacci research for XT.

Research-only. Uses confirmed pivots (right bars must close before a pivot is
available), closed 1h regime states, next-15m-open entries, structure-based
invalidation stops, and the shared conservative cost/exit/portfolio simulator.
"""
import argparse, csv, json, os
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor

import futures_alerts as fa
import backtest_xt as bt
from staged_signal_research import regimes
from strategy_experiments import simulate_custom, atr

PIVOT_STRENGTHS = (2, 3)
BREAK_MODES = ("close", "wick")
ZONE_MODES = ("OB", "FIB")
REGIME_MODES = ("NONE", "EMA20_50+ADX20_DI", "ICHIMOKU+SUPERTREND")


def confirmed_pivots(rows, left=2, right=2):
    """Return pivot maps keyed by confirmation index, never the pivot index."""
    highs, lows = {}, {}
    for p in range(left, len(rows)-right):
        window = rows[p-left:p+right+1]
        if rows[p]["high"] == max(x["high"] for x in window):
            highs[p+right] = (p, rows[p]["high"])
        if rows[p]["low"] == min(x["low"] for x in window):
            lows[p+right] = (p, rows[p]["low"])
    return highs, lows


def structure_events(rows, left=2, right=2, break_mode="close"):
    highs, lows = confirmed_pivots(rows, left, right)
    last_hi = last_lo = None
    bias = 0
    events = [None] * len(rows)
    for i, c in enumerate(rows):
        if i in highs: last_hi = highs[i][1]
        if i in lows: last_lo = lows[i][1]
        if last_hi is None or last_lo is None: continue
        up = c["close"] > last_hi if break_mode == "close" else c["high"] > last_hi
        dn = c["close"] < last_lo if break_mode == "close" else c["low"] < last_lo
        if up and not dn:
            kind = "CHoCH_UP" if bias < 0 else "BOS_UP"
            events[i] = {"side":"LONG","kind":kind,"swing":last_lo,"level":last_hi}
            bias = 1
        elif dn and not up:
            kind = "CHoCH_DOWN" if bias > 0 else "BOS_DOWN"
            events[i] = {"side":"SHORT","kind":kind,"swing":last_hi,"level":last_lo}
            bias = -1
    return events, highs, lows


def sweep_events(rows, highs, lows):
    out = [None] * len(rows)
    last_hi = last_lo = None
    for i, c in enumerate(rows):
        if i in highs: last_hi = highs[i][1]
        if i in lows: last_lo = lows[i][1]
        if last_lo is not None and c["low"] < last_lo and c["close"] > last_lo:
            out[i] = "LONG"
        elif last_hi is not None and c["high"] > last_hi and c["close"] < last_hi:
            out[i] = "SHORT"
    return out


def order_block(rows, i, side, lookback=12):
    start = max(0, i-lookback)
    for j in range(i-1, start-1, -1):
        c = rows[j]
        if (side == "LONG" and c["close"] < c["open"]) or (side == "SHORT" and c["close"] > c["open"]):
            return (min(c["open"], c["close"]), max(c["open"], c["close"]), c["low"], c["high"])
    return None


def fib_zone(rows, i, side, highs, lows, level):
    prior_hi = [(p,v) for p,v in highs.values() if p < i]
    prior_lo = [(p,v) for p,v in lows.values() if p < i]
    if not prior_hi or not prior_lo: return None
    hp, hv = prior_hi[-1]; lp, lv = prior_lo[-1]
    if hp == lp: return None
    if side == "LONG" and lp < hp and hv > lv:
        z = hv - (hv-lv)*level
        return (z*0.998, z*1.002, lv, lv)
    if side == "SHORT" and hp < lp and hv > lv:
        z = lv + (hv-lv)*level
        return (z*0.998, z*1.002, hv, hv)
    return None


def regime_ok(mode, state, i):
    if mode == "NONE": return True
    if i >= len(state): return False
    row = state[i]
    if mode == "EMA20_50+ADX20_DI":
        return row.get("EMA20_50") == ("BULL" if row.get("side") == "LONG" else "BEAR") and row.get("ADX20_DI") == ("BULL" if row.get("side") == "LONG" else "BEAR")
    return row.get("ICHIMOKU") == ("BULL" if row.get("side") == "LONG" else "BEAR") and row.get("SUPERTREND") == ("BULL" if row.get("side") == "LONG" else "BEAR")


def _fee_value(record):
    """Extract a plausible taker fee from one XT market record; never trust malformed values."""
    if isinstance(record, (int, float, str)):
        try:
            value = float(record)
        except (TypeError, ValueError):
            return None
    elif isinstance(record, dict):
        value = None
        for key in ("takerFee", "taker_fee", "takerFeeRate", "taker_fee_rate"):
            if record.get(key) not in (None, ""):
                try:
                    value = float(record[key])
                    break
                except (TypeError, ValueError):
                    continue
        if value is None:
            return None
    else:
        return None
    # Reject percentages, negatives, zero, and implausibly large values.
    return value if 0 < value <= 0.02 else None


def normalize_fee_schedule(payload, fallback=None):
    """Normalize XT fee responses across list/dict/data wrappers and malformed string rows."""
    fallback = float(fa.TAKER_FEE if fallback is None else fallback)
    if not 0 < fallback <= 0.02:
        fallback = float(fa.TAKER_FEE)
    root = payload
    if isinstance(root, str):
        try:
            root = json.loads(root)
        except (TypeError, ValueError):
            root = None
    records = root
    if isinstance(root, dict):
        for key in ("result", "data", "symbols", "items"):
            if key in root:
                records = root[key]
                break
    if isinstance(records, str):
        try:
            records = json.loads(records)
        except (TypeError, ValueError):
            records = []
    fees = {}
    if isinstance(records, dict):
        # XT may return a symbol->fee map or a symbol->record map.
        for symbol, record in records.items():
            if isinstance(record, str):
                try:
                    parsed = json.loads(record)
                    record = parsed if isinstance(parsed, dict) else record
                except (TypeError, ValueError):
                    pass
            fee = _fee_value(record)
            if fee is not None:
                fees[str(symbol).strip().lower()] = fee
            elif isinstance(record, dict):
                fee = _fee_value(record)
                if fee is not None and record.get("symbol"):
                    fees[str(record["symbol"]).strip().lower()] = fee
    elif isinstance(records, (list, tuple)):
        for record in records:
            if isinstance(record, str):
                try:
                    parsed = json.loads(record)
                    record = parsed if isinstance(parsed, dict) else None
                except (TypeError, ValueError):
                    record = None
            if not isinstance(record, dict):
                continue
            symbol = record.get("symbol") or record.get("s")
            fee = _fee_value(record)
            if symbol and fee is not None:
                fees[str(symbol).strip().lower()] = fee
    return fees, {"records_type": type(records).__name__, "fee_symbols": len(fees),
                  "fallback_fee": fallback}


def run(days=90, symbols_count=50, out="reports/smc_structure_research.json", csv_path="reports/smc_structure_research.csv"):
    fa.COINGLASS_MARKET_MAP, fa.TABDEAL_MARKET_MAP = {}, {}
    end_ms = fa.now_ms(); start_ms = end_ms - max(90, days)*86_400_000
    symbols = fa.get_liquid_symbols(symbols_count)
    if "btc_usdt" not in symbols: symbols = ["btc_usdt"] + symbols[:-1]
    def load(s): return s, bt.fetch_klines_range(s, start_ms-140*bt.IV, end_ms)
    with ThreadPoolExecutor(max_workers=4) as pool: candles = dict(pool.map(load, symbols))
    hourly = {s:bt.resample_1h(v) for s,v in candles.items()}
    regime_cache = {s:regimes(v) for s,v in hourly.items()}
    # XT taker fee schedule; use configured minimum fee plus reserved slippage/funding.
    payload = fa.http_get_json(f"{fa.XT_API_BASE}/future/market/v3/public/symbol/list", retries=1)
    fees = {}
    for x in (payload.get("result") or []) if isinstance(payload,dict) else []:
        try: fees[str(x["symbol"]).lower()] = float(x.get("takerFee") or fa.TAKER_FEE)
        except (KeyError,TypeError,ValueError): pass

    fees, fee_diagnostics = normalize_fee_schedule(payload)
    variants = {}
    all_rows = []
    for strength in PIVOT_STRENGTHS:
      for break_mode in BREAK_MODES:
       for require_sweep in (False, True):
        for zone_mode in ZONE_MODES:
         key = f"pivot{strength}_{break_mode}_sweep{int(require_sweep)}_{zone_mode}"
         variants[key] = []
         for sym, rows in candles.items():
          if len(rows) < 500: continue
          events, highs, lows = structure_events(rows, strength, strength, break_mode)
          sweeps = sweep_events(rows, highs, lows)
          hrows = hourly.get(sym, [])
          hstate = regime_cache.get(sym, [])
          h_ends = [x["time"]+3_600_000 for x in hrows]
          for i in range(140, len(rows)-1):
           ev = events[i]
           if not ev or rows[i]["time"] < start_ms: continue
           side = ev["side"]
           if require_sweep and sweeps[i] != side: continue
           # Read only the latest fully closed hourly regime at the decision timestamp.
           import bisect
           hi = bisect.bisect_right(h_ends, rows[i]["time"]+bt.IV)-1
           if hi < 80: continue
           state = dict(hstate[hi]); state["side"] = side
           # Compare unfiltered structure first; regime comparisons are separate variants below.
           if zone_mode == "OB":
            zone = order_block(rows, i, side)
           else:
            zone = fib_zone(rows, i, side, highs, lows, 0.618)
           if not zone: continue
           zlo,zhi,invalid_a,invalid_b = zone
           # Entry is next candle open only if signal candle closes inside the zone.
           close = rows[i]["close"]
           if not (zlo <= close <= zhi): continue
           entry_bar = rows[i+1]; entry = entry_bar["open"]
           invalid = invalid_a if side == "LONG" else invalid_b
           dist = (entry-invalid) if side == "LONG" else (invalid-entry)
           if dist <= 0 or dist/entry > 0.08: continue
           # simulate_custom uses 1.5*ATR as initial stop; encode structural distance as ATR/1.5.
           candidate = {"symbol":sym,"side":side,"trigger_ms":rows[i]["time"]+bt.IV,
             "entry_ms":entry_bar["time"],"entry":entry,"atr_15m":dist/1.5,
             "adx_1h":state.get("adx"),"entry_type":zone_mode,"structure":ev["kind"]}
           fee = max(fa.TAKER_FEE, fees.get(sym,fa.TAKER_FEE))
           trade = simulate_custom(candidate, rows, fee, stop_atr_mult=1.5,
             tp1_r=1.0,tp2_r=2.0,tp3_r=3.0,tp1_fraction=0.5,
             move_be=True,max_hold_hours=48)
           if trade:
            trade.update({"pivot_strength":strength,"break_mode":break_mode,
              "liquidity_sweep_required":require_sweep,"zone_mode":zone_mode,
              "structure_event":ev["kind"],"regime_1h_ema_adx":state.get("EMA20_50")+"|"+state.get("ADX20_DI"),
              "regime_1h_ichimoku_st":state.get("ICHIMOKU")+"|"+state.get("SUPERTREND")})
            variants[key].append(trade)

    # Cross regime variants: same structural trades, filtered with independent regime pairs.
    expanded = {}
    for name, trades in variants.items():
      for mode in REGIME_MODES:
       selected=[]
       for t in trades:
        if mode == "NONE": ok=True
        elif mode == "EMA20_50+ADX20_DI":
         want="BULL" if t["side"]=="LONG" else "BEAR"
         ok=t["regime_1h_ema_adx"] == want+"|"+want
        else:
         want="BULL" if t["side"]=="LONG" else "BEAR"
         ok=t["regime_1h_ichimoku_st"] == want+"|"+want
        if ok: selected.append(t)
       key=f"{name}__regime_{mode}"
       selected=bt.non_overlapping(selected)
       split=start_ms+int((end_ms-start_ms)*0.6)
       train=[x for x in selected if x["entry_ms"]<split]
       oos=[x for x in selected if x["entry_ms"]>=split]
       capped=bt.portfolio_filter(oos,candles,max_positions=fa.MAX_FULL_RISK_POSITIONS)
       expanded[key]={"all":bt.metrics(selected),"train":bt.metrics(train),
         "oos":bt.metrics(oos),"oos_portfolio_corr_capped":bt.metrics(capped),
         "oos_qualified":len(capped)>=30 and bt.metrics(capped)["expectancy_r"]>0 and bt.metrics(capped)["profit_factor"]>1.0}
       for t in selected: all_rows.append({"variant":key,**t})
    ranked=sorted(expanded.items(),key=lambda kv:kv[1]["oos_portfolio_corr_capped"]["expectancy_r"],reverse=True)
    report={"generated_at_utc":datetime.now(timezone.utc).isoformat(),"exchange":"XT USDT-M public futures",
      "period_days":days,"symbols_requested":symbols_count,"symbols_downloaded":len(candles),
      "fee_schedule":fee_diagnostics,
      "structure_variants":len(variants),"regime_comparisons":len(REGIME_MODES),
      "total_combinations":len(expanded),"variants":expanded,
      "definitions":{"pivot":"local high/low requiring left and right closed bars; usable only at confirmation index",
       "BOS_CHoCH":"close or wick break of most recently confirmed swing; CHoCH when opposite prior structure bias",
       "liquidity_sweep":"wick through confirmed swing and close back across the level",
       "OB":"last opposite-colour candle body within preceding 12 bars before structure break",
       "Fibonacci":"0.618 retracement of latest confirmed directional swing; narrow +/-0.2% zone",
       "entry":"signal candle must close in zone; entry at next 15m candle open",
       "stop":"beyond OB/swing invalidation point; trades with stop distance >8% rejected",
       "exits":"shared 1R/2R/3R partial TP, BE after TP1, conservative stop-first intrabar, 48h max hold",
       "regimes":"NONE vs EMA20/50+ADX/DI vs Ichimoku+Supertrend on latest fully closed 1h candle"},
      "limitations":["Research-only; live signal and XT execution paths unchanged.",
       "Funding/slippage use configured reserves; historical tick fills and historical L2 are unavailable.",
       "Current liquid symbol universe has survivorship bias; no point-in-time delisted universe.",
       "SMC concepts are operationalized with explicit mechanical definitions; alternative discretionary labels are not represented.",
       "Combinations are exploratory; require an untouched later period and multiple-testing correction before adoption."]}
    os.makedirs(os.path.dirname(out) or ".",exist_ok=True)
    with open(out,"w",encoding="utf-8") as f: json.dump(report,f,ensure_ascii=False,indent=2)
    os.makedirs(os.path.dirname(csv_path) or ".",exist_ok=True)
    fields=sorted({k for r in all_rows for k in r})
    with open(csv_path,"w",newline="",encoding="utf-8") as f:
      w=csv.DictWriter(f,fieldnames=["variant"]+fields);w.writeheader();w.writerows(all_rows)
    print(json.dumps({"combinations":len(expanded),"ranked":[{"variant":n,**v} for n,v in ranked[:20]],
      "report":out,"trades_csv":csv_path},ensure_ascii=False,indent=2))


if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("--days",type=int,default=90);p.add_argument("--symbols",type=int,default=50)
 p.add_argument("--out",default="reports/smc_structure_research.json");p.add_argument("--csv",default="reports/smc_structure_research.csv")
 a=p.parse_args();run(a.days,a.symbols,a.out,a.csv)
