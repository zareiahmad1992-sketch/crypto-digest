# Consolidated Strategy Research Results — 2026-12-09

## Decision

**No strategy variant is accepted.** Across the current 12-combination regime/entry matrix, the 292-day fixed-cohort replay, the SMC ablations, the 180-day walk-forward, the exit-policy factorial and the paired entry-timing study, no result satisfies the required positive OOS expectancy and PF >= 1.20 at stressed costs.

Live trading remains disabled. Holdout remains untouched. These studies are research-only and do not modify the live order path.

## 1. Staged regime/entry matrix — 90 days, 50 XT symbols

Source run: [48275649119](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48275649119)  
Artifact: [16268189840](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48275649119/artifacts/16268189840)

- 12 combinations: 4 regime pairs × 3 entry pairs.
- Funding coverage: 50/50 symbols complete.
- Costs: 1.0x, 1.5x and 2.0x.
- Gate: at least 30 correlation/concurrency-capped OOS trades, positive expectancy and PF >= 1.20 at both 1.5x and 2.0x.
- Result: 0/12 passed.

Best combination: `ICHIMOKU + ADX20_DI / BREAKOUT + VOLUME`.

| Cost | OOS n | Expectancy | Gross expectancy | Average cost | PF |
|---|---:|---:|---:|---:|---:|
| 1.0x | 570 | -0.1769R | +0.0658R | 0.2427R | 0.6156 |
| 1.5x | 591 | -0.2626R | +0.1010R | 0.3636R | 0.4793 |
| 2.0x | 613 | -0.3545R | +0.1262R | 0.4807R | 0.3658 |

The cost multiplier also scales the fee-aware breakeven stop and funding reserve, so the portfolio-capped OOS count and gross path can vary between scenarios. These are cost-aware stress scenarios, not a pure post-hoc subtraction of fees from an identical exit path. The candidate stream remains the same.

## 2. Staged regime/entry matrix — fixed cohort, 292 days

Source run: [48277822369](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48277822369)  
Artifact: [16269109592](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48277822369/artifacts/16269109592)

- Exact study window: 2026-02-20 00:00 UTC to 2026-12-09 00:00 UTC.
- Frozen 15-symbol cohort; 15/15 downloaded.
- Chronological split: 60% Train / 40% OOS.
- Funding coverage: 15/15 complete; no reserve fallback.
- Same 12 regime/entry combinations, 1.0x/1.5x/2.0x cost-aware scenarios.
- Result: 0/12 passed.

Best combination again: `ICHIMOKU + ADX20_DI / BREAKOUT + VOLUME`.

| Cost | OOS n | Expectancy | Gross expectancy | Average cost | PF |
|---|---:|---:|---:|---:|---:|
| 1.0x | 931 | -0.3949R | +0.0032R | 0.3981R | 0.3635 |
| 1.5x | 981 | -0.5247R | +0.0615R | 0.5861R | 0.2545 |
| 2.0x | 1,025 | -0.6598R | +0.1099R | 0.7698R | 0.1723 |

All 12 variants failed both stressed-cost gates because expectancy remained negative and PF remained far below 1.20. The frozen-cohort 292-day result is the more relevant validation for the project's official 15-symbol universe.

### Raw OOS cost decomposition for the best fixed-cohort candidate

For the same best candidate at 1x, the raw (uncapped) OOS trade rows show:
- 1,883 raw OOS trades; gross expectancy +0.0122R and gross PF 1.0278.
- Net expectancy -0.3429R after an average 0.3551R cost per trade.
- Average taker fees 0.1935R, slippage reserve 0.1612R, historical Funding 0.00033R. Funding contributed about 0.09% of the modeled cost total.
- LONG gross expectancy +0.0060R / net -0.3781R; SHORT gross expectancy +0.0163R / net -0.3197R. Neither side has a meaningful gross edge.

