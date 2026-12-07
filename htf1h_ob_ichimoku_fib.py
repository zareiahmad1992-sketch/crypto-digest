"""Deterministic 1H OB + 15m Ichimoku/BOS + Fibonacci helpers.

Research-only primitives. All functions consume CLOSED candles only.
Candle schema: time (ms), open, high, low, close, volume.
"""
from __future__ import annotations

from typing import Sequence

COHORT_15 = (
    "btc_usdt", "eth_usdt", "sol_usdt", "bnb_usdt", "xrp_usdt",
    "ada_usdt", "ltc_usdt", "doge_usdt", "link_usdt", "avax_usdt",
    "bch_usdt", "trx_usdt", "dot_usdt", "uni_usdt", "xlm_usdt",
)


def _tr(candles: Sequence[dict], i: int) -> float:
    c = candles[i]
    prev_close = float(candles[i - 1]["close"]) if i else float(c["open"])
    return max(float(c["high"]) - float(c["low"]),
               abs(float(c["high"]) - prev_close),
               abs(float(c["low"]) - prev_close))


def atr(candles: Sequence[dict], period: int = 14, end: int | None = None) -> float | None:
    """Simple mean of the last period true ranges ending at end (inclusive)."""
    end = len(candles) - 1 if end is None else end
    if period < 1 or end + 1 < period:
        return None
    return sum(_tr(candles, i) for i in range(end - period + 1, end + 1)) / period


def confirmed_swings(candles: Sequence[dict], left: int = 2, right: int = 2):
    """Return (index, price) swing highs/lows; index is usable only at i+right."""
    highs, lows = [], []
    for i in range(left, len(candles) - right):
        h, l = float(candles[i]["high"]), float(candles[i]["low"])
        window = candles[i-left:i+right+1]
        if h >= max(float(x["high"]) for x in window) and any(
                h > float(x["high"]) for x in window if x is not candles[i]):
            highs.append((i, h, i + right))
        if l <= min(float(x["low"]) for x in window) and any(
                l < float(x["low"]) for x in window if x is not candles[i]):
            lows.append((i, l, i + right))
    return highs, lows


def latest_order_block(candles: Sequence[dict], side: str, lookback: int = 40,
                       atr_period: int = 14, impulse_body_atr: float = 1.8,
                       min_impulse_bars: int = 2, zone: str = "full"):
    """Find the latest OB in the last 30-50 bars using a confirmed BOS impulse."""
    side = side.upper()
    if side not in ("LONG", "SHORT"):
        raise ValueError("side must be LONG or SHORT")
    if not 30 <= lookback <= 50:
        raise ValueError("lookback must be between 30 and 50")
    if zone not in ("full", "body"):
        raise ValueError("zone must be 'full' or 'body'")
    total = len(candles)
    if total < max(lookback, atr_period + min_impulse_bars + 5):
        return None

    offset = total - lookback
    window = candles[offset:]
    n = len(window)
    highs, lows = confirmed_swings(window, 2, 2)
    direction = 1 if side == "LONG" else -1

    for end_local in range(n - 1, min_impulse_bars, -1):
        run_start = end_local
        while run_start > 0:
            c = window[run_start]
            body_dir = (1 if float(c["close"]) > float(c["open"])
                        else -1 if float(c["close"]) < float(c["open"]) else 0)
            if body_dir != direction:
                break
            run_start -= 1
        first_local = run_start + 1
        run_len = end_local - first_local + 1
        if run_len < min_impulse_bars or first_local <= 0:
            continue

        impulse_body = sum(
            abs(float(window[j]["close"]) - float(window[j]["open"]))
            for j in range(first_local, end_local + 1)
        )
        end_absolute = offset + end_local
        a = atr(candles, atr_period, end_absolute)
        if not a or impulse_body <= impulse_body_atr * a:
            continue

        pivots = highs if side == "LONG" else lows
        prior = [p for p in pivots if p[0] < first_local and p[2] < first_local]
        if not prior:
            continue
        level = prior[-1][1]
        close = float(window[end_local]["close"])
        if (side == "LONG" and close <= level) or (side == "SHORT" and close >= level):
            continue

        ob_local = first_local - 1
        ob = window[ob_local]
        ob_dir = (1 if float(ob["close"]) > float(ob["open"])
                  else -1 if float(ob["close"]) < float(ob["open"]) else 0)
        if ob_dir != -direction:
            continue
        if zone == "body":
            low, high = sorted((float(ob["open"]), float(ob["close"])))
        else:
            low, high = float(ob["low"]), float(ob["high"])

        return {
            "side": side, "index": offset + ob_local, "time": int(ob["time"]),
            "low": low, "high": high, "zone_type": zone,
            "impulse_start_index": offset + first_local,
            "impulse_end_index": end_absolute,
            "impulse_body_sum": impulse_body, "atr_1h": a,
            "broken_swing": level, "detected_at_index": end_absolute,
            "touched": False, "invalidated": False,
        }
    return None


