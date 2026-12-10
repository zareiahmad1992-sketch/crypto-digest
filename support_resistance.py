"""Causal, ATR-normalized support/resistance zones for crypto OHLCV.

Research-only primitives. Pivots become usable only after their right-hand
confirmation candles close. The detector never reads candles after as_of_index.
"""
from __future__ import annotations
from math import isfinite
from statistics import median


def _valid_candle(row):
    try:
        o, h, l, c, v = (float(row[k]) for k in ("open", "high", "low", "close", "volume"))
        return all(isfinite(x) for x in (o, h, l, c, v)) and h >= max(o, c, l) and l <= min(o, c, h) and v >= 0
    except (KeyError, TypeError, ValueError):
        return False


def atr_values(rows, period=14):
    """Simple rolling true-range average; warm-up values are None."""
    if period < 1:
        raise ValueError("period must be >= 1")
    out, trs, prev_close = [None] * len(rows), [], None
    for i, row in enumerate(rows):
        if not _valid_candle(row):
            trs.append(None)
            prev_close = None
            continue
        high, low, close = float(row["high"]), float(row["low"]), float(row["close"])
        tr = high-low if prev_close is None else max(high-low, abs(high-prev_close), abs(low-prev_close))
        trs.append(tr)
        prev_close = close
        window = [x for x in trs[max(0, i-period+1):i+1] if x is not None]
        if len(window) == period:
            out[i] = sum(window) / period
    return out


def confirmed_pivots(rows, left=3, right=3, as_of_index=None):
    """Return confirmation index, pivot index, price and HIGH/LOW side."""
    if left < 1 or right < 1:
        raise ValueError("left and right must be >= 1")
    end = len(rows)-1 if as_of_index is None else min(int(as_of_index), len(rows)-1)
    pivots = []
    for p in range(left, end-right+1):
        window = rows[p-left:p+right+1]
        if not all(_valid_candle(x) for x in window):
            continue
        high, low = float(rows[p]["high"]), float(rows[p]["low"])
        if high == max(float(x["high"]) for x in window) and sum(float(x["high"]) == high for x in window) == 1:
            pivots.append((p+right, p, high, "HIGH"))
        if low == min(float(x["low"]) for x in window) and sum(float(x["low"]) == low for x in window) == 1:
            pivots.append((p+right, p, low, "LOW"))
    return sorted(pivots)


def _cluster_pivots(pivots, atr, tolerance_atr, min_tick_pct):
    clusters = []
    for confirmed_at, pivot_at, price, side in pivots:
        volatility = atr[pivot_at] if pivot_at < len(atr) else None
        if volatility is None or volatility <= 0:
            volatility = price * min_tick_pct
        tolerance = max(volatility*tolerance_atr, price*min_tick_pct)
        match, best = None, float("inf")
        for cluster in clusters:
            if cluster["side"] != side:
                continue
            distance = abs(price-cluster["center"])
            if distance <= max(tolerance, cluster["tolerance"]) and distance < best:
                match, best = cluster, distance
        if match is None:
            clusters.append({"side":side, "prices":[price], "pivot_indices":[pivot_at],
                             "confirmed_indices":[confirmed_at], "tolerance":tolerance,
                             "center":price})
        else:
            match["prices"].append(price)
            match["pivot_indices"].append(pivot_at)
            match["confirmed_indices"].append(confirmed_at)
            match["tolerance"] = max(match["tolerance"], tolerance)
            match["center"] = median(match["prices"])
    return clusters


