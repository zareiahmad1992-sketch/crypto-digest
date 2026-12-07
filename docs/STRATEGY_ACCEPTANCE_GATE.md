# Strategy Acceptance and Rejection Gate

This checklist is mandatory for every futures strategy or parameter family. A positive Train result, a single sweep winner, or a high win rate is never sufficient for promotion.

## 1. Research validity

- [ ] The run ID, commit SHA, exact data window, symbol universe, parameter set, fee schedule, funding source, and artifact IDs are recorded in `reports/BACKTEST_HISTORY.md`.
- [ ] Entries use only fully closed candles and information available at the decision timestamp. No look-ahead, future-filled values, or current derivatives values backfilled into old candles.
- [ ] Train and OOS are chronological and separate. Parameter selection is performed without looking at the final holdout.
- [ ] The tested universe and survivorship limitations are disclosed. XT's current listing cannot be represented as a historically complete universe.
- [ ] Missing OI, funding, spread, or depth is marked unavailable, never silently treated as a positive confirmation.

## 2. OOS acceptance gate — all required

- [ ] At least **30 valid OOS trades** after portfolio constraints; **100+ is preferred** for stronger confidence.
- [ ] Net OOS expectancy is strictly positive after taker/maker fees actually assumed, two-sided slippage, and historical funding where coverage is complete (otherwise the configured conservative reserve).
- [ ] OOS Profit Factor is **at least 1.20**.
- [ ] The result survives the configured directional correlation cap (**0.82**) and maximum concurrent full-risk position cap (**2**); raw OOS is diagnostic only.
- [ ] Max drawdown is reported and remains within a risk limit declared before the run. Do not invent or relax a drawdown limit after seeing results.
- [ ] The advantage is not isolated to one symbol, one side, one regime, or one short time window.
- [ ] Walk-forward windows show repeatability; report the number of windows, per-window expectancy/PF/trade count, and the fraction of windows that pass.

## 3. Untouched holdout gate

- [ ] After the candidate is frozen using Train/OOS, test it on a later chronological period that was not used for feature selection, parameter tuning, or sweep ranking.
- [ ] Holdout contains at least 30 valid portfolio-capped trades; prefer 100+ where data permits. If not, mark it inconclusive, not passed.
- [ ] Holdout net expectancy remains positive and PF remains at least 1.20. If sample size is too small, no promotion.
- [ ] Holdout drawdown, symbol concentration, long/short balance, and regime dependence remain acceptable against the predeclared risk limits.
- [ ] Any change made after inspecting holdout invalidates that holdout; a new later period is required.

## 4. Cost and execution stress

- [ ] Fee, slippage, and funding contributions are reported separately in R per trade and in aggregate.
- [ ] Test base costs and the configured 1.5x / 2.0x execution-cost stresses. Historical funding is not multiplied as if it were an execution fee.
- [ ] The candidate does not become severely negative under modest adverse cost changes or plausible maker non-fill/adverse-selection assumptions.
- [ ] Intrabar ambiguity is handled conservatively: an already-active SL takes priority over TP; a stop activated by a TP and touched in the same OHLC candle closes the remaining size conservatively.
- [ ] Maker/limit results include fill rate, missed-fill rate, and adverse-selection diagnostics before being compared with taker fills.

## 5. Immediate rejection conditions

Reject the candidate for deployment if any apply:

- [ ] OOS expectancy is zero or negative, or OOS PF is below 1.20.
- [ ] Fewer than 30 valid OOS trades, or an inconclusive holdout.
- [ ] Portfolio-capped OOS fails even if uncapped or Train results look good.
- [ ] It relies on missing historical derivatives/depth data, look-ahead, stale snapshots, or current data assigned to past timestamps.
- [ ] It needs weaker entry gates, removed cooldowns, more simultaneous risk, or increased account risk solely to improve sample count or headline metrics.
- [ ] It fails the untouched holdout or has unacceptable drawdown/concentration under predeclared limits.

## 6. Promotion is not live execution approval

Passing all research gates makes a **research candidate**, not an automatically tradable strategy. Before any live order permission:

- [ ] Run a forward paper/demo period with the frozen rules.
- [ ] Validate XT API permissions, order sizing, tick/step/min-notional filters, idempotency, partial fills, cancel/replace, and state reconciliation.
- [ ] Verify exchange-side protective SL/TP (reduce-only) placement and recovery after process/network failure.
- [ ] Verify liquidation/maintenance-margin risk using the actual account, open positions, and exchange tiers.
- [ ] Complete an emergency-stop procedure and explicit human approval.

Until all operational checks are signed off, live XT order execution remains disabled.

## 7. Current implementation caveats

- The 90-day exit-policy experiment currently uses a chronological 60/40 Train/OOS split; it does **not** create an untouched holdout. Holdout must be a later, separately reserved period after candidate freeze.
- The standard XT backtest includes 45/15-day walk-forward windows and portfolio correlation/position caps, but current-universe survivorship bias remains.
- Historical XT OI is unavailable in the collector; historical CoinGlass/Tabdeal snapshots are not yet joined to the candle backtest. Such fields must remain unavailable in historical scoring.
- See [Futures Architecture Status](FUTURES_ARCHITECTURE_STATUS.md) for completed components and outstanding work.
