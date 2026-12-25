"""Isolated HTMA SHORT confirmation using bearish EMA trend and MACD."""
from __future__ import annotations

EMA_FAST, EMA_SLOW = 50, 200
MACD_FAST, MACD_SLOW, MACD_SIGNAL = 12, 26, 9


def ema(values, period):
    if not values:
        return []
    alpha = 2.0 / (period + 1.0)
    out = [float(values[0])]
    for value in values[1:]:
        out.append(alpha * float(value) + (1.0 - alpha) * out[-1])
    return out


def short_trend_macd_confirmed(candles, signal):
    """Confirm bearish EMA50/EMA200 and MACD on the signal's closed candle."""
    if str(signal.get("direction", "")).upper() != "SHORT":
        return False
    stamp = int(signal.get("timestamp_ms") or 0)
    index = next((i for i, c in enumerate(candles)
                  if int(c.get("timestamp_ms") or 0) == stamp), None)
    if index is None or index < EMA_SLOW - 1:
        return False
    closes = [float(c["close"]) for c in candles[:index + 1]]
    trend_fast, trend_slow = ema(closes, EMA_FAST), ema(closes, EMA_SLOW)
    macd_fast, macd_slow = ema(closes, MACD_FAST), ema(closes, MACD_SLOW)
    macd_line = [a - b for a, b in zip(macd_fast, macd_slow)]
    macd_signal = ema(macd_line, MACD_SIGNAL)
    return (trend_fast[-1] < trend_slow[-1]
            and closes[-1] < trend_fast[-1]
            and macd_line[-1] < macd_signal[-1]
            and macd_line[-1] < 0.0)