def detect_support_resistance(rows, as_of_index=None, left=3, right=3,
                              atr_period=14, tolerance_atr=0.35,
                              zone_atr=0.18, min_tick_pct=0.0005,
                              min_touches=2, max_levels=12):
    """Return ranked zones using only candles through the requested closed bar."""
    if not rows:
        return {"as_of_index":-1, "levels":[]}
    end = len(rows)-1 if as_of_index is None else int(as_of_index)
    if end < 0 or end >= len(rows):
        raise ValueError("as_of_index out of range")
    view = rows[:end+1]
    if len(view) < left+right+atr_period+2:
        return {"as_of_index":end, "levels":[]}
    atr = atr_values(view, atr_period)
    pivots = confirmed_pivots(view, left, right, as_of_index=end)
    clusters = _cluster_pivots(pivots, atr, tolerance_atr, min_tick_pct)
    current = float(view[-1]["close"])
    current_atr = atr[-1] or current*min_tick_pct
    levels = []
    for cluster in clusters:
        center = float(cluster["center"])
        half_width = max(current_atr*zone_atr, center*min_tick_pct)
        lower, upper = center-half_width, center+half_width
        touch_indices, last_touch = [], -10**9
        for i, candle in enumerate(view):
            if not _valid_candle(candle):
                continue
            intersects = float(candle["low"]) <= upper and float(candle["high"]) >= lower
            if not intersects or i-last_touch < 3:
                continue
            close = float(candle["close"])
            rejected = close > center if cluster["side"] == "LOW" else close < center
            if rejected:
                touch_indices.append(i)
                last_touch = i
        evidence = sorted(set(touch_indices + cluster["pivot_indices"]))
        if len(evidence) < min_touches:
            continue
        buffer = max(current_atr*0.15, center*min_tick_pct)
        broken_at = None
        for i, candle in enumerate(view):
            close = float(candle["close"])
            if cluster["side"] == "LOW" and close < lower-buffer:
                broken_at = i
            elif cluster["side"] == "HIGH" and close > upper+buffer:
                broken_at = i
        flipped = broken_at is not None and broken_at >= max(cluster["confirmed_indices"])
        ratios = []
        for i in evidence:
            baseline = [float(x["volume"]) for x in view[max(0,i-20):i]
                        if _valid_candle(x) and float(x["volume"]) > 0]
            if baseline and float(view[i]["volume"]) > 0:
                ratios.append(min(3.0, float(view[i]["volume"])/median(baseline)))
        volume_factor = min(1.25, median(ratios)) if ratios else 1.0
        age = end-max(cluster["pivot_indices"])
        recency_factor = 0.75+0.25*max(0.0, 1.0-age/max(1,len(view)))
        touch_factor = min(1.0, len(evidence)/5.0)
        score = round(100*(0.55*touch_factor+0.25*min(1.0,volume_factor/1.25)+0.20*recency_factor),2)
        if cluster["side"] == "LOW":
            role = "SUPPORT" if current >= center else "RESISTANCE"
        else:
            role = "RESISTANCE" if current <= center else "SUPPORT"
        levels.append({"role":role, "status":"ROLE_FLIPPED" if flipped else "ACTIVE",
            "broken_at_index":broken_at if flipped else None,
            "source":"CONFIRMED_SWING_CLUSTER",
            "low":round(lower,12), "high":round(upper,12), "center":round(center,12),
            "score":score, "touches":len(evidence), "pivot_count":len(cluster["pivot_indices"]),
            "last_pivot_index":max(cluster["pivot_indices"]),
            "last_confirmed_index":max(cluster["confirmed_indices"]),
            "distance_atr":round(abs(current-center)/current_atr,3),
            "volume_factor":round(volume_factor,3)})
    levels.sort(key=lambda x:(-x["score"],x["distance_atr"]))
    return {"as_of_index":end, "current_price":current, "atr":current_atr,
            "levels":levels[:max_levels]}


def classic_pivots(previous_high, previous_low, previous_close):
    """TradingView Traditional pivots, based only on a completed prior period."""
    h,l,c = map(float,(previous_high,previous_low,previous_close))
    if not all(isfinite(x) for x in (h,l,c)) or h < l:
        raise ValueError("invalid previous-period OHLC")
    p=(h+l+c)/3.0
    return {"P":p,"R1":2*p-l,"S1":2*p-h,"R2":p+(h-l),"S2":p-(h-l),
            "R3":2*p+(h-2*l),"S3":2*p-(2*h-l)}
