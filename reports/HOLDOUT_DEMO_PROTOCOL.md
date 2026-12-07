# Holdout, Live/Backtest Parity, and Demo Gate

**Status at 2026-12-07: HOLDOUT BLOCKED — current OOS research has not passed the acceptance gate.**
This document defines the next stages; it does not authorize a holdout run, Demo trading, or live orders.

## 1. Current evidence and gate

The fixed 12-contract cohort diagnostic (Run 1, workflow 47819315084) completed all four lanes. It is a retrospective diagnostic on a historical window already used by prior research, not an untouched holdout.

- Walk-forward Profile A: 409 OOS trades, net expectancy **-0.3036R**, PF **0.5910**.
- Walk-forward Profile A+: 201 OOS trades, net expectancy **-0.3129R**, PF **0.5786**.
- B-watch: 553 OOS trades, net expectancy **-0.2842R**, PF **0.6069**.
- No A or A+ symbol qualified.
- STX: 29 OOS trades, +0.1413R, PF 1.2775; below the 30-trade minimum.
- 1000PEPE: 20 OOS trades, +0.1503R, PF 1.2905; below minimum and full-period expectancy is negative (-0.0549R).
- Best regime/entry combination: Ichimoku + ADX20/DI with breakout + volume, 922 OOS trades, -0.2782R, PF 0.4991.
- Exit variants also remained negative. The relative best factorial cell (0.8% minimum stop + no BE) was not profitable; do not select it as a final policy merely because it was least bad.

**Decision:** do not open the holdout stage. First establish a new candidate that passes OOS with frozen settings and sufficient trades. Do not promote a symbol or strategy based on the STX/PEPE small samples.

## 2. Universe policy and selection-bias controls

The completed run used a frozen 12-symbol universe:
- Core: BTC, ETH, SOL, BNB, XRP, DOGE, ADA, AVAX, LINK, SUI.
- Exploratory watchlist: STX, 1000PEPE.

Do not remove DOGE or SUI, or substitute other symbols, based on the just-inspected OOS results. That would make the next retrospective comparison a post-result selection. Keep this 12-symbol cohort unchanged for the already-recorded experiment.

If a 10-symbol forward cohort is later adopted, freeze it using only information available at the freeze timestamp:
- 4 large/liquid contracts,
- 4 diversified mid-cap contracts,
- STX and 1000PEPE as separately tagged research watchlist members.

Before declaring the 10-symbol list liquidity-qualified, record a point-in-time XT snapshot for every contract: 24h turnover, bid/ask spread in bps, top-of-book and depth/slippage estimate, minimum order/lot constraints, and contract status. Historical OI, spread, and depth must not be backfilled from current snapshots. Once frozen, no substitutions are permitted during the validation window.

The live scanner remains on its existing dynamic 50-symbol universe. Research cohorts do not change live A/A+ gates, correlation threshold (0.82), SL/TP, position caps, or order mode.

## 3. Holdout protocol (only after OOS acceptance)

### Eligibility gate before opening holdout

- At least 30 valid OOS trades (preferably 100+ across the frozen portfolio).
- Net expectancy > 0 after XT taker fees, slippage, and historical funding.
- PF >= 1.20.
- Drawdown within a numeric limit written down before the run.
- No material collapse at 1.5x cost; also report 2.0x stress.
- Results not dependent on one symbol or one market regime.
- Frozen universe, entry, exit, BE policy, cost model, portfolio rules, code commit, and date boundaries.

If any condition fails, status remains **NOT_ELIGIBLE_FOR_HOLDOUT**. Do not run a holdout to find a better parameter. A zero-trade holdout is **INCONCLUSIVE**, never a pass.

### Untouched window

Use a prospective period beginning strictly after the freeze timestamp, or a point-in-time historical window proven not to have contributed to symbol selection, parameter selection, feature design, or prior reports. Because the currently inspected research used recent historical candles and today's symbol choice, an older period selected after the fact is not automatically independent. Prefer forward collection.

Record UTC start/end before the first candle is evaluated. Run once. Do not inspect intermediate results to change settings. If any strategy, symbol, or filter is changed after viewing the holdout, retire that holdout and define a new future window.

### Frozen configuration record

Record the exact values from the accepted commit, not approximate defaults:
- 1H BTC + symbol regime; 15m closed-candle setup and next-candle execution rule.
- Grade thresholds and available-confirmation ratio.
- ATR/stop floor, TP_R and TP fractions, exit policy and BE offset.
- Correlation threshold, maximum open positions, maximum full-risk positions, daily loss lock, cooldown, and maximum holding time.
- Fee schedule source, taker assumption, slippage, funding calculation, and cost multipliers.
- Data source versions and treatment of missing derivatives data.

