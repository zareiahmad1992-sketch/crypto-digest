"""BTC-only three-stage market analysis. Closed OHLCV bars, oldest first."""
from math import isfinite, sqrt


def _ema(values, period):
    if period <= 0 or len(values) < period:
        return None
    alpha = 2.0 / (period + 1.0)
    value = sum(values[:period]) / period
    for item in values[period:]:
        value = alpha * item + (1.0 - alpha) * value
    return value


def _true_ranges(candles):
    ranges = []
    for i in range(1, len(candles)):
        cur, prev = candles[i], candles[i - 1]
        high, low, previous_close = (
            float(cur["high"]), float(cur["low"]), float(prev["close"])
        )
        ranges.append(max(
            high - low,
            abs(high - previous_close),
            abs(low - previous_close),
        ))
    return ranges


def _wilder_smooth(values, period):
    """Return Wilder's smoothed sums, seeded with the first period's sum."""
    if period <= 0 or len(values) < period:
        return []
    out = [sum(values[:period])]
    for value in values[period:]:
        out.append(out[-1] - out[-1] / period + value)
    return out


def _atr(candles, period=14):
    """Wilder ATR, seeded by the arithmetic mean of the first period TRs."""
    if period <= 0 or len(candles) < period + 1:
        return None
    ranges = _true_ranges(candles)
    if len(ranges) < period:
        return None
    value = sum(ranges[:period]) / period
    for current in ranges[period:]:
        value = ((period - 1) * value + current) / period
    return value


def _dmi_adx(candles, period=14):
    if period <= 0 or len(candles) < 2 * period + 1:
        return None
    plus_dm, minus_dm = [], []
    for i in range(1, len(candles)):
        cur, prev = candles[i], candles[i - 1]
        up = float(cur["high"]) - float(prev["high"])
        down = float(prev["low"]) - float(cur["low"])
        plus_dm.append(up if up > down and up > 0 else 0.0)
        minus_dm.append(down if down > up and down > 0 else 0.0)

    tr_s = _wilder_smooth(_true_ranges(candles), period)
    plus_s = _wilder_smooth(plus_dm, period)
    minus_s = _wilder_smooth(minus_dm, period)
    dx = []
    pdi = mdi = 0.0
    for tr, plus, minus in zip(tr_s, plus_s, minus_s):
        if tr <= 0:
            pdi = mdi = 0.0
            dx.append(0.0)
            continue
        pdi, mdi = 100.0 * plus / tr, 100.0 * minus / tr
        denominator = pdi + mdi
        dx.append(100.0 * abs(pdi - mdi) / denominator if denominator else 0.0)

    if len(dx) < period:
        return None
    adx = sum(dx[:period]) / period
    for value in dx[period:]:
        adx = ((period - 1) * adx + value) / period
    return {"plus_di": pdi, "minus_di": mdi, "adx": adx}


def _swings(candles, left=2, right=2):
    """Confirmed pivots only; a pivot is emitted after its right-side bars close."""
    highs, lows = [], []
    for i in range(left, len(candles) - right):
        high = float(candles[i]["high"])
        low = float(candles[i]["low"])
        window = candles[i-left:i+right+1]
        # Strict on the left and inclusive on the right avoids duplicate pivots
        # on equal-high/equal-low plateaus.
        if all(high > float(bar["high"]) for bar in window[:left]) and all(
            high >= float(bar["high"]) for bar in window[left+1:]
        ):
            highs.append((i, high))
        if all(low < float(bar["low"]) for bar in window[:left]) and all(
            low <= float(bar["low"]) for bar in window[left+1:]
        ):
            lows.append((i, low))
    return highs, lows


def _structure_direction(candles):
    highs, lows = _swings(candles)
    if len(highs) < 2 or len(lows) < 2:
        return "UNKNOWN", highs, lows
    higher_high = highs[-1][1] > highs[-2][1]
    higher_low = lows[-1][1] > lows[-2][1]
    lower_high = highs[-1][1] < highs[-2][1]
    lower_low = lows[-1][1] < lows[-2][1]
    if higher_high and higher_low:
        return "BULLISH", highs, lows
    if lower_high and lower_low:
        return "BEARISH", highs, lows
    return "NEUTRAL", highs, lows


def _validate_candles(sets):
    for bars in sets:
        if len(bars) < 60:
            raise ValueError("each timeframe requires at least 60 closed candles")
        for bar in bars:
            if not isinstance(bar, dict):
                raise ValueError("each candle must be a dictionary")
            try:
                high, low, close = (float(bar[key]) for key in ("high", "low", "close"))
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError("candles require numeric high, low and close") from exc
            if not all(isfinite(value) and value > 0 for value in (high, low, close)):
                raise ValueError("candle high, low and close must be finite and positive")
            if high < low or not low <= close <= high:
                raise ValueError("candle must satisfy low <= close <= high")


