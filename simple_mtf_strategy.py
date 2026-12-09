"""Minimal, deterministic four-timeframe trading context.

Each symbol independently defines direction from its own closed 4H and 1H candles.
30m supplies the opposing structural target; 15m entry triggers remain in
futures_alerts.py. BTC is contextual market information, never a global direction gate.
"""
from __future__ import annotations

from htf1h_ob_ichimoku_fib import latest_order_block


def aligned_direction(symbol_4h: str, symbol_1h: str):
    """Return direction only when this symbol's own 4H and 1H trends agree."""
    values = [str(x or "UNKNOWN").upper() for x in (symbol_4h, symbol_1h)]
    if values == ["BULLISH", "BULLISH"]:
        return "BULLISH"
    if values == ["BEARISH", "BEARISH"]:
        return "BEARISH"
    return None


def opposing_order_block(candles_30m, side: str, max_age_bars: int = 24):
    """Return a fresh opposing 30m BOS order block for the final target."""
    if len(candles_30m) < 40:
        return None
    ob_side = "SHORT" if side.upper() == "LONG" else "LONG"
    ob = latest_order_block(candles_30m, ob_side, lookback=40)
    if not ob or ob.get("invalidated"):
        return None
    detected_at = int(ob.get("detected_at_index", ob["index"]))
    current_index = len(candles_30m) - 1
    if detected_at < 0 or detected_at > current_index:
        return None
    if current_index - detected_at > max_age_bars:
        return None
    for candle in candles_30m[detected_at + 1:]:
        intersects = (float(candle["low"]) <= float(ob["high"]) and
                      float(candle["high"]) >= float(ob["low"]))
        if intersects:
            return None
    return ob


def order_block_target(ob: dict, side: str):
    """Use the near edge of the opposing OB as TP3 (first price reached)."""
    if not isinstance(ob, dict):
        return None
    side = side.upper()
    if side == "LONG":
        return float(ob["low"])
    if side == "SHORT":
        return float(ob["high"])
    return None
