# BTCUSDT direction replay — validation findings

**Decision: NO-GO for live signal use.** The fixed three-stage rule does not
demonstrate incremental directional value against simple baselines.

## Three-year data and execution
- Product/source: Binance USD-M BTCUSDT official public market-data archive.
- Coverage: 2023-12-10 12:15 UTC to 2026-12-08 23:59:59.999 UTC.
- 15m: 105,071 candles; 1h: 26,267; 4h: 6,566.
- ZIP packages were SHA-256 verified. Each interval was source-pinned; duplicate,
  out-of-order, malformed OHLCV and missing intervals were rejected.
- Forecast sample after warm-up: 26,023 (1h), 6,505 (4h), 2,167 (12h).
- Closed candles only. 4H/1H inputs were restricted to bars whose close time
  was no later than the 15m forecast origin.
- Inputs use a 120-bar rolling window per timeframe.
- Each horizon's outcome windows are non-overlapping; market observations
  remain serially dependent, so counts are not treated as independent trials.

## Combined 4H + 1H rule versus always-neutral

Three-class accuracy must be compared with an always-NEUTRAL classifier on the
same sample because neutral outcomes are frequent.

| Horizon | Neutral band | N | Rule accuracy | Always neutral | Delta |
|---|---:|---:|---:|---:|---:|
| 1h | 0.25 ATR | 26,023 | 38.45% | 39.35% | -0.90 pp |
| 4h | 0.25 ATR | 6,505 | 38.42% | 39.22% | -0.80 pp |
| 12h | 0.25 ATR | 2,167 | 37.10% | 38.49% | -1.38 pp |
| 1h | 0.50 ATR | 26,023 | 62.31% | 67.09% | -4.78 pp |
| 4h | 0.50 ATR | 6,505 | 61.29% | 66.04% | -4.75 pp |
| 12h | 0.50 ATR | 2,167 | 57.45% | 62.11% | -4.66 pp |
| 1h | 0.75 ATR | 26,023 | 74.70% | 81.82% | -7.12 pp |
| 4h | 0.75 ATR | 6,505 | 73.57% | 80.49% | -6.92 pp |
| 12h | 0.75 ATR | 2,167 | 69.59% | 76.00% | -6.41 pp |

At the 0.50 ATR setting, directional precision / recall:
- 1h: 17.07% / 5.11%.
- 4h: 17.45% / 5.21%.
- 12h: 19.91% / 5.60%.

## Latest chronological 20% diagnostic

The latest 20% is a time-ordered diagnostic slice from this already-inspected
dataset, not a blind holdout for future development.

| Horizon | N | Rule accuracy | Always-neutral | Delta |
|---|---:|---:|---:|---:|
| 1h | 0.50 ATR: 5,205 | 61.83% | 66.59% | -4.76 pp |
| 4h | 0.50 ATR: 1,301 | 61.34% | 65.26% | -3.92 pp |
| 12h | 0.50 ATR: 434 | 56.91% | 61.98% | -5.07 pp |

Delta remains negative in the latest 20% across each neutral band:
- 0.25 ATR: -0.88 / -1.23 / -0.92 pp (1h / 4h / 12h).
- 0.50 ATR: -4.76 / -3.92 / -5.07 pp.
- 0.75 ATR: -6.69 / -5.92 / -6.45 pp.

## Ablations and momentum

At 0.50 ATR, the component variants also trail always-neutral:

| Variant | 1h accuracy | 4h accuracy | 12h accuracy |
|---|---:|---:|---:|
| Always-neutral | 67.09% | 66.04% | 62.11% |
| Combined 4H + 1H | 62.31% | 61.29% | 57.45% |
| 4H full vote | 49.22% | 49.05% | 47.07% |
| 1H full vote | 50.15% | 49.82% | 47.62% |
| 4H structure only | 37.62% | 37.28% | 37.84% |
| 1H structure only | 37.69% | 37.40% | 36.87% |
| 4H EMA + DMI only | 28.73% | 29.24% | 29.81% |
| 1H EMA + DMI only | 28.88% | 30.07% | 30.87% |
| 4H/1H EMA + DMI agreement | 42.62% | 42.77% | 42.22% |
| Past-horizon momentum | 53.84% | 51.51% | 47.72% |

The momentum comparator predicts the next horizon from the preceding
same-length move using the same ATR neutral band. It also trails always-neutral
at every horizon. At 0.75 ATR, its scores rise as neutral becomes dominant but
still trail the neutral baseline.

## DVOL integration status
Deribit BTC DVOL is collected separately as 1-hour annualized implied-volatility
context. The adapter supports both fractional values in the documentation
example and the percentage-point values observed in live production payloads.
At each origin, only a fully closed DVOL hour no older than two hours is joined.
Range calibration is reported separately from direction and does not turn DVOL
into a directional forecast. See `docs/BTC_DVOL.md` for units, alignment
and interpretation.

The new DVOL-enabled 3-year collector/replay run remains a separate validation
gate; do not claim DVOL coverage metrics until its artifact completes and is
reviewed.

## Decision and next gate
1. Current fixed rules fail to beat always-neutral at all three horizons and
   all tested neutral-band settings across this three-year sample.
2. A higher three-class accuracy at 0.75 ATR reflects neutral-label prevalence;
   the neutral baseline rises even more.
3. No parameter tuning on these inspected years. The most recent 20% is also
   already inspected and is not a blind future holdout.
4. Close-to-close last-trade labels do not simulate mark-price fills, fees,
   funding, spread, slippage, stop/target collisions or liquidation.
5. DVOL range coverage is a separate calibration question and not a
   probability guarantee or directional edge.

Keep the live Telegram and order path unchanged. Any new candidate needs frozen
rules and prospective future data after its thresholds and acceptance criteria
are fixed. A separate mark-price execution replay is required before any live
consideration. No version in this PR is approved for Telegram/live trading.
