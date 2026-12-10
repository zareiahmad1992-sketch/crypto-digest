"""Causal support/resistance zones for OHLCV candles.

Research-only. All swing points are emitted at their confirmation bar.
Historical evaluation must call the detector with each bar as as_of_index.
"""
from __future__ import annotations
from math import isfinite
from statistics import median

def _valid_candle(row):
    try:
        values=[float(row[k]) for k in ("open","high","low","close","volume")]
        o,h,low,close,volume=values
        return all(isfinite(x) for x in values) and volume>=0 and h>=max(o,low,close) and low<=min(o,close)
    except (KeyError,TypeError,ValueError):
        return False

def _validate_window(left,right,atr_period):
    if not all(isinstance(x,int) and x>=1 for x in (left,right,atr_period)):
        raise ValueError("left, right and atr_period must be positive integers")

def atr_values(rows,period=14):
    """Wilder ATR with an SMA seed; invalid candles reset the warm-up."""
    if not isinstance(period,int) or period<1:
        raise ValueError("period must be a positive integer")
    result=[None]*len(rows)
    seed=[]
    previous_close=None
    current_atr=None
    for i,candle in enumerate(rows):
        if not _valid_candle(candle):
            seed=[]
            previous_close=None
            current_atr=None
            continue
        high,low,close=(float(candle[k]) for k in ("high","low","close"))
        tr=high-low if previous_close is None else max(high-low,abs(high-previous_close),abs(low-previous_close))
        previous_close=close
        if current_atr is None:
            seed.append(tr)
            if len(seed)==period:
                current_atr=sum(seed)/period
                result[i]=current_atr
        else:
            current_atr=((current_atr*(period-1))+tr)/period
            result[i]=current_atr
    return result

def confirmed_pivots(rows,left=3,right=3,as_of_index=None):
    """Return (confirmation_index, pivot_index, price, HIGH/LOW)."""
    _validate_window(left,right,1)
    if not rows:
        return []
    end=len(rows)-1 if as_of_index is None else int(as_of_index)
    if end<0 or end>=len(rows):
        raise ValueError("as_of_index out of range")
    found=[]
    for pivot in range(left,end-right+1):
        window=rows[pivot-left:pivot+right+1]
        if not all(_valid_candle(c) for c in window):
            continue
        highs=[float(c["high"]) for c in window]
        lows=[float(c["low"]) for c in window]
        high,low=highs[left],lows[left]
        if high==max(highs) and highs.count(high)==1:
            found.append((pivot+right,pivot,high,"HIGH"))
        if low==min(lows) and lows.count(low)==1:
            found.append((pivot+right,pivot,low,"LOW"))
    return sorted(found)

def _cluster_pivots(pivots,atr,tolerance_atr,min_tick_pct):
    clusters=[]
    for confirmed_at,pivot_at,price,side in pivots:
        volatility=atr[pivot_at] or price*min_tick_pct
        tolerance=max(volatility*tolerance_atr,price*min_tick_pct)
        candidates=[(abs(price-g["center"]),g) for g in clusters
                    if g["origin_side"]==side and abs(price-g["center"])<=max(tolerance,g["tolerance"])]
        if candidates:
            _,group=min(candidates,key=lambda item:item[0])
            group["prices"].append(price)
            group["pivot_indices"].append(pivot_at)
            group["confirmed_indices"].append(confirmed_at)
            group["tolerance"]=max(group["tolerance"],tolerance)
            group["center"]=median(group["prices"])
        else:
            clusters.append({"origin_side":side,"prices":[price],"center":price,
                "pivot_indices":[pivot_at],"confirmed_indices":[confirmed_at],"tolerance":tolerance})
    return clusters

def _volume_ratio(rows,index,cap=3.0):
    baseline=[float(r["volume"]) for r in rows[max(0,index-20):index]
              if _valid_candle(r) and float(r["volume"])>0]
    volume=float(rows[index]["volume"])
    return min(cap,volume/median(baseline)) if baseline and volume>0 else 1.0

