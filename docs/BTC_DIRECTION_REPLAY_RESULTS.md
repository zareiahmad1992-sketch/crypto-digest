# BTCUSDT direction replay — initial findings

**Decision: NO-GO for live signal use.** This is an engineering/research result,
not a strategy-performance claim.

## Data set
- Product/source: Binance USD-M BTCUSDT public market-data archive.
- Range: 2025-12-04 12:00 UTC through 2026-12-08 (last completed UTC session).
- 15m: 35,472 candles.
- 1h: 8,868 candles.
- 4h: 2,217 candles.
- All three timeframes were collected from the same exchange/product; ZIP
  archives were SHA-256 verified. The collector rejects gaps and duplicates.
- Results below use 120-bar rolling inputs, closed bars only, and HTF bars
  whose close times do not exceed the forecast timestamp.

## Combined 4H + 1H engine versus always-neutral

Three-class accuracy is not informative on its own because the neutral label
occupies a large fraction of the realized outcomes. The mandatory baseline is
therefore an always-NEUTRAL prediction on the exact same sample.

| Horizon | Neutral band | Samples | Engine accuracy | Always-neutral | Difference |
|---|---:|---:|---:|---:|---:|
| 1h | 0.25 ATR | 8,627 | 38.43% | 39.07% | -0.65 pp |
| 4h | 0.25 ATR | 2,156 | 38.31% | 39.19% | -0.88 pp |
| 12h | 0.25 ATR | 718 | 36.21% | 36.91% | -0.70 pp |
| 1h | 0.50 ATR | 8,627 | 61.97% | 66.44% | -4.47 pp |
| 4h | 0.50 ATR | 2,156 | 61.27% | 65.40% | -4.13 pp |
| 12h | 0.50 ATR | 718 | 57.80% | 61.84% | -4.04 pp |
| 1h | 0.75 ATR | 8,627 | 73.97% | 81.04% | -7.07 pp |
| 4h | 0.75 ATR | 2,156 | 73.89% | 80.43% | -6.54 pp |
| 12h | 0.75 ATR | 718 | 70.33% | 76.74% | -6.41 pp |

At the 0.50 ATR setting, directional precision / recall for the combined engine:
- 1h: 19.55% / 5.98%; only 885 of 8,627 predictions were directional.
- 4h: 20.36% / 6.03%; only 221 of 2,156 predictions were directional.
- 12h: 24.36% / 6.93%; only 78 of 718 predictions were directional.

## Ablation

At 0.50 ATR, none of the individual components or simpler combinations beat
the always-neutral baseline:

| Variant | 1h accuracy | 4h accuracy | 12h accuracy |
|---|---:|---:|---:|
| Always-neutral baseline | 66.44% | 65.40% | 61.84% |
| Combined 4H + 1H | 61.97% | 61.27% | 57.80% |
| 4H full vote | 50.56% | 51.25% | 47.49% |
| 1H full vote | 49.83% | 50.00% | 47.63% |
| 4H structure only | 38.32% | 39.61% | 37.47% |
| 1H structure only | 37.42% | 38.13% | 38.02% |
| 4H EMA + DMI only | 28.29% | 28.76% | 30.36% |
| 1H EMA + DMI only | 29.42% | 29.78% | 30.08% |
| 4H/1H EMA + DMI agreement | 43.12% | 43.18% | 41.92% |

This means the poor result is not explained only by the strict two-timeframe
agreement gate: the individual filters and simple combinations also fail the
baseline on this sample. Relaxing the filter or adjusting weights on the same
370-day history would risk fitting noise.

## Interpretation and limits
1. Current fixed rules do not demonstrate incremental directional value over
   the trivial neutral classifier for the tested labels and horizons.
2. The rise in apparent accuracy at the 0.75 ATR band is a label-prevalence
   effect: the neutral outcome class becomes dominant; the neutral baseline
   rises even more.
3. Per-horizon samples do not overlap within that horizon, but market regimes
   are serially dependent. These counts must not be treated as independent
   Bernoulli trials and no confidence interval is claimed.
4. These are same-period diagnostic results, not a clean train/validation/test
   or prospective out-of-sample acceptance test.
5. Labels use close-to-close last-trade OHLC and a provisional ATR neutral band.
   This does not prove tradable edge and does not test mark-price fills, fees,
   funding, slippage, stops or targets.
6. DVOL fetching/calibration has not been connected.

## Next gate
Keep the live bot unchanged. The next research iteration should first freeze
this baseline, then define a new candidate signal independently. Evaluate it
with chronological train/validation/holdout partitions and compare on the
untouched holdout against always-neutral plus simple price-momentum baselines.
Do not tune thresholds against the reported full-period results. Only after a
directional edge survives the holdout should a separate mark-price-based
execution replay test swing/ATR stops, structure targets, fees, funding and
slippage. No candidate is approved for Telegram/live alerts by this report.
