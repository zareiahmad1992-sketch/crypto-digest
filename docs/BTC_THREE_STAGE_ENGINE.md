# BTC Three-Stage Engine (Research / Shadow Only)

## Scope
BTCUSDT only. This module is isolated from the live Telegram signal path and
cannot place orders or send messages.

## Stage 1 — Direction
- 4H and 1H closed candles only.
- Market structure uses confirmed swing highs/lows (two bars on each side).
  A pivot is not visible until both right-side confirmation bars have closed.
- Directional confirmation uses EMA20/EMA50 and DMI (+DI/-DI).
- Final trend is directional only when 4H and 1H agree; otherwise NEUTRAL.
- ADX >=25 is initially STRONG, below 20 WEAK, otherwise DEVELOPING.
  These are research defaults, not validated BTC-specific cutoffs.

## Stage 2 — Move size
- ATR(14) on 1H and 15m uses Wilder smoothing and measures realized range,
  not direction or a guarantee.
- Optional annualized DVOL produces a 4-hour one-standard-deviation expected
  move: price * IV * sqrt(4 hours / 365 days).
- Missing DVOL is explicitly reported; no value is fabricated.
- Expected move is symmetric and is not a directional target.

## Stage 3 — Risk levels
- Stop uses the nearest eligible confirmed 1H swing low (LONG) / swing high
  (SHORT), buffered by 0.25 * ATR(1H) by default.
- TP fallback levels are 1R, 2R and 3R. These are provisional until structure
  resistance/support levels are validated against BTC historical data.
- No valid swing means no plan. Input candles and risk parameters are validated.

## Validation gates before integration
1. Run unit tests and lint/type checks.
2. Replay BTC-only 4H/1H/15m closed candles without lookahead.
3. Measure direction accuracy at 1h/4h/12h with an ATR-based neutral band.
4. Measure range calibration (coverage of DVOL/ATR bands).
5. Measure TP-before-SL rates, expectancy, drawdown, and costs.
6. Run shadow-only alongside existing engine; do not replace live logic until
   out-of-sample acceptance criteria are met.

## Data contract
Each timeframe is an oldest-first list of at least 60 closed candle dictionaries
with positive finite high, low and close, and low <= close <= high. Open and
volume may also be supplied. The caller is responsible for ensuring candles
are chronological and closed (no forming candle).
DVOL must be annualized implied volatility percent, e.g. 55 for 55%.