def detect_support_resistance(rows,as_of_index=None,left=3,right=3,atr_period=14,
        tolerance_atr=0.35,zone_atr=0.18,min_tick_pct=0.0005,
        min_touches=1,max_levels=12,break_confirmations=2,timeframe=None):
    """Find ranked zones using only candles through the selected closed bar.

    Touches count distinct post-confirmation rejection episodes. Pivot count
    is reported separately and is never silently added to the touch count.
    """
    _validate_window(left,right,atr_period)
    if not all(isinstance(x,(int,float)) and isfinite(x) and x>0
               for x in (tolerance_atr,zone_atr,min_tick_pct)):
        raise ValueError("ATR tolerances and min_tick_pct must be positive")
    if not isinstance(min_touches,int) or min_touches<0:
        raise ValueError("min_touches must be a non-negative integer")
    if not isinstance(max_levels,int) or max_levels<1:
        raise ValueError("max_levels must be a positive integer")
    if not isinstance(break_confirmations,int) or break_confirmations<1:
        raise ValueError("break_confirmations must be a positive integer")
    if not rows:
        return {"as_of_index":-1,"levels":[]}
    end=len(rows)-1 if as_of_index is None else int(as_of_index)
    if end<0 or end>=len(rows):
        raise ValueError("as_of_index out of range")
    view=rows[:end+1]
    if len(view)<left+right+atr_period:
        return {"as_of_index":end,"levels":[]}
    atr=atr_values(view,atr_period)
    pivots=confirmed_pivots(view,left,right,as_of_index=end)
    groups=_cluster_pivots(pivots,atr,tolerance_atr,min_tick_pct)
    if not _valid_candle(view[-1]):
        raise ValueError("latest candle must be valid and fully closed")
    current=float(view[-1]["close"])
    current_atr=atr[-1] or current*min_tick_pct
    levels=[]
    for group in groups:
        center=float(group["center"])
        width=max(current_atr*zone_atr,center*min_tick_pct)
        lower,upper=center-width,center+width
        available_from=min(group["confirmed_indices"])
        reactions=[]
        last_reaction=-10**9
        for i in range(available_from,end+1):
            candle=view[i]
            if not _valid_candle(candle) or i-last_reaction<3:
                continue
            intersects=float(candle["low"])<=upper and float(candle["high"])>=lower
            close=float(candle["close"])
            rejected=close>center if group["origin_side"]=="LOW" else close<center
            if intersects and rejected:
                reactions.append(i)
                last_reaction=i
        if len(reactions)<min_touches:
            continue

        buffer=max(current_atr*0.15,center*min_tick_pct)
        break_at=None
        run=0
        direction=None
        break_direction=None
        # A later confirmed pivot can re-establish a previously broken zone.
        break_scan_from=max(group["confirmed_indices"])
        for i in range(break_scan_from,end+1):
            close=float(view[i]["close"])
            beyond=("DOWN" if group["origin_side"]=="LOW" and close<lower-buffer
                    else "UP" if group["origin_side"]=="HIGH" and close>upper+buffer else None)
            if beyond is None:
                run,direction=0,None
            elif beyond!=direction:
                run,direction=1,beyond
            else:
                run+=1
            if run>=break_confirmations:
                break_at,break_direction=i,direction
                break

        flipped=False
        if break_at is not None:
            for i in range(break_at+1,end+1):
                candle=view[i]
                if not _valid_candle(candle):
                    continue
                if group["origin_side"]=="LOW" and break_direction=="DOWN":
                    flipped=float(candle["high"])>=lower and float(candle["close"])<center
                elif group["origin_side"]=="HIGH" and break_direction=="UP":
                    flipped=float(candle["low"])<=upper and float(candle["close"])>center
                if flipped:
                    break

        role=("RESISTANCE" if flipped else "SUPPORT") if group["origin_side"]=="LOW" else ("SUPPORT" if flipped else "RESISTANCE")
        volume_factor=median([_volume_ratio(view,i) for i in reactions]) if reactions else 1.0
        pivot_count=len(group["pivot_indices"])
        latest_pivot=max(group["pivot_indices"])
        age=max(0,end-latest_pivot)
        recency=0.5**(age/max(1,len(view)*0.2))
        pivot_component=min(1.0,pivot_count/4.0)
        touch_component=min(1.0,len(reactions)/4.0)
        volume_component=min(1.0,volume_factor/1.5)
        score=round(100*(0.35*pivot_component+0.30*touch_component+0.20*volume_component+0.15*recency),2)
        levels.append({"role":role,"status":"ROLE_FLIPPED" if flipped else ("BROKEN" if break_at is not None else "ACTIVE"),
            "origin_side":group["origin_side"],"source":"CONFIRMED_SWING_CLUSTER","timeframe":timeframe,
            "low":round(lower,12),"high":round(upper,12),"center":round(center,12),"score":score,
            "touches":len(reactions),"touch_indices":reactions,"pivot_count":pivot_count,
            "last_pivot_index":latest_pivot,"last_confirmed_index":max(group["confirmed_indices"]),
            "age_bars":age,"recency_score":round(recency*100,2),
            "break_index":break_at,"distance_atr":round(abs(current-center)/current_atr,3),
            "volume_factor":round(volume_factor,3)})
    levels.sort(key=lambda level:(-level["score"],level["distance_atr"]))
    return {"as_of_index":end,"current_price":current,"atr":current_atr,"levels":levels[:max_levels]}