Do not assume the live engine and backtest currently have parity; complete Section 4 first.

### Holdout report template

~~~markdown
## Holdout Validation — Run #<RUN_ID> (<YYYY-MM-DD>)

- Commit: <commit SHA>
- Artifact/report: <artifact ID or path>
- Status: UNTOUCHED_SINGLE_RUN | INCONCLUSIVE | INVALIDATED
- UTC window: <start> to <end>
- Frozen universe: <exact symbols>
- Frozen configuration: <exact config/version/hash>
- Selection freeze timestamp: <UTC>
- Prior-use audit: <evidence this window was not used in earlier research>

| Cost | Valid trades | Win rate | Net expectancy (R) | PF | Max DD (R) | Avg cost (R) |
|---|---:|---:|---:|---:|---:|---:|
| 1.0x | | | | | | |
| 1.5x | | | | | | |
| 2.0x | | | | | | |

- [ ] At least 30 valid trades (prefer 100+)
- [ ] Net expectancy > 0 at 1.0x
- [ ] PF >= 1.20
- [ ] Predeclared drawdown limit passed
- [ ] 1.5x cost stress remains acceptable
- [ ] No material single-symbol / regime concentration
- [ ] No data leakage or execution-model violations

Decision: ACCEPTED_FOR_DEMO | REJECTED | INCONCLUSIVE
Rationale: <factual explanation; no retuning on this window>
~~~

## 4. Backtest/live parity gate before Demo

The following must be compared on identical timestamps and symbols and recorded with tolerances:

- **Candle timing:** backtest trigger uses a closed 15m candle and enters next candle open. Live scan is periodic; verify actual Cron delay, signal age (live limit 12 minutes), missed signals, and chase filter (0.5 ATR). Compare intended next-open price with achievable live quote.
- **1H regime:** backtest resamples four 15m candles; live engine requests 1H candles directly. Compare trend_from_closed_1h outputs at hour boundaries and ensure only fully closed candles are used.
- **Stops/targets/BE:** compare stop price, TP levels/fractions, partial-exit sequence, BE activation and BE_OFFSET=0.0015. The exact exit policy used in the accepted backtest must match the live engine.
- **Costs:** match per-contract XT taker fees, entry/exit fee convention, slippage reserve, funding timestamps/rates, and conversion to R. Report fee/slippage/funding separately.
- **Market data and external filters:** CoinGlass, Tabdeal spread/depth, and News Guard are live enrichments. Historical OI and historical spread/depth are not available in the current backtest; never substitute present-day values into historical bars. Either disable these inputs for parity or validate and log their live effect separately.
- **Portfolio and risk:** match correlation calculation/lookback and 0.82 threshold, max 8 open positions, max 2 full-risk positions, 1% nominal risk, daily -3R lock, cooldowns, 48h max hold, cross-margin assumptions, and liquidation handling.
- **Order lifecycle:** before any order-enabled mode, prove exchange-side protective SL/TP, partial-fill handling, reconciliation, idempotency, restart recovery, reduce-only behavior, and kill switch. Current automatic execution remains disabled.

Demo entry is blocked until all material mismatches are resolved and regression tests pass.

## 5. Demo observation and exit criteria

Demo is allowed only after a successful untouched holdout and parity sign-off. Begin in observation or simulated execution; no real order placement.

Minimum observation: 30–50 closed simulated/live-observed trades or 4–6 weeks, whichever takes longer. Log signal timestamp, candle timestamp, decision timestamp, intended price, observed executable price, slippage, fees, funding, filter outcomes, and trade lifecycle.

| State | Trigger | Action |
|---|---|---|
| ABORT | Cumulative result below -8R; or after 30 trades expectancy below -0.05R; or critical candle/price/duplicate-alert/risk bug | Stop scenario, preserve logs, record incident, return to research |
| HOLD / REFINE | Expectancy between -0.05R and +0.05R, or PF 1.00–1.19, or material Cron/slippage drift | No order-mode promotion; investigate only on a new research window |
| DEMO PASSED | 30–50+ trades, expectancy > 0, PF >= 1.20, acceptable DD, consistency with holdout, zero critical data/risk/order-state bugs | Proceed only to order-infrastructure review; not automatic live trading approval |

A Demo pass is not permission for XT Auto. Live order execution remains disabled until the separate exchange-order lifecycle and operational risk review is signed off.
