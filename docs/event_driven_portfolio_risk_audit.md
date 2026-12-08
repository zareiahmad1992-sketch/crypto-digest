# Event-driven portfolio risk audit (R-normalized core)

This module is a read-only aggregation layer. It does not fetch candles, infer
fills, modify strategy rules, size positions in USD, or submit orders.

## Input contract

`aggregate_portfolio_snapshots(rows)` accepts one row per
`(setup_id, timestamp_ms)`. Each row is a cumulative state for that
position at the timestamp, normally emitted after each 15m candle close and
at the terminal exit event.

Required fields:

- `timestamp_ms`: UTC epoch milliseconds.
- `setup_id`: stable identity for one simulated trade.
- `realized_r`: cumulative gross realized R from partial exits.
- `unrealized_r`: remaining open quantity marked to this snapshot.
- `fee_cost_r` and `slippage_cost_r`: cumulative positive debits.
- `funding_cost_r`: cumulative net cost; positive means paid,
  negative means received.
- `open_risk_r`: current positive risk to active stop in R units.
- `is_open`: whether the position remains open after this event.

Every value is cumulative for that setup, not an increment. Each timestamp row replaces the prior state for that setup; it must therefore carry forward cumulative costs and realized PnL, not just the latest interval's increment. A closed terminal
row must have zero `unrealized_r` and `open_risk_r`.
The latest state for each setup is carried forward when other positions emit
events, so overlapping trades are combined on one chronological portfolio
curve. Duplicate setup/timestamp pairs and invalid numeric states are rejected.

## Outputs and interpretation

The result includes portfolio equity, realized net R, unrealized R, open risk,
concurrent positions, peak open risk, and maximum floating drawdown. Each
position contributes its own initial-risk R unit. The aggregate is a portfolio
R-unit diagnostic; it is not a dollar equity curve and must not be converted
to account percentages without a separately approved sizing model.

This core does not calculate risk-of-ruin or assume the historical 1% sizing
intent means maximum account loss. It does not replace the candle-level replay
that must generate the per-position snapshots. Funding completeness and
snapshot provenance must be validated by the calling audit before aggregation.

## Frozen research boundaries

Use the existing fixed 15-symbol cohort, 292-day verified XT-funding window,
chronological 60/40 Train/OOS split, official 1.382/1.500/1.618 exits and
existing execution assumptions. Do not access Holdout, alter entry/SL/TP
logic, substitute another exchange's funding, or enable live execution.
