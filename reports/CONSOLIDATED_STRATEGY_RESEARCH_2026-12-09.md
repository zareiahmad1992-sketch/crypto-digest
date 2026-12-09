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

## 6. What the evidence says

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
