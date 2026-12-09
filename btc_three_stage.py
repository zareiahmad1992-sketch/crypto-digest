"""BTC-only three-stage market analysis. Closed OHLCV bars, oldest first."""
from math import sqrt


def _ema(values, period):
    if len(values) < period:
        return None
    alpha = 2.0 / (period + 1.0)
    value = sum(values[:period]) / period
    for item in values[period:]:
        value = alpha * item + (1.0 - alpha) * value
    return value


def _atr(candles, period=14):
    if len(candles) < period + 1:
        return None
    trs = []
    for i in range(1, len(candles)):
        cur, prev = candles[i], candles[i - 1]
        trs.append(max(float(cur["high"]) - float(cur["low"]),
                       abs(float(cur["high"]) - float(prev["close"])),
                       abs(float(cur["low"]) - float(prev["close"]))))
    return sum(trs[-period:]) / period


def _dmi_adx(candles, period=14):
    if len(candles) < 2 * period + 1:
        return None
    plus_dm, minus_dm, trs = [], [], []
    for i in range(1, len(candles)):
        cur, prev = candles[i], candles[i - 1]
        up = float(cur["high"]) - float(prev["high"])
        down = float(prev["low"]) - float(cur["low"])
        plus_dm.append(up if up > down and up > 0 else 0.0)
        minus_dm.append(down if down > up and down > 0 else 0.0)
        trs.append(max(float(cur["high"]) - float(cur["low"]),
                       abs(float(cur["high"]) - float(prev["close"])),
                       abs(float(cur["low"]) - float(prev["close"]))))
    def smooth(seq):
        out = [sum(seq[:period])]
        for x in seq[period:]:
            out.append(out[-1] - out[-1] / period + x)
        return out
    tr_s, p_s, m_s = smooth(trs), smooth(plus_dm), smooth(minus_dm)
    dx = []
    pdi = mdi = 0.0
    for tr, p, m in zip(tr_s, p_s, m_s):
        if tr <= 0:
            continue
        pdi, mdi = 100.0 * p / tr, 100.0 * m / tr
        denom = pdi + mdi
        dx.append(100.0 * abs(pdi - mdi) / denom if denom else 0.0)
    if len(dx) < period:
        return None
    adx = sum(dx[:period]) / period
    for x in dx[period:]:
        adx = ((adx * (period - 1)) + x) / period
    return {"plus_di": pdi, "minus_di": mdi, "adx": adx}


def _swings(candles, left=2, right=2):
    highs, lows = [], []
    for i in range(left, len(candles) - right):
        h, l = float(candles[i]["high"]), float(candles[i]["low"])
        window = candles[i-left:i+right+1]
        if all(h >= float(x["high"]) for j, x in enumerate(window) if j != left):
            highs.append((i, h))
        if all(l <= float(x["low"]) for j, x in enumerate(window) if j != left):
            lows.append((i, l))
    return highs, lows


def _structure_direction(candles):
    highs, lows = _swings(candles)
    if len(highs) < 2 or len(lows) < 2:
        return "UNKNOWN", highs, lows
    hh, hl = highs[-1][1] > highs[-2][1], lows[-1][1] > lows[-2][1]
    lh, ll = highs[-1][1] < highs[-2][1], lows[-1][1] < lows[-2][1]
    if hh and hl:
        return "BULLISH", highs, lows
    if lh and ll:
        return "BEARISH", highs, lows
    return "NEUTRAL", highs, lows


def analyze_btc(candles_4h, candles_1h, candles_15m, *, dvol=None,
                entry=None, side=None, atr_buffer=0.25):
    """Analyze BTC direction, move size and optional structure-based risk plan.

    dvol is annualized implied volatility percent, e.g. 55 for 55%.
    Every timeframe must contain at least 60 closed candles, oldest first.
    """
    sets = (candles_4h, candles_1h, candles_15m)
    for bars in sets:
        if len(bars) < 60:
            raise ValueError("each timeframe requires at least 60 closed candles")
        for bar in bars:
            for key in ("high", "low", "close"):
                if key not in bar or float(bar[key]) <= 0:
                    raise ValueError("candles require positive high/low/close")
            if float(bar["high"]) < float(bar["low"]):
                raise ValueError("candle high cannot be below low")

    close4, close1, close15 = ([float(x["close"]) for x in b] for b in sets)
    e20_4, e50_4 = _ema(close4, 20), _ema(close4, 50)
    e20_1, e50_1 = _ema(close1, 20), _ema(close1, 50)
    dmi4, dmi1 = _dmi_adx(candles_4h), _dmi_adx(candles_1h)
    struct4, highs4, lows4 = _structure_direction(candles_4h)
    struct1, highs1, lows1 = _structure_direction(candles_1h)

    def vote(struct, e20, e50, dmi):
        if not dmi or e20 is None or e50 is None:
            return "UNKNOWN"
        if struct == "BULLISH" and e20 > e50 and dmi["plus_di"] > dmi["minus_di"]:
            return "BULLISH"
        if struct == "BEARISH" and e20 < e50 and dmi["minus_di"] > dmi["plus_di"]:
            return "BEARISH"
        return "NEUTRAL"
    v4, v1 = vote(struct4, e20_4, e50_4, dmi4), vote(struct1, e20_1, e50_1, dmi1)
    trend = v4 if v4 == v1 and v4 != "UNKNOWN" else "NEUTRAL"
    adx = dmi1["adx"] if dmi1 else None
    strength = "UNKNOWN" if adx is None else ("STRONG" if adx >= 25 else "WEAK" if adx < 20 else "DEVELOPING")

    atr1, atr15 = _atr(candles_1h), _atr(candles_15m)
    price = close1[-1]
    expected = None
    if dvol is not None:
        if not 0 < float(dvol) < 500:
            raise ValueError("dvol must be annualized volatility percent")
        expected = price * (float(dvol) / 100.0) * sqrt(4 / (365 * 24))
    result = {
        "symbol": "BTCUSDT", "trend": trend, "trend_4h": v4, "trend_1h": v1,
        "structure_4h": struct4, "structure_1h": struct1,
        "strength": strength, "adx_1h": adx, "dmi_1h": dmi1,
        "movement": {
            "price": price, "atr_1h": atr1, "atr_15m": atr15,
            "atr_1h_pct": 100 * atr1 / price if atr1 else None,
            "dvol_4h_expected_move": expected,
            "dvol_source_required": dvol is None,
        },
        "entry_plan": None,
    }
    if entry is not None:
        side = (side or "").upper()
        if side not in ("LONG", "SHORT"):
            raise ValueError("side must be LONG or SHORT")
        entry = float(entry)
        if entry <= 0 or not atr1:
            raise ValueError("entry and ATR must be positive")
        swings = lows1 if side == "LONG" else highs1
        candidates = [v for _, v in swings if (v < entry if side == "LONG" else v > entry)]
        if not candidates:
            result["entry_plan"] = {"status": "NO_VALID_SWING", "entry": entry, "side": side}
        else:
            swing = max(candidates) if side == "LONG" else min(candidates)
            stop = swing - atr1 * atr_buffer if side == "LONG" else swing + atr1 * atr_buffer
            risk = abs(entry - stop)
            sign = 1 if side == "LONG" else -1
            result["entry_plan"] = {
                "status": "PLANNED", "entry": entry, "side": side,
                "stop_loss": stop, "targets_r": [entry + sign * risk * r for r in (1, 2, 3)],
                "risk_per_btc": risk, "risk_pct": 100 * risk / entry,
                "note": "R targets are fallback levels; validate nearer structure levels first.",
            }
    return result