def update_ob_lifecycle(ob: dict, candle: dict) -> dict:
    """Mark first zone touch; invalidate only after a touch and a full close
    beyond the distal edge (LONG below OB low; SHORT above OB high).
    """
    state = dict(ob)
    if state.get("invalidated"):
        return state
    lo, hi = float(state["low"]), float(state["high"])
    touched_now = float(candle["low"]) <= hi and float(candle["high"]) >= lo
    state["touched"] = bool(state.get("touched")) or touched_now
    close = float(candle["close"])
    broken = close < lo if state["side"] == "LONG" else close > hi
    if state["touched"] and broken:
        state["invalidated"] = True
        state["invalidated_at"] = int(candle["time"])
    return state


def _midpoint(candles: Sequence[dict], end: int, period: int):
    start = end - period + 1
    if start < 0:
        return None
    hi = max(float(x["high"]) for x in candles[start:end+1])
    lo = min(float(x["low"]) for x in candles[start:end+1])
    return (hi + lo) / 2.0


def ichimoku_values(candles: Sequence[dict]):
    """Current Tenkan/Kijun and Kumo aligned with its 26-bar displacement."""
    i = len(candles) - 1
    if i < 77:  # Senkou B's 52-bar window ends 26 candles before current
        return None
    tenkan = _midpoint(candles, i, 9)
    kijun = _midpoint(candles, i, 26)
    tenkan_at_cloud = _midpoint(candles, i - 26, 9)
    kijun_at_cloud = _midpoint(candles, i - 26, 26)
    span_b = _midpoint(candles, i - 26, 52)
    if None in (tenkan, kijun, tenkan_at_cloud, kijun_at_cloud, span_b):
        return None
    span_a = (tenkan_at_cloud + kijun_at_cloud) / 2.0
    return {"tenkan": tenkan, "kijun": kijun, "senkou_a": span_a,
            "senkou_b": span_b, "cloud_top": max(span_a, span_b),
            "cloud_bottom": min(span_a, span_b)}


def ichimoku_filter_1h(candles: Sequence[dict], side: str, previous: dict | None = None):
    """1H regime with properly time-aligned Kumo; no Chikou condition."""
    ichi = ichimoku_values(candles)
    if not ichi:
        return False
    close = float(candles[-1]["close"])
    if side.upper() == "LONG":
        above = close > ichi["cloud_top"]
        exited = bool(previous and float(previous["close"]) <= float(previous["cloud_top"])
                      and close > ichi["cloud_top"] and ichi["senkou_a"] > ichi["senkou_b"])
        return above or exited
    if side.upper() == "SHORT":
        below = close < ichi["cloud_bottom"]
        exited = bool(previous and float(previous["close"]) >= float(previous["cloud_bottom"])
                      and close < ichi["cloud_bottom"] and ichi["senkou_a"] < ichi["senkou_b"])
        return below or exited
    raise ValueError("side must be LONG or SHORT")


def ichimoku_filter_15m(candles: Sequence[dict], side: str):
    """15m momentum only; deliberately does not require price outside Kumo."""
    ichi = ichimoku_values(candles)
    if not ichi:
        return False
    close = float(candles[-1]["close"])
    if side.upper() == "LONG":
        return ichi["tenkan"] > ichi["kijun"] and close > ichi["kijun"]
    if side.upper() == "SHORT":
        return ichi["tenkan"] < ichi["kijun"] and close < ichi["kijun"]
    raise ValueError("side must be LONG or SHORT")


def volume_confirmed(candles: Sequence[dict], multiple: float = 1.1, period: int = 20):
    """Signal candle volume >= multiple * mean of the preceding period bars."""
    if len(candles) < period + 1:
        return False
    baseline = sum(float(x["volume"]) for x in candles[-period-1:-1]) / period
    return baseline > 0 and float(candles[-1]["volume"]) >= multiple * baseline


