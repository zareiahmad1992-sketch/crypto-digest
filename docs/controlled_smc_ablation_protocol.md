# Controlled SMC ablation protocol

## Frozen baseline

Run #60 (48153261291, commit d873b16c3a6fe213225af5d3ad317bcc4d05b33e) is the reference:
- 292 days, 2026-02-20 00:00 UTC through 2026-12-09 00:00 UTC (exclusive).
- Fixed 15-symbol XT USDT-M cohort.
- 60/40 chronological Train/OOS split; Holdout untouched.
- Historical XT funding coverage complete for all 15 symbols.
- Official Fibonacci extensions 1.382 / 1.500 / 1.618, allocation 50/25/25.
- Entry, 15m Ichimoku, BOS, volume, OB lifecycle, execution and cost assumptions remain frozen.

Baseline outcome: four simulated A-next-open setups in the full period, two OOS trades; OOS expectancy -0.6673R at 1x and -0.7536R at 1.5x. The minimum 30 OOS trades is not met, so no symbol/version is approved.

## Factorial ablation matrix

The baseline already represents trendline_filter_enabled=true, stop_mode=sr. The matrix workflow runs the other three cells concurrently:

| Variant | 1H trendline gate | Stop |
|---|---:|---|
| trendline_off_sr_stop | Off | OB + confirmed S/R |
| trendline_on_ob_stop | On | OB only |
| trendline_off_ob_stop | Off | OB only |

Only the named factors vary. All other conditions, symbols, dates, split, Fibonacci targets, exits, costs, funding source and portfolio rules remain identical. The S/R stop remains the baseline formula; OB-only uses the OB distal edge plus the same 0.25 ATR(1H) buffer.

The trendline-off/SR-stop cell isolates the effect of removing only the trendline requirement. The trendline-on/OB-stop cell isolates stop placement. The combined cell measures interaction and is not used to attribute either individual effect.

## Acceptance and reporting

- Report candidate funnel and rejection counts, fills, trade counts, Train/OOS, MAE/MFE, Funding source/coverage, 1x and 1.5x costs, drawdown and overlap.
- Require at least 30 OOS trades before any selection; then positive OOS expectancy and PF >= 1.20 at both costs.
- No post-hoc target tuning, symbol substitution, Holdout access, or live execution.
- Snapshot each simulated trade's in-memory 15m candles and derived 1H candles with hashes and zero post-run network requests.

## Separate portfolio-risk audit

Do not infer account-risk sizing from leverage or margin. The user's historical 1% sizing intent has not been defined as maximum account loss versus margin allocation. Until clarified, report R-based realized and excursion risk, and keep any dollar/equity scenarios explicitly hypothetical rather than embedding a sizing assumption.
