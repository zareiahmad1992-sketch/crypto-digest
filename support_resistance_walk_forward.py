"""Leakage-resistant walk-forward evaluation for the research S/R detector.

Each detector snapshot receives only candles closed by that timestamp. Future
candles are isolated to outcome labeling. This is not a trade simulator.
"""
from __future__ import annotations

from statistics import median
from support_resistance import detect_support_resistance


def _valid(row):
    try:
        values = [float(row[k]) for k in ("open", "high", "low", "close", "volume")]
        o, h, low, close, volume = values
        return (all(x == x and abs(x) != float("inf") for x in values)
                and volume >= 0 and h >= max(o, low, close)
                and low <= min(o, close))
    except (KeyError, TypeError, ValueError):
        return False


def _label(level, future, horizon, atr, reaction_atr, break_atr, confirmations):
    role, center = level["role"], float(level["center"])
    lower, upper = float(level["low"]), float(level["high"])
    reaction_distance = max(atr * reaction_atr, center * 1e-8)
    break_buffer = max(atr * break_atr, center * 1e-8)
    touched, first_touch, break_run = False, None, 0

    for offset, candle in enumerate(future[:horizon], 1):
        if not _valid(candle):
            break_run = 0
            continue
        low, high, close = (float(candle[k]) for k in ("low", "high", "close"))
        if not touched and low <= upper and high >= lower:
            touched, first_touch = True, offset
        if role == "SUPPORT":
            reacted = close >= center + reaction_distance
            broken = close < lower - break_buffer
        else:
            reacted = close <= center - reaction_distance
            broken = close > upper + break_buffer
        break_run = break_run + 1 if broken else 0
        if break_run >= confirmations:
            return {"outcome": "BREAK", "touched": touched,
                    "first_touch": first_touch, "bars_to_event": offset}
        if touched and reacted:
            return {"outcome": "REACTION", "touched": True,
                    "first_touch": first_touch, "bars_to_event": offset}

    return {"outcome": "UNRESOLVED" if touched else "NO_TOUCH",
            "touched": touched, "first_touch": first_touch, "bars_to_event": None}


def walk_forward_evaluate(rows, start_index=None, horizon=24,
                          reaction_atr=0.5, break_atr=0.2,
                          break_confirmations=2, detector_kwargs=None):
    """Score active levels on later candles; overlapping snapshots remain distinct.

    The last `horizon` bars are excluded because their outcomes are not yet
    observable. This function reports level-observations, not independent
    trades or a strategy win rate.
    """
    if not isinstance(rows, list):
        raise TypeError("rows must be a list")
    if not isinstance(horizon, int) or horizon < 1:
        raise ValueError("horizon must be a positive integer")
    if not isinstance(break_confirmations, int) or break_confirmations < 1:
        raise ValueError("break_confirmations must be a positive integer")
    if not all(isinstance(x, (int, float)) and x > 0
               for x in (reaction_atr, break_atr)):
        raise ValueError("outcome thresholds must be positive")
    kwargs = dict(detector_kwargs or {})
    first = start_index
    if first is None:
        first = kwargs.get("atr_period", 14) + kwargs.get("left", 3) + kwargs.get("right", 3)
    if not isinstance(first, int) or first < 0:
        raise ValueError("start_index must be a non-negative integer")

    observations, snapshots = [], 0
    for index in range(first, len(rows) - horizon):
        if not _valid(rows[index]):
            continue
        # No candle after index can enter the detector's input.
        snapshot = detect_support_resistance(rows[:index + 1], **kwargs)
        snapshots += 1
        atr = float(snapshot.get("atr") or 0)
        if atr <= 0:
            continue
        future = rows[index + 1:index + 1 + horizon]
        for level in snapshot.get("levels", []):
            if level.get("status") != "ACTIVE":
                continue
            label = _label(level, future, horizon, atr, reaction_atr,
                           break_atr, break_confirmations)
            observations.append({
                "snapshot_index": index,
                "role": level["role"],
                "center": level["center"],
                "distance_atr": level["distance_atr"],
                **label,
            })

    touched = [x for x in observations if x["touched"]]
    reactions = sum(x["outcome"] == "REACTION" for x in touched)
    breaks = sum(x["outcome"] == "BREAK" for x in touched)
    distances = [x["distance_atr"] for x in observations]
    return {
        "snapshots": snapshots,
        "level_observations": len(observations),
        "touched_observations": len(touched),
        "reactions": reactions,
        "breaks": breaks,
        "unresolved_touches": sum(x["outcome"] == "UNRESOLVED" for x in touched),
        "no_touch": sum(x["outcome"] == "NO_TOUCH" for x in observations),
        "reaction_rate_on_touches": reactions / len(touched) if touched else None,
        "break_rate_on_touches": breaks / len(touched) if touched else None,
        "median_distance_atr": median(distances) if distances else None,
        "observations": observations,
        "methodology": "prefix-only detection; future-only labels; overlapping snapshots are not independent trades",
    }
