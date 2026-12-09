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

### First-touch / one-bar retest hypothesis — Train-only outcomes

Implementation and diagnostic lanes: PR [#106](https://github.com/zareiahmad1992-sketch/crypto-digest/pull/106). The hypothesis requires the first two-of-three 15m confirmation on the first OB-touch candle or the immediately following 15m candle. It keeps the existing OB structural stop, 0.8%-3.5% stop bounds, Fibonacci ladder, TP1 net-RR >=1.1 at 1.5x, TP allocation, BE-after-TP1 and cost model. It compares a Train-only sensitivity lane without the 0.5 ATR distance gate against a strict lane that preserves the 0.5 ATR gate.

- 28 first-confirmation events: 25 on the touch candle, 3 on the next candle.
- 24 passed stop-distance bounds; all 24 had valid Fibonacci target ordering; 13 passed the TP1 net-RR gate and were simulated.
- No-distance lane: 13 raw Train trades, 13 non-overlapping, 11 after portfolio/concurrency/correlation cap.
- Strict 0.5 ATR lane: only 2 trades after the same stop/TP1 quality gates. Both were winners, but n=2 is not meaningful evidence.

| Cost | Capped Train n | Expectancy | PF | Max DD |
|---|---:|---:|---:|---:|
| 1.0x | 11 | +0.3317R | 1.5920 | 2.3137R |
| 1.5x | 11 | +0.2584R | 1.4358 | 2.4672R |
| 2.0x | 11 | +0.1851R | 1.2959 | 2.6207R |

The 13 raw Train outcomes at 1.5x comprised 6 TP3, 5 initial SL, 1 TIME_EXIT and 1 BE_STOP. Twelve of the 13 signals were PULLBACK+VOLUME; one was PULLBACK+BREAKOUT. Shorts were n=5 and longs n=8, so no directional restriction is justified. A descriptive IID bootstrap on the 13 raw trade returns gives a 95% interval of approximately -0.37R to +1.34R for mean expectancy; it crosses zero and does not account for serial/candidate dependence. The Train result is promising enough to freeze for one falsification check, but not to accept.

### One-time historical OOS sanity check — not independent validation

The Train-derived no-distance first-touch/next-bar hypothesis was frozen and evaluated once on the existing OOS portion in run [48295433274](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48295433274), artifact [16280276145](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48295433274/artifacts/16280276145), implemented in PR [#107](https://github.com/zareiahmad1992-sketch/crypto-digest/pull/107).

- 16 OOS first-confirmation events; 12 had valid stops; 8 passed the unchanged TP1 net-RR quality gate and were simulated.
- All 8 simulated trades survived portfolio/concurrency/correlation capping.
- Full 48h exit horizon was required to end before the study end. No OOS threshold sweep was run; this diagnostic does not feed the base acceptance gate.

| Cost | Capped OOS n | Expectancy | PF | Max DD |
|---|---:|---:|---:|---:|
| 1.0x | 8 | +0.4446R | 2.0432 | 1.6581R |
| 1.5x | 8 | +0.3744R | 1.8314 | 1.9365R |
| 2.0x | 8 | +0.3041R | 1.6411 | 2.2149R |

The 1.5x outcomes were 3 SL, 2 TIME_EXIT, 2 TP3 and 1 BE_STOP. The eight-trade sample remains fragile: a descriptive IID bootstrap 95% interval for mean return is approximately -0.54R to +1.33R, and removing the largest SOL winner reduces the raw mean from +0.374R to about +0.048R. The strict 0.5 ATR threshold would have retained only 2 of the 16 OOS candidates.

**This is not an independent final validation.** This historical OOS window had already been examined for the baseline strategy; therefore this one-time score is only a falsification/sanity diagnostic, is not eligible to promote or approve the candidate, and must not be used for further parameter tuning. The formal project gate still requires at least 30 capped OOS trades, positive expectancy and PF >=1.20 at both 1.5x and 2.0x with complete funding coverage. The original integrated baseline remains rejected (capped OOS n=9, expectancy -0.4379R/PF 0.5185 at 1.5x and -0.5063R/PF 0.4694 at 2x).

**Frozen next step:** preserve the first-touch/next-bar, no-distance hypothesis unchanged and evaluate it only on a future, untouched period after enough new XT data accumulate for at least 30 capped OOS trades. Do not change its rules using this reused historical OOS result.

## 7. What the evidence says

1. **Regime/entry quality is not yet sufficient.** The best 12-combination candidate is still materially negative on the official frozen cohort.
2. **Changing entry timing alone does not rescue the edge.** Next-open, delayed and limit models all fail.
3. **Exit tuning alone does not rescue the edge.** ATR2 and the best tested TP/BE combination remain negative at all cost levels.
4. **Trading costs are material.** In the best 90-day 50-symbol combination, gross expectancy was only +0.0658R against 0.2427R average costs at 1x. On the official 292-day cohort, gross expectancy was approximately flat (+0.0032R) against 0.3981R average costs.
5. **Do not tune against these OOS results.** Use Train-only diagnostics to formulate one new, pre-registered hypothesis, then test it on a later untouched period. Do not lower the gate or access Holdout.
6. **Keep data limits explicit.** No fabricated XT Funding, no exchange substitution for XT Mark Price, no invented account equity or leverage.

## Forward-validation pipeline status

PR [#110](https://github.com/zareiahmad1992-sketch/crypto-digest/pull/110) merged the isolated forward-only evaluator and scheduled GitHub Actions workflow. Its registered start is **2026-12-09 00:00 UTC**; pre-freeze candles are used only for indicator/causal-OB warmup and cannot enter scored entries or outcomes. Every scored candidate requires a full 48-hour resolution horizon before the evaluation cutoff.

The workflow is active at `.github/workflows/xt-ob-retest-forward.yml`, scheduled daily at **01:17 UTC (05:17 Armenia time)**, and can also be manually dispatched in GitHub Actions. It uses public XT candles and Funding history, produces research artifacts only, and applies the unchanged acceptance gate to the frozen retest candidate after portfolio/concurrency/correlation caps. Because full 48-hour trade resolution is mandatory, the first run able to score a complete trade is **2026-12-11**. A GitHub Actions Step Summary now displays capped counts, expectancy/PF at both stress levels, Funding coverage and gate status without opening the raw artifact. Passing the gate is not deployment approval; Holdout remains unaccessed and live execution remains off.

## Research-to-acceptance progress — 70%

**As of 2026-12-09.** This is a weighted project-roadmap completion estimate, not a probability of profitability, a validation score, or deployment approval.

| Milestone | Weight | Completed |
|---|---:|---:|
| Reproducible research infrastructure, tests and historical replay tooling | 20% | 20% |
| Fixed 15-symbol XT cohort, fees, funding coverage and corrected cost-stress accounting | 20% | 20% |
| Candidate discovery, Train diagnostics, frozen hypothesis, forward-only evaluator and daily reporting | 30% | 30% |
| Untouched forward evidence: at least 30 capped trades and all expectancy/PF/funding gates passed | 20% | 0% |
| Separate Holdout review and final independent decision | 10% | 0% |
| **Total roadmap completion** | **100%** | **70%** |

### What the 70% means

- Engineering and research preparation is substantially complete. The daily forward validator is active and its CI is passing.
- The original integrated baseline remains rejected; it is not being presented as a viable strategy.
- The Train-derived retest candidate has 11 capped Train trades and 8 capped trades in a previously examined historical OOS sanity window. Neither sample counts toward the required 30 untouched forward trades.
- The independent forward sample is not yet mature: no complete 48-hour forward outcome set has been reported. The first scheduled runs begin after the freeze and only trades whose complete 48-hour horizon has elapsed may be scored.
- Therefore, **independent acceptance evidence remains 0/20 weighted points and Holdout/final review remains 0/10**. The candidate is not approved.

The percentages must only increase when the corresponding evidence milestone is actually achieved; code commits, more workflow runs, and unscored signals alone do not count as validation progress.

### Forward-boundary audit correction

PR [#114](https://github.com/zareiahmad1992-sketch/crypto-digest/pull/114) adds an additional isolation rule: pre-freeze candles may warm indicators and causal OB state, but an OB touch before **2026-12-09 00:00 UTC** cannot start a forward candidate. The first-touch timestamp must itself be at or after the registered freeze. Historical Train/OOS behavior is unchanged.

## Parallel research evidence update — 2026-12-09

This section records exploratory Actions outputs from the 2026-12-09 parallel research runs. These results do **not** change the frozen OB retest acceptance gate or the 70% research-to-acceptance roadmap estimate.

### 180-day exploratory 50-symbol comparisons

The parallel lanes downloaded all 50 requested current XT symbols. Fee metadata matched 50/50, and historical Funding coverage was complete for 50/50 with no reserve fallback.

- **Regime/entry matrix** (run [#48312322597](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48312322597)): 12 regime/entry combinations were evaluated on the current 50-symbol universe. All had negative capped OOS expectancy. Best 1.5x cost result was `ICHIMOKU+ADX20_DI + BREAKOUT+VOLUME`, n=1,032, expectancy -0.3543R, PF 0.3820. At 2.0x, n=1,075, expectancy -0.4511R, PF 0.2842. This is exploratory, not a fixed-15-symbol or untouched-forward validation.
- **SMC structure matrix** (artifact `xt-parallel-smc-structure-38`): 48 combinations (16 structure variants × 3 regime comparisons) were evaluated. None qualified. Best capped OOS PF was 0.2952 with expectancy -0.5793R (n=275). This lane is an exploratory one-cost-model comparison, not a formal 1.5x/2.0x acceptance test.
- **Momentum/timeframe matrix** (artifact `xt-parallel-momentum-timeframes-38`): 12 combinations across 15m/30m were evaluated. Best capped OOS result was 30m `ICHIMOKU+SUPERTREND / RSI+OBV`, n=1,941, expectancy -0.2933R, PF 0.4642. All reported variants remained negative in expectancy.
- **Walk-forward and exit candidate generation** in the initial 180-day run produced zero raw candidates / zero completed outcomes in the legacy report. Do not interpret this as a measured strategy return; it was absence of generated candidate observations. The candidate-generation funnel was added separately in PR #117 so a subsequent run can show where bars are removed.

### Candidate-generation funnel now instrumented

PR [#117](https://github.com/zareiahmad1992-sketch/crypto-digest/pull/117) is merged. Its first 90-day / 50-symbol exit-factorial run [#48316227383](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48316227383) reports complete 50/50 Funding and fee coverage, 434,700 bars evaluated, 376,950 directional-BTC bars, 290,975 matching asset/BTC regime bars, 85,975 regime mismatches, and 215,304 hard setup rejections. It returned 75,671 structural setups, of which 69,925 carried soft-gate rejections and 5,746 passed the base gates.

The same 90-day / current 50-symbol experiment generated 54 exit/stop variants. The strongest capped OOS result at base costs was `ADX25_EMA20_PULLBACK_ATR2_TP1_BE`, n=171, expectancy -0.0639R, PF 0.8670. At 1.5x, the strongest result was `BE_FACTORIAL_ON_0.8pct_no_be`, n=913, expectancy -0.1747R, PF 0.7581; at 2.0x it was n=913, expectancy -0.2747R, PF 0.6522. No variant met positive expectancy or PF 1.20. This is an exploratory current-universe study and is not the official fixed-15 cohort validation.

### Paired entry-timing cohort correction

The first paired entry-timing run [#48316227392](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48316227392) used a duplicated 15-symbol list that did not match the registered frozen cohort (it substituted SUI/NEAR/APT for DOT/UNI/XLM). Its results are retained only as a diagnostic and are **not** admissible as evidence for the registered cohort.

PR [#118](https://github.com/zareiahmad1992-sketch/crypto-digest/pull/118) is merged. The entry-timing experiment now imports the exact `COHORT_15` constant from `htf1h_ob_ichimoku_fib.py`, with a regression test asserting all 15 registered symbols. CI passed. Corrected run [#48317867442](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48317867442) completed on the official cohort:
- all 15 symbols downloaded; fee metadata matched 15/15; XT Funding coverage was complete for 15/15 with no reserve fallback;
- 1,372 qualifying signals; 1,286 valid delayed-entry geometries; 1,076 pullback-limit fills, 176 unfilled, 120 ambiguous fill bars and 0 invalid fills (78.43% limit fill rate);
- next-open OOS n=502, expectancy -0.3635R, PF 0.5237; portfolio/correlation-capped OOS n=273, expectancy -0.3808R, PF 0.5113;
- one-bar-delayed OOS n=479, expectancy -0.5598R, PF 0.4249; capped n=280, expectancy -0.6732R, PF 0.3248;
- 0.25-ATR pullback-limit OOS n=412, expectancy -0.4225R, PF 0.5305; capped n=224, expectancy -0.5265R, PF 0.4436.

| Entry timing | OOS expectancy / PF (base costs) | Capped OOS expectancy / PF (base costs) | OOS expectancy / PF at 1.5x | OOS expectancy / PF at 2.0x |
|---|---:|---:|---:|---:|
| Next 15m open | -0.3635R / 0.5237 | -0.3808R / 0.5113 | -0.5548R / 0.3700 | -0.7461R / 0.2639 |
| One 15m bar delayed | -0.5598R / 0.4249 | -0.6732R / 0.3248 | -0.8524R / 0.2884 | -1.1451R / 0.2020 |
| 0.25-ATR pullback limit | -0.4225R / 0.5305 | -0.5265R / 0.4436 | -0.6532R / 0.3775 | -0.8838R / 0.2710 |

The corrected cohort removes the earlier universe mismatch, but this remains a retrospective 60/40 historical split, not an untouched holdout or forward sample. It is a paired entry-timing diagnostic, not the frozen first-touch OB retest candidate itself. None of these variants has positive OOS expectancy or PF near 1.20; no entry timing is promoted based on these results.

### TradingView-inspired idea matrix — 180 days, 50 XT symbols

Source run: [#48312322597](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48312322597) · [artifact #16294610342](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48312322597/artifacts/16294610342)

- 10,866 raw baseline candidates; all 50 requested symbols downloaded.
- Fee metadata and historical XT Funding covered 50/50 symbols; no Funding reserve fallback.
- Eight independent idea templates were evaluated: next-open baseline, 2-of-3 regime vote, EMA20 pullback, VWAP/EMA50/200/RSI, net reward/risk gate, passive limit-at-trigger, Donchian20/EMA200 breakout, Bollinger squeeze release, and adaptive EMA/ADX/RSI/volume. (The first item is the baseline, followed by the eight idea variants.)
- **0/8 idea variants had positive correlation/concurrency-capped OOS expectancy; 0/8 reached PF 1.20 even at base costs.** Every one weakened further at 1.5x and 2.0x costs.
- The passive-limit variant has optimistic touch-fill assumptions; queue position, partial fills, rebates and adverse selection are not observable in this historical data. It is not evidence of executable maker performance.

| Variant | Capped OOS n | Base expectancy / PF | 1.5x expectancy / PF | 2.0x expectancy / PF |
|---|---:|---:|---:|---:|
| Next-open baseline | 1,080 | -0.3363R / 0.4546 | -0.4889R / 0.3014 | -0.6416R / 0.1941 |
| 2-of-3 regime vote | 785 | -0.3145R / 0.4743 | -0.4647R / 0.3144 | -0.6149R / 0.2043 |
| EMA20 pullback | 707 | -0.3683R / 0.4192 | -0.5193R / 0.2770 | -0.6704R / 0.1799 |
| VWAP + EMA50/200 + RSI | 1,026 | -0.3276R / 0.4602 | -0.4820R / 0.3008 | -0.6364R / 0.1914 |
| Net reward/risk gate | 1,072 | -0.3215R / 0.4692 | -0.4661R / 0.3144 | -0.6108R / 0.2040 |
| Passive limit at trigger close | 1,053 | -0.3401R / 0.4549 | -0.4929R / 0.3039 | -0.6456R / 0.1973 |
| Donchian20 + EMA200 | 237 | -0.3657R / 0.4390 | -0.5358R / 0.2878 | -0.7059R / 0.1850 |
| Bollinger squeeze release | 306 | -0.3269R / 0.4722 | -0.4947R / 0.3063 | -0.6625R / 0.1965 |
| Adaptive EMA/ADX/RSI/volume | 761 | -0.3277R / 0.4640 | -0.4668R / 0.3145 | -0.6060R / 0.2074 |

These are exploratory results on the current 50-symbol universe, not the registered frozen 15-symbol cohort and not untouched forward validation. They do not justify promoting the least-negative variant or changing the frozen OB retest hypothesis.

### Latest strategy-experiments lane — explicit zero-candidate diagnostic

Source run: [#48334303435](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48334303435) · [exit/cost artifact #16301080019](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48334303435/artifacts/16301080019)

The 90-day, 50-symbol `strategy_experiments.py` lane completed its data and fee/Funding collection (50/50 symbols; no Funding reserve fallback), but generated **zero candidates and zero variants**. Its instrumented funnel evaluated 434,700 bars: 376,850 had directional BTC context, 290,598 also matched the asset 1h regime, and all 290,598 matching bars were rejected by setup evaluation: 214,245 `no_pattern`, 75,640 `bad_sizing`, 405 `stop_wide`, and 308 `chase`. No trade outcomes or performance estimate exist for this lane.

This zero-candidate result belongs to the `strategy_experiments.py` lane. It is not the separate PR #117 exit-factorial experiment that produced 54 exit/stop variants and an instrumented 75,671 structural setups. Their candidate definitions and counts must not be merged into one sample.

### Research interpretation

These exploratory comparisons consistently show that additional regime, structure, momentum, delayed-entry, and exit-policy filters have not yet produced a candidate with positive capped OOS expectancy and PF >=1.20 under the relevant stress assumptions. They must not be used to select a "least bad" configuration or tune the frozen forward candidate. No live thresholds, sizing, stops, targets, or order behavior were changed. Holdout remains untouched and live/order execution remains disabled.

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
