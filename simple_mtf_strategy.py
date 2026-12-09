"""Minimal, deterministic four-timeframe trading context.

4H + 1H define direction; 30m supplies the opposing structural target;
15m entry triggers remain in futures_alerts.py. Only closed candles are used.
"""
from __future__ import annotations

from htf1h_ob_ichimoku_fib import latest_order_block


def aligned_direction(btc_4h: str, btc_1h: str, symbol_4h: str, symbol_1h: str):
    values = [str(x or "UNKNOWN").upper() for x in
              (btc_4h, btc_1h, symbol_4h, symbol_1h)]
    if values.count("BULLISH") == 4:
        return "BULLISH"
    if values.count("BEARISH") == 4:
        return "BEARISH"
    return None


def opposing_order_block(candles_30m, side: str):
    """Return a fresh opposing 30m BOS order block for the final target."""
    if len(candles_30m) < 40:
        return None
    ob_side = "SHORT" if side.upper() == "LONG" else "LONG"
    ob = latest_order_block(candles_30m, ob_side, lookback=40)
    if not ob or ob.get("invalidated"):
        return None
    # Ignore the OB-creating impulse itself; only later revisits consume the zone.
    detected_at = int(ob.get("detected_at_index", ob["index"]))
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
