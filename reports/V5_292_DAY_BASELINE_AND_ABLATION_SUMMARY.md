# V5 292-Day Baseline and SMC Ablation Matrix

## Scope and provenance

- Period: 2026-02-20 00:00 UTC through 2026-12-09 00:00 UTC (292 days).
- Frozen universe: 15 XT USDT-M symbols; no post-result substitutions.
- Chronological split: 60% Train / 40% OOS; split timestamp 2026-08-14 04:48 UTC.
- Holdout: not accessed.
- Funding: complete historical XT funding coverage for all 15 symbols in this selected window.
- Market-price limitation: this remains a traded-OHLC research test, not a historical XT Mark Price or tick-order certification.

## Acceptance criteria

Each cost scenario must independently satisfy all of:
- At least 30 OOS trades.
- Strictly positive net expectancy in R.
- Profit factor at least 1.20.

The gate is evaluated at both 1.0x and 1.5x modeled costs. Passing the gate would still not approve the strategy or enable live execution.

## Results

| 1H trendline filter | Structural stop | OOS trades (1.0x / 1.5x) | Expectancy (1.0x) | Expectancy (1.5x) | PF (both costs) | V5 gate |
|---|---|---:|---:|---:|---:|---|
| On | S/R | 2 / 2 | -0.6673R | -0.7536R | 0.00 / 0.00 | FAIL |
| Off | S/R | 5 / 5 | -0.9558R | -1.0347R | 0.00 / 0.00 | FAIL |
| On | OB-only | 2 / 2 | -0.6673R | -0.7536R | 0.00 / 0.00 | FAIL |
| Off | OB-only | 5 / 5 | -0.9569R | -1.0365R | 0.00 / 0.00 | FAIL |

The trendline-off variants add three OOS trades, but the additional trades are net losers and reduce expectancy. Changing from the S/R stop to the OB-only stop does not rescue the trendline-on sample and has only a negligible, slightly adverse effect in the trendline-off sample.

The OOS samples (2–5 trades) are too small to establish robust superiority between variants. None meets the minimum trade count, expectancy, or PF requirements.

## V5 artifacts and CI evidence

### Baseline — trendline on, S/R stop
- Workflow run: [Run #69](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48267407753)
- V5 artifact: [16265248566](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48267407753/artifacts/16265248566)
- 22 trade rows normalized; every row has a stable V5 setup ID.
- Funding coverage: 15/15 complete.
- Acceptance gate: FAIL; `selection_eligible=false`.

### Ablation matrix — three independent variants
- Workflow run: [Run #11](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48268048462)
- Trendline off / S/R: [artifact 16266280989](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48268048462/artifacts/16266280989)
- Trendline on / OB-only: [artifact 16265757478](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48268048462/artifacts/16265757478)
- Trendline off / OB-only: [artifact 16267155405](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48268048462/artifacts/16267155405)
- All three backtests, V5 conversions, and artifact uploads completed successfully.
- All three V5 artifacts report 15/15 funding coverage and fail the OOS acceptance gate.

## Safety and limitations

- Strategy approval remains false.
- Live trading and automation remain disabled.
- No Holdout data was read.
- Incomplete historical Mark Price and intrabar tick-order evidence are not inferred from OHLC.
- This report is an audit summary of the fixed 292-day retrospective sample, not a forward-performance claim.
