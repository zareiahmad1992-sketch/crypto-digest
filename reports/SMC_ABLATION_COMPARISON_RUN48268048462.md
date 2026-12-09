# SMC 292-Day Ablation Comparison — Run 48268048462

## Provenance and scope

- Source workflow run: [48268048462](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48268048462)
- Source code commit recorded in V5 artifacts: `e3cf8e336a10d7dc57c8f25f4c4f530f397e89e3`
- Study window: fixed 292 days, ending 2026-12-09 00:00 UTC.
- Frozen universe: same 15 symbols in all variants.
- Chronological split: 60% Train / 40% OOS.
- Funding coverage: 15/15 symbols reported complete for this run.
- Holdout accessed: false.
- Execution/live trading: disabled.
- All results are R-normalized; no account equity or leverage is assumed.

## Main OOS comparison

The V5 acceptance gate uses the report's `oos_corr_capped` metrics. Each cost scenario must independently have at least 30 OOS trades, positive expectancy, and PF >= 1.20.

| Variant | OOS n | Expectancy 1x | PF 1x | Expectancy 1.5x | PF 1.5x | OOS Max DD 1x | Gate |
|---|---:|---:|---:|---:|---:|---:|---|
| Trendline ON + OB stop | 2 | -0.6673R | 0.00 | -0.7536R | 0.00 | 1.3347R | FAIL |
| Trendline OFF + S/R stop | 5 | -0.9558R | 0.00 | -1.0347R | 0.00 | 4.7790R | FAIL |
| Trendline OFF + OB stop | 5 | -0.9569R | 0.00 | -1.0365R | 0.00 | 4.7847R | FAIL |

The OFF variants produce more OOS trades, but the extra frequency did not improve OOS quality. OB-only versus S/R stop changed results only marginally; it did not change the rejection.

## Signal funnel

| Stage | Trendline ON | Trendline OFF |
|---|---:|---:|
| Closed 1H regime / valid 1H OB | 247,540 | 247,540 |
| Trendline/SR pass counter | 115,672 | 247,540 (gate disabled) |
| Prior 15m OB touch | 8 | 19 |
| 15m Ichimoku pass | 10,132 | 20,165 |
| 15m volume pass | 3,277 | 6,267 |
| 15m BOS pass | 531 | 1,021 |
| Combined Ichimoku + BOS + volume | 8 | 19 |
| Entry distance pass | 8 | 19 |
| Stop distance pass (OB stop) | 5 | 14 |
| Fib RR gate pass (OB stop) | 4 | 10 |

The strict combined setup funnel is a major source of low trade count. Disabling the trendline gate more than doubles qualifying pre-simulation candidates (4 to 10), but did not improve OOS expectancy. The funnel counters are stage diagnostics, not independent trade counts.

## OOS trade forensics

The five OOS trades in each Trendline-OFF variant were all net losers at 1x costs: four LONG stop-outs (XRP, LINK, and two DOT setups) and one XRP SHORT time exit. The Trendline-ON variant contains two OOS trades (XRP SHORT time exit and XRP LONG stop-out), both net losers.

Observed path diagnostics:
- The XRP SHORT time exit reached MFE about 1.23R but did not touch TP1; gross result was approximately flat and costs made it negative.
- One XRP LONG stop-out reached MFE about 2.13R before its eventual stop. This suggests the current target/exit path deserves a separate path-order and target-reachability audit; it does not prove a better live exit can be obtained.
- LINK and one DOT LONG stop-outs had MFE below 0.7R, indicating weak follow-through on those setups.
- No same-bar TP/SL ambiguity was recorded in these five OOS paths.

## Entry-model diagnostics

All three entry models were replayed on the same accepted setup stream. Delaying one bar or using the OB-limit model did not rescue OOS results.

| Variant | Entry model | OOS n | Expectancy 1x | Expectancy 1.5x | 1x PF |
|---|---|---:|---:|---:|---:|
| Trendline ON + OB | A — next open | 2 | -0.6673R | -0.7536R | 0.00 |
| Trendline ON + OB | B — delay 1 bar | 2 | -0.6977R | -0.7881R | 0.00 |
| Trendline ON + OB | C — OB limit | 2 | -0.6567R | -0.7485R | 0.00 |
| Trendline OFF + S/R | A — next open | 5 | -0.9558R | -1.0347R | 0.00 |
| Trendline OFF + S/R | B — delay 1 bar | 5 | -0.9572R | -1.0325R | 0.00 |
| Trendline OFF + S/R | C — OB limit | 5 | -0.9534R | -1.0354R | 0.00 |
| Trendline OFF + OB | A — next open | 5 | -0.9569R | -1.0365R | 0.00 |
| Trendline OFF + OB | B — delay 1 bar | 5 | -0.9579R | -1.0334R | 0.00 |
| Trendline OFF + OB | C — OB limit | 5 | -0.9545R | -1.0372R | 0.00 |

The differences are small and do not change the conclusion. Do not spend the next iteration tuning fill model: the loss is already present at gross level (OOS gross expectancy approximately -0.49R for Trendline ON and -0.80R for Trendline OFF). The next useful work is signal/regime quality and the path audit for the XRP LONG that reached >2R MFE before its stop.

## Exit-policy diagnostics (not selected or approved)

The reports also include diagnostic-only fixed-R exits. They are not the strategy acceptance result and must not be promoted based on this small sample.

| Variant | Fixed targets | 1x OOS expectancy / PF | 1.5x OOS expectancy / PF |
|---|---|---:|---:|
| Trendline ON + OB | 1.0 / 1.5 / 2.0R | +0.8163R / 999* | +0.7557R / 999* |
| Trendline ON + OB | 1.5 / 2.0 / 2.5R | +0.4729R / 5.4416 | +0.3942R / 3.4294 |
| Trendline OFF + S/R | 1.0 / 1.5 / 2.0R | +0.0283R / 1.0618 | -0.0325R / 0.9331 |
| Trendline OFF + S/R | 1.5 / 2.0 / 2.5R | -0.1289R / 0.7424 | -0.1944R / 0.6476 |
| Trendline OFF + OB | 1.0 / 1.5 / 2.0R | +0.0272R / 1.0592 | -0.0343R / 0.9298 |
| Trendline OFF + OB | 1.5 / 2.0 / 2.5R | -0.1301R / 0.7406 | -0.1961R / 0.6455 |

`999` is the report's no-loss PF sentinel for a tiny sample, not a statistically meaningful infinite edge. All these OOS samples contain only two or five trades. The apparently positive ON + OB fixed-R outcomes are therefore hypotheses for a later, pre-registered validation, not evidence to approve or select that exit.

## Conclusions and next experiments

1. Do not select a stop mode from this run: OB-only and S/R are practically indistinguishable on OOS.
2. Do not select the Trendline-OFF variant: more candidates did not translate to better OOS results.
3. Next research should focus on entry quality and post-entry path: (a) audit the XRP LONG MFE-before-stop sequence and executable target/stop timing, (b) diagnose weak follow-through for LINK/DOT LONGs, and (c) pre-register a separate exit-policy validation without touching Holdout.
4. Expand evidence with a later chronological period only when complete XT data can be obtained; do not fabricate the missing pre-2026-02-20 XT funding history or substitute another exchange.
5. Keep the V5 gate unchanged. No strategy approval, Holdout access, live trading, or automation.

## Source artifacts

- Trendline ON + OB: artifact [16265757478](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48268048462/artifacts/16265757478)
- Trendline OFF + S/R: artifact [16266280989](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48268048462/artifacts/16266280989)
- Trendline OFF + OB: artifact [16267155405](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48268048462/artifacts/16267155405)
