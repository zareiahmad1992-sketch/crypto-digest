"""Fail-closed multi-timeframe BTC setup builder (closed candles only).

4h + 1h directional agreement, 30m displacement/BOS order-block target,
and 15m close-break trigger. Research/paper only; never submits orders.
"""
from __future__ import annotations

import math

TIMEFRAME_MS = {"15m": 900_000, "30m": 1_800_000, "1h": 3_600_000, "4h": 14_400_000}


def _validate(rows, interval, *, min_rows=1):
    if not isinstance(rows, list) or len(rows) < min_rows:
        raise ValueError(f"{interval} requires at least {min_rows} candles")
    step = TIMEFRAME_MS[interval]
    previous = None
    cleaned = []
    for row in rows:
        try:
            opened = int(row["open_time_ms"])
            closed = int(row["close_time_ms"])
            o, h, l, c = (float(row[k]) for k in ("open", "high", "low", "close"))
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"invalid {interval} candle") from exc
        if (opened < 0 or opened % step or closed != opened + step - 1
                or not all(math.isfinite(x) and x > 0 for x in (o, h, l, c))
                or h < max(o, c, l) or l > min(o, c, h)
                or (previous is not None and opened != previous + step)):
            raise ValueError(f"invalid or gapped {interval} candle sequence")
        cleaned.append({"open_time_ms": opened, "close_time_ms": closed,
                        "open": o, "high": h, "low": l, "close": c})
        previous = opened
    return cleaned


def _ema(values, period):
    if len(values) < period:
        return None
    alpha = 2.0 / (period + 1)
    result = sum(values[:period]) / period
    for value in values[period:]:
        result += alpha * (value - result)
    return result


def classify_trend(candles, interval):
    rows = _validate(candles, interval, min_rows=50)
    closes = [x["close"] for x in rows]
    fast, slow = _ema(closes, 20), _ema(closes, 50)
    if fast is None or slow is None:
        return {"direction": "UNKNOWN", "close_time_ms": rows[-1]["close_time_ms"]}
    if closes[-1] > fast > slow:
        direction = "BULLISH"
    elif closes[-1] < fast < slow:
        direction = "BEARISH"
    else:
        direction = "NEUTRAL"
    return {"direction": direction, "ema20": fast, "ema50": slow,
            "close": closes[-1], "close_time_ms": rows[-1]["close_time_ms"]}


def _atr(rows, period=14):
    if len(rows) < period + 1:
        return None
    tr = []
    for prev, cur in zip(rows[-period-1:-1], rows[-period:]):
        tr.append(max(cur["high"] - cur["low"],
                      abs(cur["high"] - prev["close"]),
                      abs(cur["low"] - prev["close"])))
    return sum(tr) / period


def detect_order_blocks_30m(candles, *, lookback=40, impulse_atr=1.2, bos_lookback=10):
    """Return unmitigated OB zones confirmed by displacement and close BOS.

    Zone is the full range of the last opposing candle. Uses only supplied,
    already-closed candles; callers must pass a contiguous closed series.
    """
    rows = _validate(candles, "30m", min_rows=max(16, bos_lookback + 2))
    start = max(1, len(rows) - lookback)
    zones = []
    for i in range(start + 1, len(rows)):
        cur, origin = rows[i], rows[i - 1]
        atr = _atr(rows[:i + 1])
        if atr is None or atr <= 0:
            continue
        body = abs(cur["close"] - cur["open"])
        prior = rows[max(0, i - bos_lookback):i]
        if len(prior) < bos_lookback:
            continue
        bull = (cur["close"] > cur["open"] and origin["close"] < origin["open"]
                and body >= impulse_atr * atr
                and cur["close"] > max(x["high"] for x in prior))
        bear = (cur["close"] < cur["open"] and origin["close"] > origin["open"]
                and body >= impulse_atr * atr
                and cur["close"] < min(x["low"] for x in prior))
        if not (bull or bear):
            continue
        kind = "BULLISH" if bull else "BEARISH"
        lo, hi = origin["low"], origin["high"]
        # A later close fully through the zone invalidates it; wicks alone do not.
        later = rows[i + 1:]
        if kind == "BULLISH":
            mitigated = any(x["close"] < lo for x in later)
        else:
            mitigated = any(x["close"] > hi for x in later)
        if not mitigated:
            zones.append({"type": kind, "low": lo, "high": hi,
                          "formed_close_time_ms": cur["close_time_ms"],
                          "displacement_atr": body / atr})
    return zones


def _nearest_swing_stop(rows, side, entry, atr, buffer_atr=0.2):
    # Confirmed 2-left/2-right pivots only; final two candles cannot be pivots yet.
    pivots = []
    for i in range(2, len(rows) - 2):
        window = rows[i - 2:i + 3]
        if side == "LONG" and all(rows[i]["low"] < x["low"] for j, x in enumerate(window) if j != 2):
            if rows[i]["low"] < entry:
                pivots.append(rows[i]["low"])
        if side == "SHORT" and all(rows[i]["high"] > x["high"] for j, x in enumerate(window) if j != 2):
            if rows[i]["high"] > entry:
                pivots.append(rows[i]["high"])
    if not pivots:
        return None
    return max(pivots) - atr * buffer_atr if side == "LONG" else min(pivots) + atr * buffer_atr


