# 1H OB + 15m Ichimoku/BOS + Fibonacci Backtest — Run 28

- Workflow: [Run 28](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/47894958497)
- Commit: `3d1a33e29da99bfa32345a9dd3864e7861344e0a`
- Period: 360 days; chronological 60% Train / 40% OOS
- Frozen cohort: 15 symbols; all 15 downloaded with sufficient history
- Holdout: not accessed
- Execution: research simulation only; no live orders

## Decision

**FAIL — do not promote, do not start Holdout, and do not enable live/automatic trading.**

The fixed rules generated only 17 trades across the full 360-day sample, including 6 OOS trades. All 6 OOS trades were net losers under both cost scenarios. The OOS sample is also far below the minimum 30 trades required for any symbol or portfolio to qualify.

## Portfolio results

| Metric | 1.0x costs | 1.5x costs |
|---|---:|---:|
| All trades | 17 | 17 |
| Train trades | 11 | 11 |
| Train expectancy | +0.2953R | +0.2275R |
| Train PF | 1.4743 | 1.3441 |
| OOS uncapped trades | 6 | 6 |
| OOS correlation-capped trades | 6 | 6 |
| OOS win rate | 0.00% | 0.00% |
| OOS expectancy | -1.0111R | -1.1009R |
| OOS PF | 0.0000 | 0.0000 |
| OOS total R | -6.0669R | -6.6054R |
| OOS max drawdown | 6.0669R | 6.6054R |
| OOS average modeled cost | 0.1795R | 0.2693R |

The 1.5x cost case uses the same entry stream as 1.0x. The entry RR gate was conservatively evaluated at 1.5x costs.

## Signal funnel

| Stage | Count |
|---|---:|
| Closed 1H regime / valid OB states | 303,527 |
| Prior 15m OB touch | 34 |
| 15m Ichimoku + BOS + volume confirmation | 34 |
| Stop distance 0.8%–3.5% | 25 |
| Net TP1 RR gate at 1.5x costs | 17 |
| Executed simulated candidates | 17 |

No simulated candidate was rejected by the execution simulator. The 15-symbol cohort had no missing/insufficient-history symbols. XT fee metadata matched all 15 symbols.

## OOS trade outcomes

At 1.0x costs:
- 1000PEPE SHORT: SL, -1.1186R
- LTC SHORT: SL, -1.1853R
- XRP SHORT: TIME_EXIT, -0.2680R
- XRP LONG: SL, -1.1494R
- LINK LONG: SL, -1.2371R
- NEAR SHORT: SL, -1.1083R

At 1.5x costs, the same six entries were used and each loss was larger after repricing costs.

## Symbol gate

All 15 symbols failed the predefined pass criteria. No symbol had 30 or more correlation-capped OOS trades with positive expectancy and PF >= 1.20 in both cost scenarios. No post-hoc symbol filtering is permitted.

## Data and measurement limitations

1. Historical funding coverage was not proven complete for any of the 15 symbols. The simulation therefore used the configured funding reserve for every trade; results are not based on complete historical funding records.
2. Historical spread/depth and queue position are unavailable; slippage remains modeled rather than observed.
3. The MAE/MFE excursion calculation in this run is directionally incorrect for SHORT trades (it applies LONG high/low formulas to shorts). **Do not use the reported MAE/MFE summary for conclusions.** Correct the directional formulas and rerun before using excursion analysis.
4. OBs are deterministic OHLC proxies, not observed institutional resting orders.
5. Current XT listing universe may contain survivorship bias.
6. This 360-day retrospective OOS is not a future untouched holdout.

## Next research action

Do not tune against this OOS or select symbols based on these outcomes. First fix and unit-test directional MAE/MFE (LONG: MFE from high and MAE from low; SHORT: MFE from low and MAE from high), and investigate why the strict OB-touch/15m-confirmation/RR funnel yields only 17 trades. Any revised rule set must be versioned and evaluated on a newly frozen future forward sample; this OOS must remain a recorded failed evaluation.
