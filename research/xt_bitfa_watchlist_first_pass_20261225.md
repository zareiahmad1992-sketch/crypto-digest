# XT / BITFA Watchlist — First-pass directional backtest (research only)

Generated: 2026-12-25
Branch: ops/xt-watchlist-data-probe-20261225
Dataset: XT USDT-M public perpetual OHLCV, 4 contracts, 90 days, 8,640 15m candles per contract, 100% timestamp coverage.
Contracts: VVVUSDT, 4USDT, AEROUSDT, BIRBUSDT.
No production, Telegram, order, or persistent trading-state changes.

## Data quality
All four contracts are currently listed and trading-enabled in XT's public symbol list. Every contract has 8,640/8,640 15m candles in the sampled 90-day interval, with no missing timestamps, zero-volume bars, malformed OHLCV, or fetch errors.
Average 15m turnover (USDT): VVV 9,061.91; 4 36,135.54; AERO 456,676.52; BIRB 16,496.87.
XT taker fee reported by contract metadata: 0.06% per side.

## Backtest design
- Timeframes: native 15m and correctly resampled closed 1h candles.
- Chronological split: first 70% development/train, final 30% OOS.
- Signals are generated only from a closed candle; entry is next candle open.
- Strategies, LONG and SHORT evaluated independently:
  1. EMA_MACD: EMA50/EMA200 directional regime, close vs EMA50, MACD histogram zero-cross, RSI(14) direction filter.
  2. DONCHIAN_VOL: 20-bar prior Donchian breakout, volume > 1.2x 20-bar average, EMA200 direction filter.
  3. SUPERTREND_FLIP: ATR(10) x 3 Supertrend direction flip, EMA200 direction filter.
- Stop: 1.5 x ATR(14); target: 2R; max hold 96 bars; one active trade per symbol/strategy/side at a time.
- Same-candle stop/target ambiguity resolved conservatively: stop first. Gap exits use the candle open.
- Cost model: XT taker fee 0.06% per side + slippage reserve 0.03% per side; stress at 1.5x and 2x.
- Funding is not included; this is a screening experiment, not a final execution model.

## OOS results with at least 30 trades
| Contract | TF | Strategy | Side | Trades | Win % | Net Exp R | PF | 1.5x cost Exp / PF | 2x cost Exp / PF |
|---|---:|---|---|---:|---:|---:|---:|---:|---:|
| VVV | 15m | EMA_MACD | LONG | 30 | 50.0 | +0.360 | 1.631 | +0.290 / 1.479 | +0.220 / 1.344 |
| AERO | 15m | DONCHIAN_VOL | SHORT | 37 | 51.4 | +0.357 | 1.614 | +0.265 / 1.421 | +0.173 / 1.256 |
| AERO | 15m | DONCHIAN_VOL | LONG | 44 | 45.5 | +0.193 | 1.303 | +0.108 / 1.157 | +0.022 / 1.031 |
| 4 | 15m | DONCHIAN_VOL | LONG | 42 | 38.1 | +0.000 | 1.000 | -0.071 / 0.906 | -0.142 / 0.822 |
| 4 | 15m | EMA_MACD | LONG | 30 | 36.7 | -0.043 | 0.940 | -0.115 / 0.851 | -0.187 / 0.772 |
| BIRB | 15m | EMA_MACD | LONG | 50 | 36.0 | -0.062 | 0.915 | -0.133 / 0.828 | -0.204 / 0.751 |
| AERO | 15m | EMA_MACD | LONG | 35 | 37.1 | -0.065 | 0.912 | -0.154 / 0.806 | -0.244 / 0.713 |
| BIRB | 15m | SUPERTREND_FLIP | LONG | 31 | 35.5 | -0.098 | 0.869 | -0.179 / 0.775 | -0.261 / 0.692 |
| 4 | 15m | DONCHIAN_VOL | SHORT | 33 | 33.3 | -0.156 | 0.796 | -0.235 / 0.714 | -0.313 / 0.640 |
| VVV | 15m | DONCHIAN_VOL | LONG | 50 | 32.0 | -0.171 | 0.778 | -0.236 / 0.709 | -0.301 / 0.647 |
| BIRB | 15m | DONCHIAN_VOL | LONG | 63 | 31.7 | -0.198 | 0.748 | -0.273 / 0.674 | -0.348 / 0.608 |
| VVV | 15m | DONCHIAN_VOL | SHORT | 41 | 29.3 | -0.239 | 0.695 | -0.308 / 0.630 | -0.377 / 0.572 |

No 1h symbol/strategy/side combination reached the minimum 30 OOS trades; the largest 1h sample was 16. Those positive-looking 1h rows are therefore not qualified evidence.

## Interpretation / decision
- No candidate meets the full acceptance bar yet (at least 30 OOS trades, positive expectancy, PF >= 1.20, and stable train/OOS behavior under 1.5x/2x costs).
- AERO 15m DONCHIAN_VOL SHORT is the best-looking OOS row (37 trades, PF 1.614; 2x-cost PF 1.256), but its train segment is weak: 114 trades, +0.028R at base cost / PF 1.040, and negative under 1.5x costs (-0.063R / PF 0.916). OOS improvement is not yet stable.
- VVV 15m EMA_MACD LONG looks positive in OOS (30 trades, 2x PF 1.344), but train was poor (49 trades, -0.464R / PF 0.476). Treat as regime-specific, not robust.
- AERO 15m DONCHIAN_VOL LONG has positive OOS but falls to PF 1.031 at 2x costs and train is negative (-0.387R / PF 0.552).
- The other qualified-sample rows are negative or approximately breakeven after costs.
- 15m fees/slippage consume material R per trade. 1h reduces cost drag but has insufficient OOS trade count in this small 4-contract universe.

## Next research stage
Do not add any coin to the production signal list. Next, test stop/target sensitivity (ATR stop 1.0/1.5/2.0 and targets 1.5R/2R/3R), funding-cost inclusion, and rolling walk-forward stability for AERO SHORT and VVV LONG as diagnostic candidates. Keep the four-contract universe fixed until those checks finish.


## Follow-up stop/target sensitivity (exploratory; not a validation set)
A small grid was run for the two strongest-looking first-pass OOS candidates: ATR stop multipliers 1.0/1.5/2.0 and targets 1.5R/2R/3R.

- AERO 15m DONCHIAN_VOL SHORT, ATR 1.5x / target 3R: TRAIN 98 trades, expectancy +0.244R at base cost, +0.152R at 1.5x, +0.059R at 2x (PF 1.068 at 2x); OOS 31 trades, +0.361R / +0.268R / +0.174R respectively (OOS PF 1.205 at 2x).
- AERO 15m SHORT, ATR 1.5x / target 2R: TRAIN 114 trades, +0.028R at base but -0.063R at 1.5x and -0.155R at 2x; OOS 37 trades remains positive under 2x costs (+0.173R, PF 1.256).
- VVV 15m EMA_MACD LONG, ATR 1.5x / target 3R: OOS 26 trades looks strong (+0.415R / PF 1.559 at 2x) but TRAIN 41 trades is deeply negative (-0.691R / PF 0.370 at 2x), so reject as unstable.

Caution: this grid was selected after inspecting the same OOS period. The best-looking AERO 3R result is therefore a hypothesis, not independent proof; its OOS sample is only 31 trades and does not meet the preferred 100-trade target. Do not promote it. The next proper test must freeze AERO SHORT at ATR 1.5x / 3R and evaluate it on a new untouched forward window or a pre-registered rolling walk-forward protocol, with funding included and a minimum 30 (preferably 100) new OOS trades.