def build_mtf_setup(candles_4h, candles_1h, candles_30m, candles_15m, *,
                    entry_index=None, breakout_lookback=4, stop_buffer_atr=0.2):
    """Build a LONG/SHORT candidate; no exchange calls or order submission."""
    four = classify_trend(candles_4h, "4h")
    one = classify_trend(candles_1h, "1h")
    if four["direction"] not in ("BULLISH", "BEARISH") or one["direction"] != four["direction"]:
        return {"status": "BLOCKED", "reason": "HTF_TREND_NOT_ALIGNED",
                "trend_4h": four, "trend_1h": one}
    side = "LONG" if four["direction"] == "BULLISH" else "SHORT"
    rows30 = _validate(candles_30m, "30m", min_rows=16)
    rows15 = _validate(candles_15m, "15m", min_rows=max(30, breakout_lookback + 2))
    if entry_index is None:
        entry_index = len(rows15) - 1
    if not isinstance(entry_index, int) or entry_index < breakout_lookback or entry_index >= len(rows15):
        return {"status": "BLOCKED", "reason": "INVALID_ENTRY_INDEX"}
    trigger = rows15[entry_index]
    # All higher-timeframe context must be available at the trigger candle close,
    # not merely at the end of the supplied arrays (prevents historical look-ahead).
    signal_close = trigger["close_time_ms"]
    for interval_name, trend in (("4h", four), ("1h", one)):
        if trend["close_time_ms"] > signal_close:
            return {"status": "BLOCKED", "reason": "FUTURE_HTF_CANDLE", "timeframe": interval_name}
    if rows30[-1]["close_time_ms"] > signal_close:
        return {"status": "BLOCKED", "reason": "FUTURE_30M_CANDLE"}
    prior = rows15[entry_index - breakout_lookback:entry_index]
    if len(prior) != breakout_lookback:
        return {"status": "BLOCKED", "reason": "INSUFFICIENT_15M_HISTORY"}
    if side == "LONG":
        triggered = trigger["close"] > trigger["open"] and trigger["close"] > max(x["high"] for x in prior)
    else:
        triggered = trigger["close"] < trigger["open"] and trigger["close"] < min(x["low"] for x in prior)
    if not triggered:
        return {"status": "BLOCKED", "reason": "15M_CLOSE_TRIGGER_NOT_CONFIRMED",
                "side": side, "trend_4h": four, "trend_1h": one}
    entry = trigger["close"]
    zones = detect_order_blocks_30m(rows30)
    if side == "LONG":
        targets = sorted((z for z in zones if z["type"] == "BEARISH" and z["low"] > entry),
                         key=lambda z: z["low"])
    else:
        targets = sorted((z for z in zones if z["type"] == "BULLISH" and z["high"] < entry),
                         key=lambda z: z["high"], reverse=True)
    if not targets:
        return {"status": "BLOCKED", "reason": "NO_OPPOSING_30M_ORDER_BLOCK_TARGET",
                "side": side, "trend_4h": four, "trend_1h": one}
    atr15 = _atr(rows15[:entry_index + 1])
    if atr15 is None:
        return {"status": "BLOCKED", "reason": "INSUFFICIENT_15M_ATR"}
    stop = _nearest_swing_stop(rows15[:entry_index + 1], side, entry, atr15, stop_buffer_atr)
    if stop is None or (side == "LONG" and not stop < entry) or (side == "SHORT" and not stop > entry):
        return {"status": "BLOCKED", "reason": "NO_CONFIRMED_15M_SWING_STOP"}
    risk = abs(entry - stop)
    sign = 1 if side == "LONG" else -1
    final_target = targets[0]["low"] if side == "LONG" else targets[0]["high"]
    if (side == "LONG" and final_target <= entry + 2 * risk) or (side == "SHORT" and final_target >= entry - 2 * risk):
        return {"status": "BLOCKED", "reason": "30M_OB_TARGET_BEFORE_TP2"}
    return {
        "status": "CANDIDATE", "side": side, "entry_reference": entry,
        "stop_loss": stop, "risk_per_unit": risk,
        "tp1": entry + sign * risk, "tp2": entry + sign * 2 * risk,
        "tp_final": final_target, "tp_final_type": "30M_OPPOSING_ORDER_BLOCK",
        "order_block_30m": targets[0],
        "trend_4h": four, "trend_1h": one,
        "trigger_15m_close_time_ms": trigger["close_time_ms"],
        "trigger_15m_index": entry_index,
        "trade_entry_authorized": False, "order_submitted": False,
        "execution_mode": "RESEARCH_PAPER_ONLY",
    }
