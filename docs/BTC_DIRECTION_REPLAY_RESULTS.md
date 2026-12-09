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

## DVOL range calibration (3-year live archive)

The successful DVOL-enabled run collected 26,278 hourly Deribit BTC DVOL candles
alongside the Binance USD-M price archive. All observed production values were
in percent units (median 48.63%, range 32.89%–132.15%). The adapter also
supports fractional values shown in the API documentation example, normalizing
both representations to annualized percent and recording the input scale.

At every tested forecast origin, a fully closed DVOL hourly candle no older
than two hours was available: 26,023 / 6,505 / 2,167 usable samples for the
1h / 4h / 12h horizons; zero missing or stale readings.

| Horizon | DVOL samples | 1σ close-to-close coverage | Mean expected move | Mean absolute realized move | Ratio of means |
|---|---:|---:|---:|---:|---:|
| 1h | 26,023 | 82.83% | 0.526% | 0.323% | 1.63x |
| 4h | 6,505 | 82.03% | 1.052% | 0.670% | 1.57x |
| 12h | 2,167 | 79.60% | 1.823% | 1.184% | 1.54x |

The ratio is mean expected move divided by mean absolute realized close-to-close
move, not the mean of per-observation ratios. This avoids extreme values caused
by dividing by near-zero returns. One-sigma coverage is empirical close-to-close
coverage, not a probability guarantee or an intrabar range measure. Coverage
above the 68.3% normal-theory reference suggests the scaled DVOL band was
conservative on this sample; it is not evidence of directional predictive skill.

DVOL remains separate magnitude context: no direction field consumes it and
it does not change the three-stage direction scores above. See docs/BTC_DVOL.md
for units, alignment and interpretation.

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