def local_bos_15m(candles: Sequence[dict], side: str, left: int = 2, right: int = 2):
    """Latest already-confirmed minor swing; BOS requires a close crossing it."""
    if len(candles) < left + right + 3:
        return False, None
    highs, lows = confirmed_swings(candles[:-1], left, right)
    if side.upper() == "LONG":
        eligible = [p for p in highs if p[2] <= len(candles) - 2]
        if not eligible:
            return False, None
        level = eligible[-1][1]
        return (float(candles[-1]["close"]) > level and
                float(candles[-2]["close"]) <= level), level
    if side.upper() == "SHORT":
        eligible = [p for p in lows if p[2] <= len(candles) - 2]
        if not eligible:
            return False, None
        level = eligible[-1][1]
        return (float(candles[-1]["close"]) < level and
                float(candles[-2]["close"]) >= level), level
    raise ValueError("side must be LONG or SHORT")


def confirm_15m_entry(candles: Sequence[dict], ob: dict, side: str,
                      next_open: float, atr_15m: float,
                      volume_multiple: float = 1.1, volume_period: int = 20,
                      valid_from_ms: int | None = None,
                      prior_touch_time: int | None = None):
    """Return a confirmed next-open entry only when OB was touched BEFORE BOS.

    candles must end at the just-closed 15m signal candle. next_open is the
    following candle's open, supplied by the caller only after that candle starts.
    """
    if ob.get("invalidated"):
        return None
    side = side.upper()
    signal = candles[-1]
    if prior_touch_time is None:
        prior_touches = [
            int(c["time"]) for c in candles[:-1]
            if int(c["time"]) > int(ob["time"])
            and (valid_from_ms is None or int(c["time"]) >= valid_from_ms)
            and float(c["low"]) <= float(ob["high"])
            and float(c["high"]) >= float(ob["low"])
        ]
        prior_touch_time = prior_touches[0] if prior_touches else None
    if (prior_touch_time is None or prior_touch_time >= int(signal["time"])
            or prior_touch_time <= int(ob["time"])
            or (valid_from_ms is not None and prior_touch_time < valid_from_ms)):
        return None
    if not ichimoku_filter_15m(candles, side):
        return None
    if not volume_confirmed(candles, volume_multiple, volume_period):
        return None
    bos, level = local_bos_15m(candles, side)
    if not bos:
        return None
    if not entry_distance_ok(next_open, ob, side, atr_15m, 0.5):
        return None
    return {
        "side": side, "entry": float(next_open),
        "signal_time": int(signal["time"]),
        "zone_touch_time": int(prior_touch_time),
        "bos_level": float(level), "atr_15m": float(atr_15m),
        "entry_edge_distance_atr": abs(
            float(next_open) - (float(ob["high"]) if side == "LONG" else float(ob["low"]))
        ) / float(atr_15m),
    }


def entry_distance_ok(entry: float, ob: dict, side: str, atr_15m: float,
                      max_atr: float = 0.5) -> bool:
    if atr_15m <= 0:
        return False
    edge = float(ob["high"]) if side.upper() == "LONG" else float(ob["low"])
    return abs(float(entry) - edge) <= max_atr * atr_15m


def structural_stop(entry: float, ob: dict, side: str, atr_1h: float,
                    buffer_atr: float = 0.25, support: float | None = None,
                    resistance: float | None = None):
    """Place stop beyond the more protective 1H OB/SR boundary plus ATR buffer."""
    if atr_1h <= 0:
        raise ValueError("atr_1h must be positive")
    side = side.upper()
    if side == "LONG":
        levels = [float(ob["low"])]
        if support is not None and float(support) < float(entry):
            levels.append(float(support))
        stop = min(levels) - buffer_atr * atr_1h
    elif side == "SHORT":
        levels = [float(ob["high"])]
        if resistance is not None and float(resistance) > float(entry):
            levels.append(float(resistance))
        stop = max(levels) + buffer_atr * atr_1h
    else:
        raise ValueError("side must be LONG or SHORT")
    distance_pct = abs(float(entry) - stop) / float(entry)
    return stop, distance_pct


def stop_distance_ok(distance_pct: float, minimum: float = 0.008,
                     maximum: float = 0.035) -> bool:
    return minimum <= distance_pct <= maximum


def fibonacci_targets(swing_start: float, swing_end: float, side: str):
    """Trend-continuation extensions 1.382/1.500/1.618 from the OB-creating impulse."""
    start, end = float(swing_start), float(swing_end)
    side = side.upper()
    if side not in ("LONG", "SHORT"):
        raise ValueError("side must be LONG or SHORT")
    if (side == "LONG" and end <= start) or (side == "SHORT" and end >= start):
        raise ValueError("swing anchors must follow the trade direction")
    span = abs(end - start)
    ratios = (1.382, 1.500, 1.618)
    sign = 1 if side == "LONG" else -1
    return {r: end + sign * span * (r - 1.0) for r in ratios}


