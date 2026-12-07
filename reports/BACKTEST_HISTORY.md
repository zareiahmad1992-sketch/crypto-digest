# Backtest & Research History

Last updated: 2026-12-07 (UTC)
Repository: `zareiahmad1992-sketch/crypto-digest`
Purpose: durable experiment log. Every run is research-only; none of these results authorizes live trading.

## Decision rules

- Never select a strategy on win rate alone.
- Primary selection metrics: net OOS expectancy (R/trade), profit factor, drawdown, sample size, stability across symbols/windows, and correlation/portfolio-capped OOS.
- Current research gate: at least 30 OOS trades, expectancy > 0R, PF >= 1.20, then confirm on a later untouched holdout and stress transaction costs.
- Costs include configured XT taker fees and slippage/funding reserves; where exact historical fills/L2 are unavailable, these are estimates.
- A successful GitHub Actions run means the code completed, not that the strategy is profitable.
- Live XT order execution remains disabled.

## Latest parallel research batch — XT Parallel Research Lanes #10

- Workflow run: [#10](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/47797513278)
- Run ID: `47797513278`; commit: `0ed88c0f029a399b3eda561eb7a6594b74a6acee`
- Completed: 2026-12-07 10:55 UTC; status: success.
- Common market scope for these lanes: XT USDT-M public futures, 180 days, up to 50 symbols (50 downloaded). Historical funding coverage was reported complete for 50 symbols in the SMC lane; each lane has its own coverage/assumptions.
- Five artifacts were emitted. GitHub Actions artifacts are temporary (30-day expiry); the durable conclusions and metrics below are committed here.

### Lane A — staged regime + entry pairs

Artifact: `xt-parallel-regime-and-entry-10` (artifact ID `16050242312`; `staged_signal_research.json`)

- Tested 4 regime pairs × 3 entry pairs = 12 combinations.
- Common exit: ATR 1.5 stop; TP1/2/3 = 1R/2R/3R; 50/25/25 scale-out; BE after TP1; conservative stop-first intrabar; 48h max hold.
- Best raw OOS combination: `ICHIMOKU + ADX20/DI` with `BREAKOUT + VOLUME`.
  - OOS: 2,687 trades; win rate 54.89%; expectancy -0.0980R; PF 0.8233; max DD 480.32R.
  - OOS with correlation/portfolio cap: 652 trades; win rate 45.40%; expectancy -0.2656R; PF 0.6066; max DD 217.90R.
- Result: best relative combination in this lane, but still net-negative; not qualified.

### Lane B — management, ADX and cost stress

Artifact: `xt-parallel-exits-and-costs-10` (artifact ID `16050941777`; `strategy_experiments.json`)

- Tested 10 base management/entry variants and 1.5x/2.0x cost stress cases (30 variants total).
- Best correlation-capped OOS result: `ADX25 + EMA20 Pullback + ATR2 + TP1/BE`.
  - OOS capped: 290 trades; win rate 50.69%; expectancy -0.1669R; PF 0.7166; max DD 52.14R.
- Result: best relative candidate in this lane, but still negative after costs and below PF gate.

### Lane C — walk-forward profile and filter attribution

Artifact: `xt-parallel-walk-forward-10` (artifact ID `16051260232`; `xt_walk_forward.json`)

- XT 15m entry / 1h regime, 180 days, 50 symbols; 141,010 raw structural candidates, 10,852 base-gate candidates and 10,845 completed outcomes.
- Profile A OOS: 1,477 trades; win rate 44.62%; expectancy -0.2598R; PF 0.6328; max DD 424.61R.
- Profile A portfolio/correlation-capped: 1,366 trades; win rate 43.12%; expectancy -0.3496R; PF 0.5366; max DD 481.22R.
- Best tested filter combination by capped OOS expectancy: `short_volume15_close75_stop08`.
  - 216 trades; win rate 50.00%; expectancy -0.0793R; PF 0.8678; max DD 29.33R.
- Loss attribution for Profile A OOS: LONG 324 trades, net expectancy -0.5543R, PF 0.349; SHORT 1,153 trades, net expectancy -0.1771R, PF 0.7345.
- Result: short-side filter is the least-bad candidate in this sweep, but still loses; do not turn off longs or enable this filter in production based on this single exploratory window.

### Lane D — SMC / market structure

Artifact: `xt-parallel-smc-structure-10` (artifact ID `16051436645`; `smc_structure_research.json`)

- 16 structure variants × 3 regime comparisons = 48 combinations; pivot/BOS-CHoCH, liquidity sweep, Order Block/Fibonacci, and EMA/ADX or Ichimoku/Supertrend regimes.
- Best non-empty OOS combination: `pivot3 + close-based sweep + Fibonacci + EMA20/50/ADX20-DI`.
  - OOS: 399 trades; win rate 43.36%; expectancy -0.5170R; PF 0.3605; max DD 212.99R.
  - OOS portfolio-capped: 261 trades; win rate 41.76%; expectancy -0.5629R; PF 0.3240; max DD 151.87R.
- Result: SMC definitions as tested are strongly negative after modeled costs; do not advance this version. Some variants produced zero OOS trades and are not rankable.

### Lane E — momentum, volume and timeframe

Artifact: `xt-parallel-momentum-timeframes-10` (artifact ID `16052152655`; `momentum_volume_timeframes.json`)

- 12 combinations: 15m/30m, EMA20/50+ADX20/DI or Ichimoku+Supertrend, and MACD/RSI/OBV confirmation combinations.
- Best raw OOS combination: `30m + ICHIMOKU/SUPERTREND + MACD/OBV`.
  - OOS: 6,769 trades; win rate 45.16%; expectancy -0.2530R; PF 0.6092; max DD 1,897.81R.
  - OOS portfolio-capped: 939 trades; win rate 31.42%; expectancy -0.5071R; PF 0.3738; max DD 512.94R.
- Result: no profitable combination; increasing timeframe to 30m did not solve the cost/edge problem.

## Earlier completed research

### XT walk-forward baseline — Run #17

- Workflow result: successful; 90-day research, up to 50 USDT-M symbols, 15m/1h.
- Base Profile A OOS: 874 trades; win rate 46.91%; expectancy -0.1986R; PF 0.7079; max DD 213.89R.
- Matrix leader reported earlier: `ICHIMOKU + ADX20/DI` with `BREAKOUT + VOLUME`: 1,541 trades; win rate 59.96%; expectancy -0.0073R; PF 0.986.
- With correlation constraint: expectancy -0.3162R; PF 0.562.
- Interpretation: near breakeven before portfolio constraint, not profitable or qualified.

### XT walk-forward baseline — Run #16

- Overall: 1,905 trades; win rate 45.67%; expectancy -0.2421R; PF 0.651; max DD 502.80R.
- OOS: 874 trades; win rate 46.91%; expectancy -0.1984R; PF 0.708; max DD 213.68R.
- Best relative candidate then: `ADX25 + EMA20 Pullback + ATR2 + TP1/BE`: 921 trades; win rate 55.48%; expectancy -0.0961R; PF 0.828; OOS 375 trades, win rate 53.33%, expectancy -0.0867R, PF 0.854.
- No symbol passed the confirmation gate.

## Current conclusion

No tested strategy has met the minimum acceptance gate. The best historical raw candidate in Run #17 was close to breakeven, while the newest batch's best capped candidate is still negative (-0.0793R, PF 0.8678). Treat all candidates as research-only. Preserve these experiment definitions and outcomes to prevent repeating failed parameter combinations without a specific hypothesis.

## Active / queued work

- XT Parallel Research Lanes run #15 (run ID `47803600560`) was still queued when this history was written; no result is recorded for it yet.
- Add each later run as a new dated section. Keep original artifacts where possible, but never rely on temporary Actions artifacts as the only historical record.


## Next TradingView-inspired experiment batch — XT Parallel Research Lanes #18

- Commit under test: `ef6210ffcfb9b83b7fb018df0ecdf44753263c38`
- Workflow run: [#18](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/47806009740)
- Reliability tests: [Python Reliability Tests #292](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/47806009819)
- Status at queue registration: research workflow pending; reliability workflow in progress.
- Existing TradingView lane expanded from 6 to 9 variants; the 3 new variants are:
  1. `F_donchian20_ema200_breakout`: confirmed close outside the prior 20-candle Donchian range, aligned with EMA200.
  2. `G_bollinger_squeeze_release`: prior Bollinger(20,2) squeeze inside Keltner(20,1.5 ATR), followed by a confirmed band release.
  3. `H_adaptive_ema_adx_rsi_volume`: EMA21/50/200 stack, 1h ADX>=20, directional RSI band, volume>=1.2x prior 20-bar average, candle body>=0.5 ATR, and ATR% between 0.15 and 3.0.
- All new filters use only data available at or before the signal candle. The common XT fee, slippage, historical-funding/reserve logic, ATR exit engine, chronological train/OOS split, correlation cap, and 1x/1.5x/2x cost sensitivity remain in place.
- Added regression tests for Donchian prior-channel handling, no future-candle use, and insufficient-history behavior.
- No performance result is available until run #18 completes. These are research candidates, not accepted strategies.

### TradingView research references

- TradingView Pine Script strategy documentation: https://in.tradingview.com/pine-script-docs/faq/strategies/
- Community strategy concepts reviewed: Donchian/EMA/ATR breakout, adaptive EMA/ADX/RSI/volume pullback, and volatility squeeze release. Third-party published backtests are treated as idea sources only, not evidence of profitability.


## XT cost / stop / take-profit controlled A/B batch (90-day window)

- Implementation commit: `e7e905aaf1cc4de27468737d831928776233a115`
- Research workflow: [XT Parallel Research Lanes](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/47808397501) (run # status pending at registration; waits behind earlier queued work).
- Regression workflow: [Python Reliability Tests](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/47808397322) — passed after fixing the two-target exit simulator.
- The exits-and-costs lane is pinned to 90 days; same accepted live-entry candidate stream, 1.5x ATR stop, XT taker fees, two-sided slippage reserve, historical funding where coverage is complete, and configured reserve fallback.
- Controlled variants: A0 baseline TP 1.2/2.5/4.0 (50/25/25); B1 minimum stop-distance filter 0.8% (plus 0.6% sensitivity); B2 two targets 1.5R/3.0R (50/50) with and without BE after TP1; B3 combines the 0.8% minimum stop filter with the two-target ladder (with and without BE), plus 0.6% sensitivity.
- Important interpretation: `MIN_STOP_PCT` rejects candidates whose ATR-derived stop is too tight; it does not widen or move the stop. This isolates the selection effect from a stop-distance change.
- Reports now include average taker-fee R, slippage R, funding R, total cost / gross winning R, early SL exits within the first three 15m candles, BE-stop rate, and raw plus correlation/position-capped OOS metrics.
- Two-target exit allocation is explicitly implemented as 50% at 1.5R and 50% at 3R; the simulator no longer routes this configuration through the old three-target split.
- No profitability result is available until the Actions backtest lane completes. No live signal thresholds or order execution were changed.


## BE exit-policy factorial follow-up (2026-12-07)

- Latest implementation: `b5bfa7feaac41fd4cea140dc19029ac9efb2f2b6` (BE policy simulator and regression tests; subsequent documentation commits add the architecture/acceptance docs).
- Dedicated workflow: [XT Exit Policy Factorial Research #1](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/47810061394) — in progress at documentation time. The previous broad XT run #23 was queued on an older commit and is not the authoritative run for the new policy code.
- Regression tests: [Python Reliability Tests](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/47809868310) — passed on the simulator/test commit (115 tests).
- New policy factor: fixed 3-target TP ladder `1.2R / 2.5R / 4R`, allocation `50% / 25% / 25%`; `MIN_STOP_PCT` OFF versus 0.8%; each crossed with `be_after_tp1`, `be_after_tp2`, and `no_be` (six cells total).
- `be_after_tp2` moves the remaining stop to TP1 after TP2; it is intentionally restricted to a three-target ladder because a two-target ladder has no remaining runner after TP2. `no_be` keeps the initial stop. Delayed/no-BE stops after TP1 are recorded separately as `POST_TP1_FULL_SL`; the TP1 lock stop is `TP1_LOCK_STOP`; BE exits are `BE_STOP`.
- Intrabar handling remains conservative: active SL is checked before targets; if a stop newly activated by a TP is also touched within the same OHLC candle, the remaining size is closed at that stop. Regression tests cover this behavior.
- Each cell is repriced at 1.0x, 1.5x, and 2.0x execution-cost assumptions and reports raw OOS and portfolio/correlation-capped OOS, expectancy, PF, max drawdown, BE count, post-TP1 full-SL count, and cost components.
- The dedicated workflow now runs only the exit-policy lane. Changes to `strategy_experiments.py` no longer trigger the six-lane general research matrix, preventing unrelated previously tested lanes from being rerun.
- No profitability result is available until the dedicated workflow artifact is complete and inspected. No live alert thresholds or order execution were changed.

## Strategy promotion and architecture references

- Formal accept/reject checklist: [docs/STRATEGY_ACCEPTANCE_GATE.md](../docs/STRATEGY_ACCEPTANCE_GATE.md).
- Current architecture, completed components, known gaps, and priorities: [docs/FUTURES_ARCHITECTURE_STATUS.md](../docs/FUTURES_ARCHITECTURE_STATUS.md).
- Key remaining caveats: A+ can currently be reached using only five price-derived confirmations when external data is unavailable; historical OI/Depth/Spread snapshots are not yet joined to candles; and the 90-day exit experiment has no untouched holdout period.

## Retrospective symbol stability review (2026-12-07)

Scope: existing 180-day XT walk-forward artifacts from runs #10 and #15, the 12-combination staged regime/entry matrix, and the completed 90-day exit-policy factorial. No new backtest was launched for this review.

### Symbol-level findings

The 180-day walk-forward symbol tables (symbol_stability) contain no symbol that passes the full gate (at least 30 OOS trades, positive net OOS expectancy, PF >= 1.20). The closest candidates in Profile A were:

| Symbol | Profile A OOS trades | OOS expectancy | OOS PF | All-period expectancy | Assessment |
|---|---:|---:|---:|---:|---|
| STX/USDT | 29 | +0.1415R | 1.2780 | +0.1858R | Best relative candidate; one trade short of minimum OOS sample |
| 1000PEPE/USDT | 20 | +0.1503R | 1.2906 | -0.0549R | Positive OOS but small sample and negative all-period result |
| KAS/USDT | 32 | +0.0154R | 1.0264 | -0.1958R | Sample sufficient, but PF below 1.20 and all-period loss |
| FET/USDT | 31 | +0.0301R | 1.0561 | -0.0914R | Sample sufficient, but PF below 1.20 and all-period loss |

Profile A+ does not validate these as robust winners: STX had 13 OOS trades and 1000PEPE had 10, both below the sample threshold. The high A+ results for 1000PEPE (+0.3525R, PF 1.7677) and STX (+0.1715R, PF 1.3580) are therefore small-sample observations, not acceptance evidence.

### Cross-combination consistency

Across the 12 staged regime/entry combinations, the most repeatably positive symbol-level observations (OOS samples with at least 20 trades) were:

| Symbol | Positive combinations | Combinations with sufficient sample | Mean OOS expectancy across those combinations | Cross-check |
|---|---:|---:|---:|---|
| GALA/USDT | 8 | 11 | +0.093R | Rejected as a broad-universe winner: Profile A OOS -0.3305R, PF 0.5369 |
| 1000PEPE/USDT | 6 | 10 | +0.090R | Candidate only; Profile A OOS n=20, all-period expectancy -0.0549R |
| STX/USDT | 6 | 9 | +0.032R | Strongest cross-check: Profile A all-period +0.1858R, OOS +0.1415R, but OOS n=29 |
| WIF/USDT | 5 | 9 | +0.022R | Rejected: Profile A OOS -0.0894R, PF 0.8594 |
| OP/USDT | 5 | 11 | +0.007R | Rejected: Profile A OOS -0.1542R, PF 0.7782 |

GALA illustrates why choosing a symbol from the best few variants alone creates selection bias: it ranked highly across the staged matrix but lost materially in the broader Profile A walk-forward. STX and 1000PEPE are the only names worth retaining as a provisional research watchlist, not as approved trading symbols. KAS and FET are secondary observations only; their PF and all-period results fail the gate.

### Repeated runs and exit-policy cross-check

- Runs #10 and #15 produced near-identical 180-day symbol-level results and staged-matrix rankings. They use essentially the same historical window/universe and must not be counted as two independent holdout confirmations.
- The completed 90-day BE factorial artifact (run #1, artifact ID 16055452221) reports aggregate strategy/exit-policy results, not a per-symbol breakdown. Its best raw OOS cell was MIN_STOP_PCT ON + no_be at -0.0586R expectancy and PF 0.9098; portfolio-capped it was -0.1241R and PF 0.8136. Thus no exit policy provides an aggregate profitability confirmation for any symbol.
- The current evidence does not justify narrowing the live scanner or relaxing A/A+ rules. Preserve the 50-symbol research universe until a dedicated, pre-registered symbol-focused validation and later untouched holdout are completed.

### Review decision

- **Provisional research watchlist only:** STX/USDT, 1000PEPE/USDT.
- **Do not promote:** GALA, WIF, OP, KAS, FET on the evidence above.
- **Accepted/proven profitable symbols:** none.
- Next symbol-specific experiment, if approved later, should freeze this two-symbol shortlist before testing, retain the same signal/exit/cost model, report raw and portfolio-capped OOS, and use a later untouched time window. No live trading eligibility is implied.
## Queue reconciliation and completed Run #15 results (2026-12-07)

### Queue status checked against GitHub Actions

- XT Parallel Research Lanes #15 (run 47803600560): completed successfully; all six jobs succeeded and all six artifacts were downloaded and inspected.
- XT Parallel Research Lanes #18 (run 47806009740): cancelled before producing jobs/artifacts. This was the 9-variant TradingView-inspired batch (including Donchian, Bollinger squeeze, and adaptive EMA/ADX/RSI/volume ideas); no result can be inferred from its code or tests.
- XT Parallel Research Lanes #23 (run 47808397501): cancelled before producing jobs/artifacts. This was the controlled 90-day stop/TP/min-stop batch; no backtest result exists for that run.
- XT Exit Policy Factorial Research #1 (run 47810061394): completed successfully; artifact 16055452221 inspected below.
- XT Parallel Research Lanes #29 (run 47809868385): still queued at review time. Jobs exits-and-costs and walk-forward were in progress; regime-and-entry, TradingView ideas, SMC, and momentum/timeframes were queued. This run is the pending broad batch and includes the six research lanes; do not launch duplicate broad lanes while it is pending.
- The two cancelled runs had no job IDs available to rerun individually. The available GitHub connection supports reading runs/artifacts and rerunning failed jobs, but does not expose a workflow-dispatch action; run #29 remains the active queued path for the broad research lanes.

### Run #15 — 180-day / 50-symbol results

All six lane jobs succeeded. Artifacts were inspected, not just marked successful:

| Lane | Best raw OOS result | Portfolio/correlation-capped OOS | Decision |
|---|---|---|---|
| Walk-forward Profile A | 1,480 trades; -0.2620R; PF 0.6303 | 1,368 trades; -0.3472R; PF 0.5384 | Reject |
| Staged regime/entry (12 pairs) | Ichimoku + ADX20/DI with Breakout + Volume: 2,694 trades; -0.0964R; PF 0.8261 | -0.2674R; PF 0.6049 | Best relative lane candidate, still negative |
| Management/exits/costs | ADX25 + EMA20 Pullback + ATR2 + TP1/BE: 699 trades; -0.1358R; PF 0.7700 | -0.1618R; PF 0.7236 | Best relative exit candidate, still negative |
| SMC structure | Best non-empty: pivot3 + close-based sweep + Fibonacci + EMA20/50/ADX20-DI: 400 trades; -0.5232R; PF 0.3571 | -0.5663R; PF 0.3229 | Reject; all non-empty variants negative |
| Momentum/timeframes | 30m + Ichimoku/Supertrend + MACD/OBV: 6,774 trades; -0.2533R; PF 0.6091 | -0.5003R; PF 0.3810 | Reject |
| TradingView-inspired (6 variants) | A regime vote 2-of-3: 1,974 trades; -0.2006R; PF 0.6705 | -0.2648R; PF 0.5851 | Reject; this is distinct from cancelled 9-variant Run #18 |

Walk-forward symbol observations remain provisional only: STX OOS n=29, +0.1415R, PF 1.2780; 1000PEPE OOS n=20, +0.1503R, PF 1.2906. Neither meets the 30-trade minimum; 1000PEPE also has negative all-period expectancy. No symbol qualifies.

### Completed BE factorial — six states and cost stress

Run #1 (90 days, 50 symbols, 50/50 funding-history coverage) completed successfully. The six primary OOS cells were:

| MIN_STOP_PCT | Exit policy | OOS trades | Expectancy | PF | Max DD | BE exit rate |
|---|---|---:|---:|---:|---:|---:|
| OFF | be_after_tp1 | 1,824 | -0.2283R | 0.6496 | 485.25R | 37.83% |
| OFF | be_after_tp2 | 1,626 | -0.1305R | 0.8057 | 300.59R | 0% |
| OFF | no_be | 1,488 | -0.0826R | 0.8777 | 214.07R | 0% |
| ON (0.8%) | be_after_tp1 | 994 | -0.1352R | 0.7832 | 199.84R | 33.30% |
| ON (0.8%) | be_after_tp2 | 938 | -0.0860R | 0.8655 | 160.47R | 0% |
| ON (0.8%) | no_be | 870 | -0.0586R | 0.9098 | 127.28R | 0% |

The relative leader is MIN_STOP_PCT ON + no_be, but it remains unprofitable (PF < 1). At 1.5x and 2.0x costs it deteriorates to -0.1576R / PF 0.7799 and -0.2566R / PF 0.6721. Its portfolio-capped base result is -0.1241R / PF 0.8136. No BE policy passes acceptance.

### Run #15 and Run #10 are not independent holdouts

Run #15 largely reproduces the same research hypotheses and overlapping 180-day sample as #10. Small metric differences reflect data/candidate implementation revisions, not independent confirmation. Do not count them as separate validation periods.

### Current operational decision

- Keep all strategies and symbol choices research-only; no A/A+ promotion and no live order execution.
- Do not narrow the live scanner based on the STX/1000PEPE observations yet.
- Wait for Run #29 to finish; inspect each artifact and append its metrics here. It is especially relevant because the earlier Run #18 and #23 were cancelled and emitted no artifacts.

### Run #29 — 180-day broad research refresh (in progress at 2026-12-07 12:23 UTC)

Run 47809868385 now has five successful research jobs and one remaining TradingView-ideas job in progress. Artifacts received and inspected for walk-forward, exits/costs, regime/entry, SMC, and momentum/timeframes. All five report 50 downloaded symbols and complete XT funding-history coverage for all 50 (no reserve-fallback symbols); the TradingView artifact is still pending. The walk-forward A profile remains negative in OOS: 1,477 trades, expectancy -0.2618R, PF 0.6303; A+ is -0.3279R / PF 0.5503. The prior STX/PEPE per-symbol observations remain too small for acceptance. Do not treat this run as an independent holdout.

### Fixed 12-symbol cohort validation — frozen and launched

Added `cohort_research.py` and `.github/workflows/xt-cohort-validation.yml`. Run 47819315084 uses a frozen 12-contract cohort: BTC, ETH, SOL, BNB, XRP, DOGE, ADA, AVAX, LINK, SUI (core liquidity group), plus STX and 1000PEPE (separately labelled exploratory watchlist). Four independent lanes are scheduled with a maximum of two concurrent jobs: walk-forward, regime/entry, exits/costs, and TradingView-inspired variants. At the last status check, regression tests passed in both active jobs and the walk-forward and regime/entry backtests were running; exits/costs and TradingView were queued.

The cohort is a diagnostic on overlapping historical data, not an untouched final holdout. The selection list and parameters are frozen before the run; no symbol substitutions will be made after seeing results. A prospective untouched holdout must be collected after this strategy/cohort freeze. The live 50-symbol scanner is unchanged; no live execution or grade promotion is authorized by this experiment.


### Run #29 — final result (all six lanes successful)

Run 47809868385 completed with six successful jobs and six inspected artifacts. All six used 50 downloaded XT USDT-M contracts; fee metadata matched all 50 and historical funding coverage was complete for all 50 (no reserve fallback). The walk-forward OOS A profile remained negative (1,477 trades, -0.2618R, PF 0.6303); A+ was -0.3279R / PF 0.5503. Regime/entry's best OOS combination was EMA20/50 + ADX20/DI with breakout + volume: 3,918 trades, -0.3248R, PF 0.4544 (correlation-capped: -0.3041R / PF 0.4567). Exit factorial's relative best was MIN_STOP 0.8% + no BE: 869 trades, -0.0573R, PF 0.9117; still below breakeven. TradingView-inspired best was Bollinger squeeze release: 496 OOS trades, -0.2847R, PF 0.5318 (capped -0.3285R / PF 0.4755). All momentum/timeframe variants and all nonempty SMC variants remained negative. No lane or symbol is approved for live trading.

The fixed 12-symbol cohort validation (run 47819315084) remains active. At the latest check, walk-forward and regime/entry backtests were running; their regression tests had passed. Exits/costs and TradingView lanes were queued. See the run for live status and artifacts when available.


### Fixed 12-symbol cohort — Run #1 complete (2026-12-07)

Workflow 47819315084 completed all four jobs successfully. All reports used the exact frozen 12-symbol universe (BTC, ETH, SOL, BNB, XRP, DOGE, ADA, AVAX, LINK, SUI, STX, 1000PEPE); fee metadata matched all 12 and historical funding coverage was complete for all 12. This is a retrospective diagnostic on a historical window already used by prior research, not an untouched holdout.

Walk-forward:
- B-watch: OOS n=553, expectancy -0.2842R, PF 0.6069.
- A: OOS n=409, expectancy -0.3036R, PF 0.5910.
- A+: OOS n=201, expectancy -0.3129R, PF 0.5786.
- No A/A+ symbol qualified.
- STX: OOS n=29, +0.1413R, PF 1.2775; below minimum 30 trades.
- 1000PEPE: OOS n=20, +0.1503R, PF 1.2905; below minimum and all-period expectancy -0.0549R.
- The remaining core symbols did not qualify; per-symbol detail is in the walk-forward artifact.

Regime/entry:
- Best of 12 tested pairs: Ichimoku + ADX20/DI with breakout + volume; OOS n=922, expectancy -0.2782R, PF 0.4991. Correlation-capped OOS remains negative.
- No combination passed the acceptance gate.

Exits/costs:
- Baseline A0: OOS n=870, expectancy -0.3727R, PF 0.4839.
- Relative best factorial cell (0.8% min stop + no BE): OOS n=282, expectancy -0.0602R, PF 0.9043. Still below breakeven and not eligible for holdout selection.
- Other tested stop/exit variants also remained negative.

TradingView-inspired:
- Best relative variant was Bollinger squeeze release: OOS n=150, expectancy -0.2943R, PF 0.5092; correlation-capped expectancy -0.3466R / PF 0.4475.
- All tested variants remained negative.

**Decision:** OOS gate failed. Do not launch Holdout, do not promote STX/1000PEPE, and do not choose a new symbol subset by removing the weaker symbols after seeing these results. Preserve the 12-symbol cohort as the frozen retrospective record. A 10-symbol forward cohort, if adopted, must be frozen using only point-in-time turnover/spread/depth and category diversification; it cannot be retrospectively presented as an untouched test on this already-inspected period.

Added `reports/HOLDOUT_DEMO_PROTOCOL.md` with the eligibility gate, untouched-window rules, record template, live/backtest parity checklist, and Demo abort/hold/pass criteria. Holdout and Demo remain blocked until a candidate passes OOS.


## Loss attribution — Fixed 12-symbol cohort Run #1 (2026-12-07)

- Source: fixed-cohort workflow run [47819315084](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/47819315084), walk-forward artifact `16059341983`; report: [LOSS_ATTRIBUTION_FIXED_COHORT_RUN1.md](LOSS_ATTRIBUTION_FIXED_COHORT_RUN1.md).
- Profile A OOS: 409 trades; gross expectancy +0.0640R; average modeled cost 0.3676R; net expectancy -0.3036R; PF 0.5910; max drawdown 134.9641R.
- Direction split: LONG 85 trades, gross -0.1716R / net -0.6431R / PF 0.2842; SHORT 324 trades, gross +0.1258R / net -0.2145R / PF 0.6941. This is diagnostic only; do not disable a side based on this retrospective split.
- Exit attribution: 221/409 (54.0%) ended at SL; 95 BE_STOP; 38 TP1_STOP; 55 TP3. Profitable exit paths were positive after modeled costs, but SL frequency and loss magnitude dominated.
- Largest cost burdens in Profile A OOS were BTC (0.5787R average total cost) and BNB (0.6394R); funding contribution was much smaller than modeled fees/slippage. These are modeled costs, not exchange fill records.
- Regime and direction splits are not independent: this strategy requires BTC and symbol 1H trends to agree, and side follows the trend. The identical BULLISH/LONG and BEARISH/SHORT counts must not be double-counted as evidence.
- Historical Funding coverage was complete for all 12 symbols. Historical OI and historical spread/depth remain unavailable; no backfill or inference is permitted.
- MAE/MFE paths and counterfactual delayed/pullback fills are not present in the current export. The next controlled increment is to instrument MAE/MFE and compare baseline next-open, one-bar delayed, and conservative pullback-limit entries with explicit fill-rate accounting.
- Decision: no side, symbol, hour filter, or strategy is promoted. Holdout remains blocked and auto execution disabled.


### 4H structure + 15m Ichimoku/Fibonacci — Fixed Cohort Run #1 (2026-12-07)

- Workflow [47853340356](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/47853340356); detailed report [HTF4H_ICHIMOKU15M_COHORT1.md](HTF4H_ICHIMOKU15M_COHORT1.md).
- Frozen 15-symbol cohort: BTC, ETH, BNB, SOL, XRP, ADA, DOGE, AVAX, LINK, LTC, BCH, TRX, SUI, NEAR, APT. All 15 downloaded; XT fee metadata matched all 15 and historical funding coverage complete for all 15.
- 4H closed-candle regime uses Ichimoku cloud, Tenkan/Kijun, EMA20/50 and confirmed HH/HL or LH/LL pivots; 4H OB/swing levels define structural SL. Closed 15m Ichimoku and directional break confirm entry; Fib extensions 1.000/1.272/1.618 define TP ladder.
- 80 non-overlapping trades overall; Train n=37, -0.0722R / PF0.8007; OOS n=43, +0.3611R / PF2.0663; OOS portfolio/correlation-capped n=18, +0.2351R / PF1.7236. OOS remained positive at 1.5x and 2x modeled costs (+0.3292R and +0.2972R).
- OOS direction concentration: 39 SHORT (mean +0.4389R), only 4 LONG (mean -0.3971R). Training negative, capped sample below 30, OOS sample below preferred 100.
- **Decision:** promising exploratory candidate only; no live promotion, no side/symbol tuning, no Holdout/Demo. Complete paired entry timing and MAE/MFE attribution before any forward paper test. Retrospective split is not an untouched holdout.


### Fixed 15-symbol paired entry timing + MAE/MFE — Run #1 (2026-12-07)

- Workflow [47854564859](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/47854564859); detailed report [ENTRY_TIMING_FIXED15_RUN1.md](ENTRY_TIMING_FIXED15_RUN1.md).
- Frozen cohort: BTC, ETH, BNB, SOL, XRP, ADA, DOGE, AVAX, LINK, LTC, BCH, TRX, SUI, NEAR, APT. All 15 downloaded; XT fee metadata and historical funding complete for all 15.
- Paired OOS: next-open n=467, -0.3615R / PF0.5302; one-bar delayed n=445, -0.4953R / PF0.4928; 0.25ATR pullback-limit n=386, -0.3502R / PF0.6062. All remain negative after costs and portfolio caps.
- Limit accounting over 1,317 signals: 1,036 fills (78.66%), 168 unfilled, 113 ambiguous OHLC fill bars rejected, 0 invalid fills.
- Raw OOS excursion summary: next-open n=584, mean MFE +1.4716R / median +0.9953R, mean MAE -0.9442R / median -1.0323R. Net winners mean MFE +2.8151R / MAE -0.4789R; net losers mean MFE +0.5007R / MAE -1.2805R.
- **Decision:** delayed entry worsens expectancy; pullback-limit is marginally less negative but still fails. Do not adopt either. Continue separate 4H/15m structure strategy as research-only; no live promotion or Holdout/Demo.
