# HTMA 5m Confirmation Decision — 2026-12-18

## Decision
Keep the existing 15m HTMA signal and current 2x ATR stop unchanged for now.
Do not deploy 5m confirmation or a wider stop to production.

## Research comparison
29 XT USDT-M symbols; 60-day development + 30-day out-of-sample.
All variants were evaluated on 5m OHLC bars.

| Variant | OOS entries | Closed | Positive R % | Avg terminal R | PF | Net terminal R |
|---|---:|---:|---:|---:|---:|---:|
| 15m current stop (2x ATR) | 3,520 | 3,498 | 31.76 | 0.12089 | 1.14531 | 422.88244 |
| 15m + 5m confirmation (2x ATR) | 3,493 | 3,470 | 31.76 | 0.11733 | 1.14045 | 407.14790 |
| 15m wider stop (3x ATR) | 3,520 | 3,451 | 28.51 | 0.02255 | 1.02707 | 77.81597 |
| 15m + 5m confirmation + wider stop | 3,493 | 3,426 | 28.58 | 0.02315 | 1.02776 | 79.32048 |

## Interpretation
- The 5m confirmation variant did not improve OOS performance versus the current 15m baseline; its average terminal R, PF and net terminal R were slightly lower.
- Widening the stop from 2x to 3x ATR materially weakened OOS results in this proxy.
- The combined 5m confirmation + wider stop also did not outperform the baseline.
- Therefore, no production strategy change is justified by this experiment.

## Critical limitations
- This is a research proxy, not a verified exact replica of production HTMA signal lifecycle or TradingView fills.
- TP1/TP2 partial-close quantities are unspecified; terminal R describes only the remaining position.
- Fees, slippage and funding are excluded.
- The simulator permits overlapping positions/signals per symbol and does not model production capacity/position locking. This can materially distort aggregate trade counts and results.
- Same-5m-bar TP3/SL ordering uses TP3 precedence.
- No live orders or Telegram messages were sent; no production files were changed.

## Required next validation before any deployment
1. Re-run with production-equivalent one-position-per-symbol and reversal/lock semantics.
2. Model actual TP1/TP2 partial quantities and full lifecycle.
3. Include fees, slippage and funding.
4. Compare on untouched OOS data with enough independent trades and per-symbol dispersion.
5. Require positive net expectancy and PF >= 1.20 after costs before considering deployment.

## Outcome
Retain the current 15m production behavior. Keep the 5m confirmation implementation isolated for further research only.
