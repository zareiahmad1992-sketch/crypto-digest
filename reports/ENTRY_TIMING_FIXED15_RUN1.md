# Fixed 15-symbol Entry Timing + MAE/MFE — Run #1

Date: 2026-12-07  
Workflow: [47854564859](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/47854564859)  
Artifact: `16074198373`

## Cohort and data
Frozen cohort: BTC, ETH, BNB, SOL, XRP, ADA, DOGE, AVAX, LINK, LTC, BCH, TRX, SUI, NEAR, APT. All 15 downloaded. XT fee metadata matched 15/15; historical funding coverage complete 15/15. 180-day retrospective period; A-profile candidate stream; same original SL/TP levels across entry variants.

## Paired entry results
| Entry method | OOS trades | Expectancy | PF | Gross expectancy | Average modeled cost |
|---|---:|---:|---:|---:|---:|
| Next 15m open | 467 | -0.3615R | 0.5302 | +0.0191R | 0.3805R |
| One full 15m bar delayed | 445 | -0.4953R | 0.4928 | +0.0849R | 0.5802R |
| Pullback limit 0.25 ATR | 386 | -0.3502R | 0.6062 | +0.1035R | 0.4537R |

Portfolio/correlation-capped OOS:
- Next-open: n=260, -0.4139R / PF 0.4861.
- One-bar delayed: n=255, -0.6137R / PF 0.3926.
- Pullback limit: n=210, -0.4314R / PF 0.5329.

Limit accounting over 1,317 A-profile signals: 1,036 fills (78.66%), 168 unfilled, 113 ambiguous OHLC touch bars rejected, zero invalid fills. The fill rate is measured against all signals, not only the subset eligible for delayed entry.

Cost stress remains negative. Next-open OOS: -0.3615R at 1x, -0.5527R at 1.5x, -0.7440R at 2x. Pullback limit: -0.3502R, -0.5786R, -0.8070R respectively.

## MAE/MFE — raw OOS candidate excursions
These excursion summaries use raw completed OOS trade candidates, before per-symbol non-overlap and portfolio caps; they are not the same denominator as the paired result table above.

| Entry method | Raw OOS n | Mean MFE | Median MFE | Mean MAE | Median MAE |
|---|---:|---:|---:|---:|---:|
| Next-open | 584 | +1.4716R | +0.9953R | -0.9442R | -1.0323R |
| One-bar delayed | 546 | +1.7160R | +0.8651R | -1.1218R | -1.0372R |
| Pullback limit | 472 | +1.8067R | +1.1338R | -1.0189R | -1.0685R |

For next-open candidates, net winners had mean MFE +2.8151R and mean MAE -0.4789R; net losers had mean MFE +0.5007R and mean MAE -1.2805R. This indicates losing trades generally failed to develop enough favorable excursion before adverse movement; delayed entry increased average costs and adverse excursion rather than solving it.

## Decision
- One-bar delayed entry is worse than next-open.
- Pullback limit is only marginally less negative than next-open, and remains unprofitable after modeled costs; its 78.66% fill rate does not rescue expectancy.
- Do not adopt either entry modification; keep the baseline only as a research comparator.
- No strategy promotion, no side/symbol filters, no Holdout/Demo, no live execution.
- Continue with the separate 4H structure + 15m Ichimoku/Fibonacci candidate. Its initial 15-symbol OOS was positive but training negative and portfolio-capped n=18; treat as promising but unconfirmed.
