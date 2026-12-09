# v5 Research Audit Contract

This contract is additive. It does not alter frozen v4 run 47907842149,
source commit 498ac840693eb047f636928df2b58139e53937ae, prior OOS results,
or any live/automated trading path.

## Experiment isolation
- Experiment 1 disables only 1H trendline validation. A valid directional
  1H support/resistance level remains mandatory. All other rules and
  Fibonacci Extension targets 1.382/1.500/1.618 remain frozen.
- Experiment 2 compares SR Stop and OB Stop. Each variant independently
  applies its stop-distance and net TP1 RR >= 1.1 at 1.5x cost gates.
  Common Set is the intersection of setup IDs accepted by both variants;
  Full Set reports all accepted trades separately for each variant.
- Experiment 3 adds historical funding diagnostics and synchronized
  portfolio mark-to-market risk/equity reporting. Incomplete funding remains
  explicitly flagged and uses configured reserve, never labeled complete.

## Stable identity and hashing
setup_id hashes only normalized symbol, side, 1H OB confirmation time,
15m BOS confirmation time, and entry time. Stop price, RR, fill result and
outcome are excluded. config_hash is SHA-256 over canonicalized effective
configuration, excluding runtime-only metadata.

## Portfolio accounting
RiskToStop is positive loss at active stop plus estimated exit cost.
UnrealizedPnL is marked from entry to Mark Price using the contract linear or
inverse PnL convention. Linear exposure is mark price × quantity × multiplier;
inverse exposure is contract face value × quantity (not mark-price notional).
Equity is emitted in USD only when initial capital and sizing/contract
parameters are explicit. Otherwise use R-based outputs.
Funding net cost is positive for payments and negative for receipts.
Drawdown is computed from chronological equity peaks.

If Mark Price is unavailable historically and OHLC is used, outputs must
carry bar_based_equity; OHLC does not reconstruct intrabar path.

## Artifact contract
- run_metadata.json: schema, experiment identity, source SHA, config hash,
  frozen universe, UTC period/split, funding coverage and safety status.
- trades.csv: setup identity, entry/exit, stop, targets, gross/net R, costs,
  funding status, MFE/MAE and stop variant.
- portfolio_risk_r.csv: R-based snapshots and floating risk.
- portfolio_equity_usd.csv: optional, only with fully specified USD sizing.
- stop_acceptance.csv: SR/OB acceptance and rejection reasons.
- common_set_comparison.json: exact intersection and SR-only/OB-only IDs.

Each experiment has a separate workflow run and artifact. Train/OOS remains
chronological 60/40, with no Holdout access. The executable V5 acceptance gate fails closed: every required cost scenario must independently have >=30 OOS trades, strictly positive net expectancy and PF >=1.20. Missing scenarios, invalid metrics, zero expectancy or any failed cost scenario block selection. Metadata defaults keep strategy_approved and selection_eligible false. No live execution or automation is enabled.

## V4 report adapter
The additive `v5_report_adapter.py` module accepts a completed V4 JSON report
and its matching trade rows; it does not fetch market data or rerun the strategy.
It derives the V5 stable setup identity from:
- `ob_available_ms`: the timestamp when the fully closed 1H displacement/BOS
  candle makes the order block knowable;
- `trigger_ms`: the close timestamp of the 15m BOS signal candle;
- `entry_ms`: the executable entry candle timestamp.

Delayed and OB-limit execution rows must preserve `ob_available_ms` in the
trade export so identity remains reconstructible for every entry model.

The OOS acceptance gate is evaluated independently at 1.0x and 1.5x costs.
Selection eligibility remains false unless that gate passes **and** historical
funding coverage is complete for every symbol in the frozen cohort. Even when
selection eligibility is true, strategy approval and live/automated execution
remain false until a separate explicit approval process.