def classic_pivots(previous_high,previous_low,previous_close):
    """TradingView Traditional pivots from a completed prior period."""
    high,low,close=map(float,(previous_high,previous_low,previous_close))
    if (not all(isfinite(x) for x in (high,low,close)) or high<low or close<low or close>high):
        raise ValueError("invalid previous-period OHLC")
    pivot=(high+low+close)/3.0
    return {"P":pivot,"R1":2*pivot-low,"S1":2*pivot-high,"R2":pivot+(high-low),
            "S2":pivot-(high-low),"R3":2*pivot+(high-2*low),"S3":2*pivot-(2*high-low)}

def merge_timeframe_levels(level_sets,tolerance_pct=0.003):
    """Merge overlapping same-role zones and expose timeframe confluence."""
    if not isfinite(tolerance_pct) or tolerance_pct<=0:
        raise ValueError("tolerance_pct must be positive")
    merged=[]
    for levels in level_sets:
        for level in levels:
            role=level.get("role")
            center=float(level["center"])
            matches=[item for item in merged if item["role"]==role
                     and abs(item["center"]-center)/max(abs(center),1e-12)<=tolerance_pct]
            if not matches:
                merged.append({"role":role,"center":center,"low":float(level["low"]),
                    "high":float(level["high"]),"score":float(level.get("score",0)),
                    "timeframes":[level["timeframe"]] if level.get("timeframe") else [],
                    "sources":[level.get("source","UNKNOWN")]})
                continue
            item=min(matches,key=lambda x:abs(x["center"]-center))
            item["center"]=(item["center"]+center)/2.0
            item["low"]=min(item["low"],float(level["low"]))
            item["high"]=max(item["high"],float(level["high"]))
            item["score"]=max(item["score"],float(level.get("score",0)))
            if level.get("timeframe") and level["timeframe"] not in item["timeframes"]:
                item["timeframes"].append(level["timeframe"])
            source=level.get("source","UNKNOWN")
            if source not in item["sources"]:
                item["sources"].append(source)
    for item in merged:
        item["confluence"]=len(item["timeframes"])
    return sorted(merged,key=lambda item:(-item["confluence"],-item["score"]))