The cost reduction needed merely to bring the raw 1x mean to zero is approximately 96.6% (using the observed gross mean and average modeled costs). This is a descriptive diagnostic, not a claim that maker execution could achieve it. The formal acceptance gate remains based on the correlation/concurrency-capped portfolio metrics in the main table.


### Data-integrity follow-up

After this matrix completed, a follow-up review found that the 120-hour indicator warm-up was also being counted as pre-study candidate/Train activity. PR #94 fixed the study interval to the half-open window `[start_ms, end_ms)` and removed a duplicate `variant` CSV header. **The OOS split begins well after the study start, so the OOS metrics and rejection decision above are unaffected; pre-fix Train metrics and candidate counts should not be used for selection.** The corrected code is in main; a full rerun is needed only if corrected Train diagnostics are required.

## 3. SMC 292-day baseline and ablations

- Baseline Run #60: only 2 OOS trades; expectancy -0.6673R at 1x and -0.7536R at 1.5x; PF 0.
- Trendline OFF increases OOS count to 5, but all five OOS trades remain net losers.
- Switching OB stop versus S/R stop changes results only marginally.
- The third ablation also completed; no SMC variant met acceptance.
- Historical Mark Price is unavailable from XT for the tested period; traded-price 1m sensitivity is not Mark Price certification.

Detailed comparison: [SMC ablation report](SMC_ABLATION_COMPARISON_RUN48268048462.md).

## 4. 180-day walk-forward and 90-day exit-policy research — 50 symbols

Source run: [48275648615](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48275648615)

- Funding coverage: 50/50 complete.
- Best full OOS profile by expectancy was `B_watch`: -0.3409R, PF 0.5382, 1,568 trades.
- `A_plus`: -0.3451R, PF 0.5311, 909 trades.
- `A`: -0.3524R, PF 0.5336, 1,378 trades.
- One walk-forward fold had positive test expectancy, but after portfolio correlation/concurrency capping it was only +0.0633R with PF 1.1083 (below 1.20); the other folds were negative.

The best exit-policy experiment was `ADX25 + EMA20 Pullback + ATR2 + TP1/BE`:
- 1x: -0.0524R, PF 0.8883.
- 1.5x: -0.1556R, PF 0.6989.
- 2x: -0.2775R, PF 0.5151.

It is the least negative tested exit configuration in that run, not an accepted strategy.


A fresh 90-day, 50-symbol exit-policy rerun after the replay-window performance fix completed successfully: [run 48279416688](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48279416688), [artifact 16272710430](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48279416688/artifacts/16272710430). Funding was complete for 50/50 symbols. The best tested variant remained `ADX25 + EMA20 Pullback + ATR2 + TP1/BE`:
- 1x: 170 trades, -0.0765R, PF 0.8411.
- 1.5x: 178 trades, -0.1785R, PF 0.6629.
- 2x: 187 trades, -0.2984R, PF 0.4928.

This is a fresh rolling 90-day window, not an exact same-timestamp replay of the earlier run. It confirms the candidate remains below acceptance; it does not establish a performance change caused by the code optimization.

A further cost-methodology rerun was completed after the historical-funding correction in PR #101: [run 48291399312](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48291399312), [artifact 16278831872](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48291399312/artifacts/16278831872). XT fee metadata matched 50/50 symbols and funding coverage was complete for 50/50. The best previously identified variant remained `ADX25 + EMA20 Pullback + ATR2 + TP1/BE`:

| Cost | Capped OOS n | Expectancy | Gross expectancy | Average cost | PF | Max DD |
|---|---:|---:|---:|---:|---:|---:|
| 1.0x | 171 | -0.0576R | +0.1402R | 0.1978R | 0.8800 | 26.3666R |
| 1.5x | 182 | -0.1807R | +0.1282R | 0.3088R | 0.6628 | 39.0000R |
| 2.0x | 191 | -0.2886R | +0.1237R | 0.4123R | 0.4980 | 60.0365R |

