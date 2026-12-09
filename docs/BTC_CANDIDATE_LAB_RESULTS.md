# BTC candidate lab — first 80% train/validation findings

**Decision: no candidate is promoted to live or Telegram use.** This branch is an
isolated exploratory study. No production file is imported by the live engine.

## Data boundary and protocol
- Dataset: Binance USD-M BTCUSDT 15m/1h/4h archived candles, 2023-12-10 through 2026-12-08.
- Candidate experiment uses only the first 80% of the archived 15m timeline, ending 2026-05-04 02:29:59.999 UTC.
- The final 20% is excluded from both forecast origins and forward target labels in this experiment.
- The permitted first 80% is divided chronologically 75% train / 25% validation.
- The 20% tail was inspected in an earlier full-period baseline report; it is not a blind holdout and is not used to claim out-of-sample performance here.
- All feature values use the latest 1h/4h bars whose close_time_ms is no later than the forecast origin. Donchian levels exclude the current bar.
- Labels use the first 15m close at or after 1h/4h/12h, with a 0.50 * ATR(1h) * sqrt(horizon) neutral band.

## Fixed candidate comparisons on validation

| Horizon | Candidate | Accuracy | Always-neutral | Delta | Signal rate | Directional precision including neutral misses |
|---|---|---:|---:|---:|---:|---:|
| 1h | Donchian20 | 63.04% | 65.85% | -2.81 pp | 8.9% | 23.5% |
| 1h | 4h momentum + 1h breakout | 63.46% | 65.85% | -2.39 pp | 7.4% | 22.8% |
| 4h | Donchian20 | 62.40% | 66.49% | -4.08 pp | 8.4% | 18.3% |
| 4h | 4h momentum + 1h breakout | 62.63% | 66.49% | -3.85 pp | 7.9% | 18.4% |
| 12h | Donchian20 | 60.05% | 62.12% | -2.08 pp | 6.2% | 25.9% |
| 12h | 4h momentum + 1h breakout | 60.28% | 62.12% | -1.85 pp | 6.0% | 26.9% |

Full-direction momentum, EMA trend, timeframe agreement, EMA+RSI, and
mean-reversion candidates were also tested. None beats the always-neutral
accuracy baseline in validation.

## Small threshold grid ranked only on train

A small predeclared grid covers Donchian lookbacks 10/20/40/55, EMA4h filters,
4h ROC thresholds 0/0.25/0.5/1.0%, and EMA4h+RSI1h cutoffs 50/55/60/65/70/75.
Candidate ranking is performed on train only. Candidates must have at least
2% training signal rate and at least 5% directional-event coverage to be
eligible for the top-candidate list.

- 1h: the top eligible validation candidate remains Donchian20 (23.5% precision, 8.9% signal rate), but accuracy is 2.81 pp below baseline.
- 4h: the top eligible validation candidate is EMA4h+RSI65 (18.4% precision, 15.5% signal rate), with accuracy 6.78 pp below baseline.
- 12h: EMA4h+RSI65 gives 26.7% precision at 13.9% signal rate and remains 2.08 pp below baseline.
- 12h Donchian55 reaches 30.8% precision but only 3.0% signal rate and 2.4% directional-event coverage, failing the predeclared 5% coverage eligibility rule; its accuracy is still 0.69 pp below baseline.

## Important nuance: class-balanced metrics

At 12h, EMA4h+RSI55 improves validation balanced accuracy to 38.6% and
macro-F1 to 36.7%, versus 33.3% and 25.5% for always-neutral. However it
issues signals on 57.0% of origins, has only 23.1% directional precision
when neutral outcomes count as misses, and overall accuracy is 41.8% versus
62.1% for always-neutral. This is a useful hypothesis about class balance,
not evidence of tradable edge or a candidate ready for deployment.

## Decision and next step

No candidate is promoted. The most interesting hypothesis for further study
is the 12h EMA4h+RSI1h filter because its class-balanced metrics improve; the
breakout variants are more selective but have very low event coverage. Both
must be frozen and observed on genuinely new forward data before any claim.

The latest 20% of the existing archive has already been inspected in prior
work, so it cannot be called a blind holdout. The next valid acceptance test
is prospective: freeze code, thresholds, sample cadence and acceptance
criteria now, then collect new BTCUSDT candles beyond 2026-12-08 without
retuning. Do not add Telegram alerts or order routing from this branch.

## Reproduction

`python -m research.btc_lab.btc_candidate_lab --data-dir data/btc_usdm_history --neutral-multiple 0.5`

`python -m research.btc_lab.threshold_sweep --data-dir data/btc_usdm_history --neutral-multiple 0.5`

Both tools write JSON reports under `reports/` and use only standard-library
runtime dependencies.