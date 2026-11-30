def calc_rsi(prices, period=14):
    if not prices or len(prices) < period + 1:
        return 50.0
    gains = []
    losses = []
    for i in range(1, len(prices)):
        change = prices[i] - prices[i - 1]
        if change > 0:
            gains.append(change)
            losses.append(0.0)
        else:
            gains.append(0.0)
            losses.append(abs(change))
    
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))

def calc_ema(prices, period=20):
    if not prices:
        return 0.0
    if len(prices) < period:
        return prices[-1]
    multiplier = 2.0 / (period + 1.0)
    ema = sum(prices[:period]) / period
    for p in prices[period:]:
        ema = (p - ema) * multiplier + ema
    return ema

def calc_atr(highs, lows, closes, period=14):
    if not closes or len(closes) < period + 1:
        return (highs[-1] - lows[-1]) if highs and lows else 0.0
    trs = []
    for i in range(1, len(closes)):
        h = highs[i]
        l = lows[i]
        cp = closes[i - 1]
        tr = max(h - l, abs(h - cp), abs(l - cp))
        trs.append(tr)
    if len(trs) < period:
        return sum(trs) / len(trs) if trs else 0.0
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr

calculate_rsi = calc_rsi
calculate_ema = calc_ema
calculate_atr = calc_atr