All 18 tested exit variants remained negative at both stressed cost levels. The highest PF among the 1.5x variants was 0.6764 (expectancy -0.2355R); at 2.0x it was 0.5773 (expectancy -0.3362R). This 50-symbol rolling study is a separate research lane and must not be pooled with the official 15-symbol cohort.

## 5. Paired entry-timing study — 180 days, separate 15-symbol cohort

Source run: [48275648802](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48275648802)  
Artifact: [16270167278](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48275648802/artifacts/16270167278)

This lane used BTC, ETH, BNB, SOL, XRP, ADA, DOGE, AVAX, LINK, LTC, BCH, TRX, SUI, NEAR and APT. It is not the official frozen 15-symbol cohort, so it must not be merged statistically with the 292-day project cohort.

| Entry model | OOS n | Expectancy 1x | PF 1x | Expectancy 1.5x | Expectancy 2x |
|---|---:|---:|---:|---:|---:|
| Next candle open | 477 | -0.3631R | 0.5290 | -0.5545R | -0.7459R |
| One-bar delayed | 456 | -0.4991R | 0.4920 | -0.7968R | -1.0945R |
| Pullback limit 0.25 ATR | 394 | -0.3546R | 0.6022 | -0.5851R | -0.8155R |

Limit fill rate was 78.77%; 167 orders were unfilled and 112 were ambiguous. No entry model passed.

## 6. Integrated EMA/ADX + two-of-three OB/Fibonacci replay — 292 days

Source run: [48291773245](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48291773245)  
Artifact: [16278535900](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48291773245/artifacts/16278535900)