def fib_tp1_gate(entry: float, stop: float, targets: dict, side: str,
                 fee_rate: float, slippage_rate: float, min_net_r: float = 1.1,
                 cost_multiplier: float = 1.0):
    """TP1 net reward/R after round-trip taker fees and slippage."""
    risk = abs(float(entry) - float(stop))
    if risk <= 0:
        return False, None
    tp1 = targets[1.382]
    gross = (tp1 - entry) if side.upper() == "LONG" else (entry - tp1)
    round_trip_cost = (2 * float(fee_rate) + 2 * float(slippage_rate)) * float(entry) * float(cost_multiplier)
    net_r = (gross - round_trip_cost) / risk
    return net_r >= min_net_r, net_r


def excursion_metrics(candles: Sequence[dict], entry: float, stop: float,
                     side: str, start_ms: int, end_ms: int):
    """Positive MAE/MFE magnitudes in initial-risk R, direction-correct."""
    side = side.upper()
    if side not in ("LONG", "SHORT"):
        raise ValueError("side must be LONG or SHORT")
    risk = abs(float(entry) - float(stop))
    if risk <= 0:
        raise ValueError("entry and stop must differ")
    path = [c for c in candles if int(start_ms) <= int(c["time"]) <= int(end_ms)]
    if not path:
        return {"mae_r": 0.0, "mfe_r": 0.0, "excursion_candles": 0}
    if side == "LONG":
        mae = max(max(0.0, float(entry) - float(c["low"])) for c in path) / risk
        mfe = max(max(0.0, float(c["high"]) - float(entry)) for c in path) / risk
    else:
        mae = max(max(0.0, float(c["high"]) - float(entry)) for c in path) / risk
        mfe = max(max(0.0, float(entry) - float(c["low"])) for c in path) / risk
    return {"mae_r": mae, "mfe_r": mfe, "excursion_candles": len(path)}


def path_event_metrics(candles, entry, stop, side, start_ms, end_ms, targets):
    """Timestamp excursion extrema and first TP/initial-stop touches; same-bar order is ambiguous."""
    side = side.upper()
    path = [c for c in candles if int(start_ms) <= int(c['time']) <= int(end_ms)]
    risk = abs(float(entry) - float(stop))
    if risk <= 0:
        raise ValueError('entry and stop must differ')
    if side not in ('LONG', 'SHORT'):
        raise ValueError('side must be LONG or SHORT')
    if not path:
        return {'mae_time_ms': None, 'mfe_time_ms': None, 'initial_stop_touch_ms': None,
                'tp1_touch_ms': None, 'tp2_touch_ms': None, 'tp3_touch_ms': None,
                'tp1_vs_stop_order': 'NEITHER'}
    adverse = [max(0.0, (float(entry) - float(c['low'])) if side == 'LONG' else (float(c['high']) - float(entry))) for c in path]
    favorable = [max(0.0, (float(c['high']) - float(entry)) if side == 'LONG' else (float(entry) - float(c['low']))) for c in path]
    mae_idx, mfe_idx = adverse.index(max(adverse)), favorable.index(max(favorable))
    stop_hits = [int(c['time']) for c in path if (float(c['low']) <= float(stop) if side == 'LONG' else float(c['high']) >= float(stop))]
    target_hits = {}
    for n, target in enumerate(targets, 1):
        hits = [int(c['time']) for c in path if (float(c['high']) >= float(target) if side == 'LONG' else float(c['low']) <= float(target))]
        target_hits[f'tp{n}_touch_ms'] = hits[0] if hits else None
    stop_ms, tp1_ms = (stop_hits[0] if stop_hits else None), target_hits['tp1_touch_ms']
    if stop_ms is None or tp1_ms is None:
        order = 'NEITHER' if stop_ms is None and tp1_ms is None else ('STOP_ONLY' if tp1_ms is None else 'TP1_ONLY')
    elif stop_ms == tp1_ms:
        order = 'SAME_CANDLE_AMBIGUOUS'
    else:
        order = 'TP1_FIRST' if tp1_ms < stop_ms else 'STOP_FIRST'
    return {'mae_time_ms': int(path[mae_idx]['time']), 'mfe_time_ms': int(path[mfe_idx]['time']),
            'mae_bars_from_entry': mae_idx, 'mfe_bars_from_entry': mfe_idx,
            'initial_stop_touch_ms': stop_ms, **target_hits, 'tp1_vs_stop_order': order,
            'ambiguous_same_bar': order == 'SAME_CANDLE_AMBIGUOUS'}
