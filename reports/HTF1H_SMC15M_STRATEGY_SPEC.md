# XT USDT-M — 1H SMC / 15m Ichimoku Pullback Strategy Specification

Status: research-only; no live execution.  
Frozen cohort: BTC, ETH, BNB, SOL, XRP, ADA, DOGE, AVAX, LINK, LTC, BCH, TRX, SUI, NEAR, APT.

## 1. Data and clock
- Signal data: XT USDT-M 15m public futures klines.
- Build 1H candles only from four complete consecutive 15m bars. Incomplete 1H candles are ignored.
- A 1H regime/zone becomes available only after its 1H candle closes.
- A 15m confirmation is evaluated only after the 15m candle closes; entry is at the next 15m open.
- A 15m zone touch before the corresponding 1H candle close is not eligible. The retest must occur after the zone is known.

## 2. 1H directional regime
LONG requires all:
- Last closed 1H close above the Ichimoku cloud.
- Tenkan > Kijun.
- EMA20 > EMA50.
- Last two confirmed swing highs are higher and last two confirmed swing lows are higher (HH/HL).

SHORT is the mirror:
- Close below cloud, Tenkan < Kijun, EMA20 < EMA50, and LH/LL.
- Confirmed pivots use two bars left and two bars right. A pivot is only usable after both right-side candles have closed.
- If conditions disagree or the market is structurally mixed, no trade.

## 3. 1H structure and pullback zone
- Candidate OB is the latest aligned last-opposite-candle body before a displacement candle whose body is at least 1.5x the recent mean candle range (mechanical proxy).
- An OB is invalidated if a subsequent 1H close passes through its distal edge.
- Support/resistance is the latest confirmed swing low/high.
- Pullback is eligible only if one of the last four closed 15m bars, after the 1H zone became available, overlaps the 1H OB or a band of ±0.15 hourly ATR around support/resistance.
- Trendline direction is represented by the confirmed HH/HL or LH/LL sequence; this is deliberately objective rather than hand-drawn.

## 4. 15m trigger
LONG:
- Closed 15m candle above its Ichimoku cloud.
- Tenkan > Kijun.
- Bullish candle body.
- Close crosses above the latest confirmed 15m swing high (BOS); previous 15m close must be at/below that level.

SHORT is the mirror below cloud / Tenkan<Kijun / bearish candle / close crossing below latest confirmed swing low.

Entry: next 15m candle open. No same-candle or intrabar anticipatory fill.

## 5. Risk and exits
- LONG stop: below the lower of the latest confirmed 1H support and bullish OB low, with 0.15 hourly ATR buffer.
- SHORT stop: above the higher of latest confirmed 1H resistance and bearish OB high, with 0.15 hourly ATR buffer.
- Reject structural stop distance below 0.25% or above 8% of entry.
- Fib anchors: latest confirmed 1H impulse low-to-high for LONG and high-to-low for SHORT.
- TP ladder: 1.000, 1.272, 1.618 impulse extensions, scaled 50% / 25% / 25%.
- Require TP1 reward after estimated round-trip taker fee and slippage to be at least 1.2R.
- Move remaining stop to fee-adjusted break-even after TP1.
- Conservative stop-first treatment when stop and target can both be touched in one OHLC candle; max hold 48h.
- Include XT taker fee metadata, slippage reserve and historical funding where coverage is complete.

## 6. Evaluation
- Fixed 15-symbol cohort; 360-day retrospective window; chronological 60/40 Train/OOS split.
- Report raw trades, non-overlapping trades, OOS and portfolio/correlation-capped OOS, per-symbol counts, cost sensitivity, MAE/MFE, fees/slippage/funding coverage.
- No symbol/side/parameter selection after viewing OOS. A positive retrospective OOS is not an untouched holdout.
- Minimum approval gate: at least 30 OOS trades after portfolio caps (prefer 100), positive net expectancy, PF >=1.20, stability across time and cost stress. Then freeze rules and collect a new forward holdout/paper sample.
- No auto mode, no real orders, no strategy promotion from this report alone.

## 7. Known limitations
- OB is a price-action proxy, not verified institutional resting liquidity.
- Historical spread/depth and real fill queue position are unavailable.
- Current contract universe may introduce survivorship bias; historical delisted symbols are not reconstructed.
- Slippage is modeled, not measured from actual fills.
