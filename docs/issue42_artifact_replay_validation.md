# Issue #42 — artifact-driven OOS portfolio-risk replay

The reusable replay adapter is `portfolio_risk_replay.py`. It consumes one
immutable SMC research/ablation artifact ZIP and the raw XT funding-probe ZIP.
It selects the report's OOS `A_next_open` portfolio trades, validates the
15m snapshot SHA-256 and contiguous candle sequence, and replays the same
stop-first / sequential partial-target / break-even logic used by
`strategy_experiments.simulate_custom`.

Funding settlements are processed before the corresponding 15m candle's
stop/target checks and use that candle's open price, matching the original
simulator. Full round-trip fee and slippage costs are debited at entry, matching
the conservative convention in the earlier floating-equity audit. Every
selected trade must reconcile exactly to its CSV `r_gross`,
`funding_cost_r`, `fee_cost_r`, and `slippage_cost_r`; otherwise the replay
fails closed.

## Reproduce

```bash
python portfolio_risk_replay.py \
  --run-artifact run60-or-ablation.zip \
  --funding-artifact xt-funding-probe-3.zip \
  --cost-scenario 1.0x \
  --out reports/issue42-risk-1x.json
```

Repeat with `--cost-scenario 1.5x`. The input archives are the original
GitHub Actions artifacts; their IDs, SHA-256 hashes, and replay metrics are
recorded in `reports/issue42_artifact_replay_validation.json`.

## Verified results

| Variant | OOS trades | Max concurrent | Peak open risk | Floating DD 1x | Floating DD 1.5x |
|---|---:|---:|---:|---:|---:|
| Trendline ON + S/R | 2 | 1 | 1R | 2.1031R | 2.1031R |
| Trendline ON + OB stop | 2 | 1 | 1R | 2.1031R | 2.1031R |
| Trendline OFF + OB stop | 5 | 2 | 2R | 5.8766R | 6.0050R |
| Trendline OFF + S/R | 5 | 2 | 2R | 5.8611R | 5.9895R |

All 28 trade/scenario replays (four artifacts x the 1x and 1.5x cost scenarios)
matched the source trade CSV's terminal gross R and fee, slippage and funding
costs with zero absolute difference at recorded precision. Results reproduce
the initial floating-DD audit to rounding precision.

## Interpretation and boundaries

- The equity curve is **bar-based**: marks are at 15m candle closes, with
  funding settlement events separately timestamped and marked at the
  settlement candle open. OHLC data cannot reveal the true intrabar
  mark-price path.
- R is normalized to each position's initial stop risk. It is not dollar
  equity, and does not imply that the historical 1% sizing intent means
  maximum account loss.
- This completes the reproducible OOS trade-to-portfolio replay for the four
  existing artifacts. Risk-of-ruin, wider sizing/correlation stress tests,
  and intrabar/mark-price sensitivity remain separate open work.
- No entry, stop, target, strategy parameter, Holdout, alert, or live execution
  behavior was changed. No variant meets the existing minimum OOS sample
  acceptance threshold.
