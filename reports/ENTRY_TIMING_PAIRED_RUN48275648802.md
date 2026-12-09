# Paired Entry-Timing Research — Run 48275648802

## Provenance and scope

- Workflow run: [48275648802](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48275648802)
- Artifact: [16270167278](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48275648802/artifacts/16270167278)
- Period: 180 days.
- Symbols downloaded: 15/15.
- This lane's frozen cohort was BTC, ETH, BNB, SOL, XRP, ADA, DOGE, AVAX, LINK, LTC, BCH, TRX, SUI, NEAR and APT. It differs from the 15-symbol cohort used by the 292-day SMC baseline; do not combine their performance statistics as one sample.
- Funding coverage: complete for all 15 symbols in this run.
- No Holdout or live-order path was used.

## OOS results

| Entry model | OOS n | Expectancy 1x | PF 1x | Expectancy 1.5x | Expectancy 2x |
|---|---:|---:|---:|---:|---:|
| Next candle open | 477 | -0.3631R | 0.5290 | -0.5545R | -0.7459R |
| One-bar delayed | 456 | -0.4991R | 0.4920 | -0.7968R | -1.0945R |
| Pullback limit 0.25 ATR | 394 | -0.3546R | 0.6022 | -0.5851R | -0.8155R |

Correlation/concurrency-capped 1x OOS metrics were also negative:
- Next open: 268 trades, -0.4158R expectancy, PF 0.4860.
- One-bar delayed: 263 trades, -0.6146R expectancy, PF 0.3984.
- Pullback limit: 217 trades, -0.4260R expectancy, PF 0.5359.

Limit execution diagnostics: 1,314 signals; 1,235 valid delayed candidates; 1,035 limit fills; 167 unfilled; 112 ambiguous; 0 invalid. Reported fill rate: 78.77%.

## Interpretation

1. Entry timing alone does not repair the negative edge. All three models are negative before the 1.5x and 2x stress tests.
2. Pullback limit is marginally less negative at 1x than next-open, but still fails decisively and has unfilled/ambiguous orders. It is not a selectable model.
3. One-bar delay is consistently worse.
4. The next research priority should remain signal/regime quality and stop/target path integrity, not further fill-model micro-tuning.
5. Keep the cohort distinction explicit. These results are a separate diagnostic lane, not a replacement for the fixed 15-symbol, 292-day baseline.

## Acceptance and safety

No entry model meets positive OOS expectancy and PF >= 1.20. No strategy approval, Holdout access, live trading, or automation is warranted from this experiment.
