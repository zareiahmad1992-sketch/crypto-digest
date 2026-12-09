# BTCUSDT direction replay — validation findings

**Decision: NO-GO for live signal use.** The current three-stage rule and
benchmarks do not demonstrate incremental directional value on this sample.

## Data set and execution
- Product/source: Binance USD-M BTCUSDT official public market-data archive.
- Archive span: 2025-12-04 12:00 UTC through 2026-12-08 (last completed UTC day).
- 15m: 35,472 candles; 1h: 8,868; 4h: 2,217.
- All intervals use one exchange/product. ZIP archives were SHA-256 verified.
  The collector rejects duplicates, gaps, invalid OHLCV and mixed sources.
- Forecast sample after warm-up: 8,623 (1h), 2,155 (4h), 717 (12h).
- Every prediction uses closed candles only. Higher-timeframe input candles
  must close no later than the 15m forecast origin.
- Rolling input is capped at 120 closed bars per timeframe.

## Combined 4H + 1H rule versus always-neutral

The target has three labels (BULLISH / BEARISH / NEUTRAL). Since a large
fraction of realized moves fall inside the neutral band, three-class accuracy
must be compared with an always-NEUTRAL classifier on the exact same sample.

| Horizon | Neutral band | N | Rule accuracy | Always neutral | Delta |
|---|---:|---:|---:|---:|---:|
| 1h | 0.25 ATR | 8,623 | 38.72% | 39.59% | -0.87 pp |
| 4h | 0.25 ATR | 2,155 | 38.42% | 39.35% | -0.93 pp |
| 12h | 0.25 ATR | 717 | 37.52% | 38.49% | -0.98 pp |
| 1h | 0.50 ATR | 8,623 | 62.33% | 67.13% | -4.80 pp |
| 4h | 0.50 ATR | 2,155 | 61.21% | 65.52% | -4.32 pp |
| 12h | 0.50 ATR | 717 | 58.44% | 62.48% | -4.04 pp |
| 1h | 0.75 ATR | 8,623 | 74.34% | 81.62% | -7.28 pp |
| 4h | 0.75 ATR | 2,155 | 73.50% | 79.91% | -6.40 pp |
| 12h | 0.75 ATR | 717 | 70.29% | 76.15% | -5.86 pp |

At 0.50 ATR, full-period directional precision / recall:
- 1h: 18.53% / 5.79%; 885 directional calls out of 8,623.
- 4h: 19.46% / 5.79%; 221 directional calls out of 2,155.
- 12h: 24.36% / 7.06%; 78 directional calls out of 717.

## Chronological 60/20/20 diagnostic slices

The code also partitions each horizon's observations chronologically into an
earlier 60%, middle 20%, and latest 20%. No model fitting or threshold
selection is performed in these slices. The last partition is reported as a
holdout diagnostic for this already-frozen rule.

At 0.50 ATR, the rule remains below always-neutral on the latest 20%:

| Horizon | Latest-20% N | Rule accuracy | Always-neutral | Delta |
|---|---:|---:|---:|---:|
| 1h | 1,725 | 63.01% | 68.64% | -5.62 pp |
| 4h | 431 | 60.09% | 65.20% | -5.10 pp |
| 12h | 144 | 62.50% | 66.67% | -4.17 pp |

The latest-20% deltas are negative at every tested neutral-band setting:
- 0.25 ATR: -1.28 pp (1h), -1.86 pp (4h), -0.69 pp (12h).
- 0.50 ATR: -5.62 pp (1h), -5.10 pp (4h), -4.17 pp (12h).
- 0.75 ATR: -7.01 pp (1h), -6.73 pp (4h), -5.56 pp (12h).

These observations are still serially dependent market data, not independent
Bernoulli trials. No statistical confidence interval is claimed.

## Ablation and simple momentum benchmark

At 0.50 ATR, none of the tested components or simple combinations beats
always-neutral:

| Variant | 1h accuracy | 4h accuracy | 12h accuracy |
|---|---:|---:|---:|
| Always-neutral | 67.13% | 65.52% | 62.48% |
| Combined 4H + 1H | 62.33% | 61.21% | 58.44% |
| 4H full vote | 50.09% | 50.49% | 48.95% |
| 1H full vote | 50.20% | 50.16% | 48.12% |
| 4H structure only | 38.48% | 38.33% | 38.08% |
| 1H structure only | 37.96% | 38.19% | 37.80% |
| 4H EMA + DMI only | 27.47% | 28.54% | 30.40% |
| 1H EMA + DMI only | 29.33% | 29.74% | 30.82% |
| 4H/1H EMA + DMI agreement | 42.95% | 42.97% | 42.96% |
| Past-horizon momentum | 54.22% | 50.95% | 47.84% |

The momentum comparator predicts the next horizon from the sign of the preceding
equal-length move, using the same ATR neutral band. It is deliberately simple
and untuned. It also fails the always-neutral baseline in all three horizons.
On the latest 20% at 0.50 ATR, momentum accuracy is 56.12% / 52.67% / 47.92%
against neutral baselines of 68.64% / 65.20% / 66.67%.

The poor result is not explained only by the strict two-timeframe gate. Neither
structure alone, EMA+DMI alone, timeframe agreement, nor simple past momentum
shows an advantage on this sample. Do not relax filters or tune weights using
these same results.

## Interpretation and remaining limits
1. The current fixed rule has no demonstrated directional advantage over the
   trivial neutral classifier for the tested targets and horizons.
2. Higher apparent accuracy at 0.75 ATR is a neutral-label prevalence effect;
   the always-neutral baseline rises even more.
3. The chronological latest-20% slice is no longer an untouched holdout for
   future model development, because these results have now been inspected.
   A new candidate must be tested prospectively on later, unseen data.
4. These are close-to-close last-trade OHLC labels, not a tradable execution
   simulation. Mark price, fills, spread, slippage, fees, funding, stops and
   targets are not simulated.
5. DVOL fetching and calibration are not connected.
6. The model is not linked to the live Telegram or order execution path.

## Next gate
Keep the live bot unchanged. Freeze this baseline and do not tune against the
reported sample. Develop any new candidate without using the inspected latest
20% as a blind holdout; obtain a prospective forward sample after the
candidate, thresholds and acceptance criteria are frozen. Compare against
always-neutral and simple momentum. Only if directional value survives that
prospective test should a separate mark-price execution replay evaluate
structure/ATR stops, targets, fills, fees, funding and slippage. No candidate
is approved for Telegram/live alerts by this report.