Implementation: PR [#99](https://github.com/zareiahmad1992-sketch/crypto-digest/pull/99). Train-only entry-distance diagnostics: PR [#100](https://github.com/zareiahmad1992-sketch/crypto-digest/pull/100). Historical funding stress correction: PR [#101](https://github.com/zareiahmad1992-sketch/crypto-digest/pull/101). Same-bar first-touch diagnostics: PR [#102](https://github.com/zareiahmad1992-sketch/crypto-digest/pull/102).

- Exact same frozen 15-symbol / 292-day study window as Section 2; chronological split 60% Train / 40% OOS.
- Funding coverage complete for 15/15 symbols; no reserve fallback.
- Integrated candidate uses 1H EMA20/50 + ADX/DI agreement for both asset and BTC, any two of three 15m confirmations (EMA20 pullback, Donchian breakout, relative volume), causal 1H OB, next-15m-open entry, structural OB stop, and 1.382/1.500/1.618 Fibonacci exits.
- 19 simulated trades total: 8 Train, 11 raw OOS; after non-overlap and portfolio correlation/concurrency cap, 9 OOS trades.

| Cost | Capped OOS n | Expectancy | Gross expectancy | Average cost | PF | Max DD |
|---|---:|---:|---:|---:|---:|---:|
| 1.0x | 9 | -0.3694R | -0.2395R | 0.1299R | 0.5727 | 5.5458R |
| 1.5x | 9 | -0.4379R | -0.2395R | 0.1983R | 0.5185 | 5.8380R |
| 2.0x | 9 | -0.5063R | -0.2395R | 0.2667R | 0.4694 | 6.1301R |

**Acceptance failed.** Capped OOS n=9 is below the required 30; expectancy is negative and PF is below 1.20 at both 1.5x and 2.0x. This candidate is not approved.

### Train-only OB proximity diagnosis

The 15m entry-distance gate remains unchanged at 0.5 × ATR15m. Diagnostics were restricted to Train and are candidate signals, not executed trades; multiple candidates may share the same OB and are not independent observations.

- Earlier-bar prior-touch lane: 658 candidate signals; 30/658 were within 0.5 ATR. Median entry distance was 3.439 ATR; p90 was 7.470 ATR. Mean time from prior touch to signal was 38.79 bars (about 9.7 hours).
- First-touch-on-signal-bar lane: 25 candidates; 3/25 were within 0.5 ATR. Median distance was 1.092 ATR; p90 was 2.112 ATR. This separate diagnostic lane does not add trades to the base strategy.
- Across the prior-touch lane, the mean absolute ATR-normalized difference between signal close and next-bar open was only 0.0284 ATR. The price was generally already far from the OB when the confirmation candle closed; the next-open gap is not the main cause of the distance rejection.
- Exact two-of-three vote mix in the 658 prior-touch Train candidates:

| Exact 15m vote combination | Candidate n | Median distance | Within 0.5 ATR |
|---|---:|---:|---:|
| PULLBACK + VOLUME | 280 | 2.127 ATR | 27 |
| BREAKOUT + VOLUME | 216 | 5.123 ATR | 2 |
| PULLBACK + BREAKOUT + VOLUME | 110 | 3.343 ATR | 1 |
| PULLBACK + BREAKOUT | 52 | 3.562 ATR | 0 |

Of the 30 candidates within 0.5 ATR, 27 were PULLBACK + VOLUME. All eight executed Train trades also had this exact pair; seven ended at the initial stop and one reached TP3. This Train sample is too small for a robust inference, but it shows that simply removing breakout-containing signals would not have fixed the observed Train losses.

The capped OOS gross expectancy was -0.2395R before fees/slippage at every stress level. Therefore, reducing modeled trading costs alone cannot make this integrated candidate acceptable; the signal/structure itself also needs improvement.

These counts indicate a timing/definition mismatch between momentum-style 15m confirmation and a strict OB-retest entry, but the same-bar sample of 25 is too small to establish a better entry rule. No threshold was loosened and no OOS data was used to select a new threshold.

### Historical funding stress correction

PR #101 corrected the cost model so that observed XT historical funding cash flows remain fixed across 1.0x/1.5x/2.0x scenarios; only taker fees, slippage and configured reserve fallback are stressed. The 19 trades had aggregate historical funding of approximately -0.211R (a net credit under the simulator's sign convention). The previous implementation incorrectly multiplied this observed credit in stressed scenarios, artificially improving the 1.5x/2.0x results. The corrected replay above is the authoritative set of integrated stress metrics.

## 7. What the evidence says

1. **Regime/entry quality is not yet sufficient.** The best 12-combination candidate is still materially negative on the official frozen cohort.
2. **Changing entry timing alone does not rescue the edge.** Next-open, delayed and limit models all fail.
3. **Exit tuning alone does not rescue the edge.** ATR2 and the best tested TP/BE combination remain negative at all cost levels.
4. **Trading costs are material.** In the best 90-day 50-symbol combination, gross expectancy was only +0.0658R against 0.2427R average costs at 1x. On the official 292-day cohort, gross expectancy was approximately flat (+0.0032R) against 0.3981R average costs.
5. **Do not tune against these OOS results.** Use Train-only diagnostics to formulate one new, pre-registered hypothesis, then test it on a later untouched period. Do not lower the gate or access Holdout.
6. **Keep data limits explicit.** No fabricated XT Funding, no exchange substitution for XT Mark Price, no invented account equity or leverage.

## Next research priorities

- Audit the cost model and executable assumptions (taker/maker fees, slippage reserve, funding event timing) without changing the historical source data.
- Inspect long/short asymmetry and regime-conditioned outcomes on Train only; any proposed directional restriction must be frozen before a new OOS period.
- Evaluate structural/ATR/hybrid stop candidates as separate pre-registered variants, with psychological stop distance and portfolio risk tracked in R.
- Do not rerun the same parameter matrix on the same OOS window as if it were independent validation.

## Safety state

- Live trading: OFF.
- Automation/order execution: OFF.
- Holdout: NOT ACCESSED.
- Strategy approval: NONE.
- Account equity/leverage: NOT ASSUMED.
