# XT Loss Attribution — Fixed 12-Symbol Cohort, Run #1

Date: 2026-12-07 UTC  
Source: XT Fixed Cohort Validation run `47819315084`, walk-forward artifact `16059341983`  
Scope: 180-day retrospective window, frozen 12-symbol cohort, 60/40 chronological train/OOS split. Research only; no live orders.

## Executive finding

The Profile A OOS loss is caused by **both weak signal quality and excessive execution cost relative to initial risk**. The aggregate +0.0640R gross expectancy is reduced by 0.3676R average modeled costs to -0.3036R net expectancy (409 OOS trades; PF 0.5910). This is not just an exit-policy issue.

The strongest asymmetry is directional:

- LONG: 85 OOS trades, gross expectancy -0.1716R, net -0.6431R, PF 0.2842; average modeled costs 0.4716R.
- SHORT: 324 OOS trades, gross expectancy +0.1258R, net -0.2145R, PF 0.6941; average modeled costs 0.3403R.

Thus the current LONG stream is negative even before costs. SHORT has a small positive gross edge in this retrospective sample, but modeled costs more than consume it. This is a diagnostic finding, not permission to disable LONG or trade SHORT only.

## 1. Loss attribution — Profile A OOS

| Dimension | Group | N | Gross Exp. | Net Exp. | PF | Avg. total cost |
|---|---|---:|---:|---:|---:|---:|
| Direction | LONG | 85 | -0.1716R | -0.6431R | 0.2842 | 0.4716R |
| Direction | SHORT | 324 | +0.1258R | -0.2145R | 0.6941 | 0.3403R |
| 1H regime | BULLISH | 85 | -0.1716R | -0.6431R | 0.2842 | 0.4716R |
| 1H regime | BEARISH | 324 | +0.1258R | -0.2145R | 0.6941 | 0.3403R |

**Important dependency:** regime and side are not independent in this strategy because the candidate generator requires the symbol and BTC 1H trends to agree, and side follows that trend. The matching LONG/BULLISH and SHORT/BEARISH splits are therefore the same partition, not two independent confirmations.

### Exit outcomes

| Exit reason | N | Share of A OOS | Gross Exp. | Net Exp. | PF |
|---|---:|---:|---:|---:|---:|
| SL | 221 | 54.0% | -1.0002R | -1.3665R | 0.000 |
| BE_STOP | 95 | 23.2% | +0.7069R | +0.3269R | 20.50 |
| TP1_STOP | 38 | 9.3% | +1.5184R | +1.1323R | 999* |
| TP3 | 55 | 13.4% | +2.2250R | +1.8862R | 999* |

`999` is the report's cap for groups with no net losing trades, not a literal infinite or predictive PF. The majority of completed Profile A OOS trades end at the initial stop. Profitable exit paths are positive after modeled costs; the primary issue is the frequency and magnitude of SL outcomes, together with the cost burden on each trade.

## 2. Symbol-level signals

| Symbol | N | Gross Exp. | Net Exp. | PF | Avg. total cost |
|---|---:|---:|---:|---:|---:|
| BTC | 39 | -0.0590R | -0.6377R | 0.3336 | 0.5787R |
| BNB | 33 | +0.1741R | -0.4653R | 0.4549 | 0.6394R |
| DOGE | 41 | -0.1780R | -0.4997R | 0.4241 | 0.3218R |
| ETH | 38 | -0.0348R | -0.4186R | 0.5078 | 0.3838R |
| ADA | 43 | -0.1115R | -0.3961R | 0.5003 | 0.2846R |
| XRP | 46 | +0.0137R | -0.3787R | 0.5022 | 0.3924R |
| SUI | 31 | +0.0524R | -0.2385R | 0.6394 | 0.2909R |
| SOL | 37 | +0.2027R | -0.1388R | 0.7577 | 0.3415R |
| AVAX | 25 | +0.1573R | -0.1477R | 0.7866 | 0.3049R |
| LINK | 27 | +0.1737R | -0.1473R | 0.7661 | 0.3210R |
| STX | 29 | +0.3657R | +0.1413R | 1.2775 | 0.2244R |
| 1000PEPE | 20 | +0.3585R | +0.1503R | 1.2905 | 0.2082R |

BTC and BNB show especially large modeled costs per unit of initial risk. Several liquid majors also have negative gross expectancy, so reducing fees alone cannot repair the full system. STX and PEPE remain under-sampled and must not be promoted based on this same retrospective sample.

## 3. Time-of-day observations

Some UTC-hour buckets are notably negative (for example 00:00, 06:00 and 07:00), but most buckets have fewer than 30 trades and many comparisons were inspected. No hour filter is approved. Hour-of-day should be tested only as a pre-registered hypothesis on a later sample, not selected from this table.

## 4. Derivatives data and cost interpretation

- XT historical Funding coverage was complete for all 12 symbols in this run.
- Average funding contribution was small compared with fees and slippage in the main side groups.
- The modeled average total cost was 0.3676R per Profile A OOS trade. The side-level decomposition attributes most of this to taker fees and two-sided slippage reserve, not funding.
- Historical CoinGlass OI and XT historical order-book spread/depth are unavailable in this dataset. Current snapshots must not be backfilled into the past or treated as historical confirmation.
- Cost assumptions are estimates, not actual fill-level execution records. The next experiment must preserve per-component costs and include realistic maker/taker and slippage scenarios without assuming every entry can be passively filled.

## 5. What this run does not answer

The existing trade export does not record full per-trade MAE/MFE paths, time-to-MFE/MAE, or counterfactual fills after a one-candle delay / deeper pullback. Therefore this artifact cannot establish whether entries are late, whether a pullback improves fills, or whether price first moved favourably before stopping out. No claims on those questions are made here.

The derivatives analysis is also limited: Funding is present, but historical OI, spread and depth are not. Funding correlations alone cannot validate an independent derivatives edge.

## 6. Next controlled research stage

Do not change live rules from this report. The next code/research increment should:

1. Instrument each simulated trade with MAE_R, MFE_R, bars/time to first +0.5R, +1R and adverse -0.5R, plus the excursion path up to the actual exit. Preserve the existing SL-first OHLC convention.
2. Run a paired entry experiment on the same frozen candidate stream: baseline next-open, one-bar delayed entry, and a conservative trigger-close pullback limit with explicit unfilled-order accounting. Recompute stop/target distances and all fees/slippage/funding from the actual counterfactual fill. Do not count unfilled limits as wins or silently drop them from the fill-rate report.
3. Separate LONG and SHORT hypotheses, but treat them as exploratory until confirmed on a later chronological window. Do not simply disable the losing side based on this retrospective split.
4. Add funding-only conditional analysis where historical funding is available; mark OI/spread/depth as unavailable rather than imputed. A prospective snapshot collector can build future data for a later, separately frozen validation.
5. Freeze the experiment matrix before running it and report raw plus portfolio-capped OOS, fill rate, MAE/MFE, net expectancy, PF, drawdown, and 1.5x/2x cost stress.

## Decision

**Root-cause review is not complete.** The current evidence identifies two concrete failure modes: (a) LONG candidates are materially negative before costs, and (b) the modest SHORT gross edge is overwhelmed by estimated fees/slippage. The next priority is entry-path measurement and paired execution tests, not another indicator sweep.

No strategy or symbol is accepted. Holdout remains blocked; live automatic execution remains disabled.