def analyze_btc(candles_4h, candles_1h, candles_15m, *, dvol=None,
                entry=None, side=None, atr_buffer=0.25):
    """Analyze BTC direction, move size and optional structure-based risk plan.

    dvol is annualized implied volatility percent, e.g. 55 for 55%.
    Each timeframe must contain at least 60 closed candles, oldest first.
    """
    sets = (candles_4h, candles_1h, candles_15m)
    _validate_candles(sets)

    try:
        atr_buffer = float(atr_buffer)
    except (TypeError, ValueError) as exc:
        raise ValueError("atr_buffer must be a finite non-negative number") from exc
    if not isfinite(atr_buffer) or atr_buffer < 0:
        raise ValueError("atr_buffer must be a finite non-negative number")

    close4, close1 = ([float(x["close"]) for x in bars] for bars in sets[:2])
    e20_4, e50_4 = _ema(close4, 20), _ema(close4, 50)
    e20_1, e50_1 = _ema(close1, 20), _ema(close1, 50)
    dmi4, dmi1 = _dmi_adx(candles_4h), _dmi_adx(candles_1h)
    struct4, highs4, lows4 = _structure_direction(candles_4h)
    struct1, highs1, lows1 = _structure_direction(candles_1h)

    def vote(structure, ema20, ema50, dmi):
        if not dmi or ema20 is None or ema50 is None:
            return "UNKNOWN"
        if (structure == "BULLISH" and ema20 > ema50
                and dmi["plus_di"] > dmi["minus_di"]):
            return "BULLISH"
        if (structure == "BEARISH" and ema20 < ema50
                and dmi["minus_di"] > dmi["plus_di"]):
            return "BEARISH"
        return "NEUTRAL"

    vote4 = vote(struct4, e20_4, e50_4, dmi4)
    vote1 = vote(struct1, e20_1, e50_1, dmi1)
    trend = vote4 if vote4 == vote1 and vote4 != "UNKNOWN" else "NEUTRAL"
    adx = dmi1["adx"] if dmi1 else None
    strength = (
        "UNKNOWN" if adx is None
        else "STRONG" if adx >= 25
        else "WEAK" if adx < 20
        else "DEVELOPING"
    )

    atr1 = _atr(candles_1h)
    atr15 = _atr(candles_15m)
    price = close1[-1]
    expected_move = None
    if dvol is not None:
        try:
            dvol = float(dvol)
        except (TypeError, ValueError) as exc:
            raise ValueError("dvol must be finite annualized volatility percent") from exc
        if not isfinite(dvol) or not 0 < dvol < 500:
            raise ValueError("dvol must be finite annualized volatility percent")
        expected_move = price * (dvol / 100.0) * sqrt(4 / (365 * 24))

    result = {
        "symbol": "BTCUSDT",
        "trend": trend,
        "trend_4h": vote4,
        "trend_1h": vote1,
        "structure_4h": struct4,
        "structure_1h": struct1,
        "strength": strength,
        "adx_1h": adx,
        "dmi_4h": dmi4,
        "dmi_1h": dmi1,
        "ema20_4h": e20_4,
        "ema50_4h": e50_4,
        "ema20_1h": e20_1,
        "ema50_1h": e50_1,
        "movement": {
            "price": price,
            "atr_1h": atr1,
            "atr_15m": atr15,
            "atr_1h_pct": 100 * atr1 / price if atr1 is not None else None,
            "dvol_4h_expected_move": expected_move,
            "dvol_source_required": dvol is None,
        },
        "entry_plan": None,
    }

    if entry is not None:
        side = (side or "").upper()
        if side not in ("LONG", "SHORT"):
            raise ValueError("side must be LONG or SHORT")
        try:
            entry = float(entry)
        except (TypeError, ValueError) as exc:
            raise ValueError("entry must be finite and positive") from exc
        if not isfinite(entry) or entry <= 0 or atr1 is None or atr1 <= 0:
            raise ValueError("entry and ATR must be finite and positive")

        swings = lows1 if side == "LONG" else highs1
        candidates = [
            value for _, value in swings
            if (value < entry if side == "LONG" else value > entry)
        ]
        if not candidates:
            result["entry_plan"] = {
                "status": "NO_VALID_SWING", "entry": entry, "side": side
            }
        else:
            swing = max(candidates) if side == "LONG" else min(candidates)
            stop = (
                swing - atr1 * atr_buffer if side == "LONG"
                else swing + atr1 * atr_buffer
            )
            risk = abs(entry - stop)
            sign = 1 if side == "LONG" else -1
            result["entry_plan"] = {
                "status": "PLANNED",
                "entry": entry,
                "side": side,
                "swing_reference": swing,
                "stop_loss": stop,
                "targets_r": [entry + sign * risk * multiple for multiple in (1, 2, 3)],
                "risk_per_btc": risk,
                "risk_pct": 100 * risk / entry,
                "note": "R targets are fallback levels; validate nearer structure levels first.",
            }
    return result
