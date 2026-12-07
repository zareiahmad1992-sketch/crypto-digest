# Crypto Digest Futures Architecture — Status

Status reviewed against the repository on 2026-12-07. This describes code present in the repository, not an assumption that every component is production-ready.

## 1. Intended architecture

1. **Market universe and scheduler:** discover liquid XT USDT-M perpetuals, scan on a five-minute cadence, and keep BTC as the market-regime reference.
2. **Regime gate:** use closed 1H candles to determine BTC and each symbol's trend; only accept a symbol whose 1H direction agrees with BTC.
3. **Entry engine:** evaluate closed 15m candles for trend continuation, EMA structure, RSI, relative volume, candle close location, ATR, extension/chase, and stop geometry. Do not enter on an unfinished candle.
4. **Independent confluence:** use price-derived checks (MACD, Ichimoku, volume/RSI/close location) plus independent derivatives/liquidity evidence (OI, funding, spread, depth) from CoinGlass/XT/Tabdeal when timestamp-valid.
5. **Ranking and alert selection:** rank fresh eligible candidates, send only the strongest candidate per scan, and retain a Plan B without promoting it if stale or chased. A/A+ should express evidence quality, not merely a larger count of correlated price indicators.
6. **Risk and lifecycle:** size from the stop distance plus fees/slippage/funding; enforce daily loss lock, cooldowns, correlation/position caps, max holding time, and staged TP/SL management.
7. **Execution boundary:** manual / semi-auto review / auto are separate modes. Research and alerting must not imply that live order execution is approved.
8. **Research loop:** backtest the same entry/exit assumptions, keep a registry of runs, apply OOS and walk-forward gates, then freeze a candidate for later untouched holdout and forward paper validation.

## 2. What is implemented

### Scanner, regime and entry

- `futures_alerts.py` discovers active XT USDT-M contracts by 24h turnover (up to 50 by default), with a fallback universe.
- Five-minute workflow scheduling is configured; signal decisions use closed 1H and 15m candles.
- BTC 1H trend and symbol 1H trend are both checked; trend is EMA20/EMA50 based.
- 15m gates include EMA20/EMA50 direction, RSI bands, relative volume (1.2x), close-location threshold, ATR, extension, freshness, chase prevention, and structural stop-distance checks.
- A high-impact USD news guard fails closed when its calendar is unavailable or malformed.
- Scanner state includes cooldowns, daily loss lock, signal archive, open-position tracking, and Telegram outbox/retry handling.

### Ranking, portfolio and risk controls

- Nine confirmation slots are defined: five price/technical checks and four optional external checks (OI, funding, spread, depth).
- Signal ranking and A/A+/B/C grades exist. Only A/A+ are eligible for the high-quality path; B-watch is not a live walk-forward choice.
- The scanner selects at most one new candidate per run, tracks up to eight open positions, and caps full-risk positions at two.
- Current code sets nominal risk to 1% equity, Cross margin mode, margin utilization cap 50%, default target leverage 10x and a hard calculation cap of 20x. This is not the older aspirational 100x setting; do not raise leverage as a backtest optimization.
- Daily loss lock is -3R; cooldown after SL is 180 minutes and after other exits 60 minutes; max holding time is 48 hours.
- Current TP ladder is 1.2R / 2.5R / 4R with 50% / 25% / 25% allocation and a configured BE offset.

### Data sources and collection

- Live alert enrichment can call CoinGlass for aggregated futures/OI/funding fields and Tabdeal public order books for spread/depth.
- `derivatives_snapshots.py` collects timestamped XT funding and order-book snapshots for up to 50 symbols; an hourly GitHub Actions workflow persists JSONL snapshots.
- The snapshot collector explicitly marks XT OI unavailable because the documented endpoint requires signed validation headers. It does not invent OI.
- A separate funding-rate pulse alert module exists.

### Backtesting and research

- `backtest_xt.py` uses XT 15m candles and derived 1H regime, fee schedule, funding-history pagination/coverage diagnostics, cost attribution, train/OOS profiles, 45/15-day walk-forward windows, directional correlation cap 0.82, and maximum two simultaneous full-risk positions.
- `strategy_experiments.py` is a research-only exits/costs simulator. The new factorial experiment holds the 1.2/2.5/4R (50/25/25) ladder constant and tests the 2x3 cross of MIN_STOP_PCT OFF/0.8% and BE policy be_after_tp1 / be_after_tp2 / no_be. Execution cost stress uses 1x/1.5x/2x.
- The new `be_after_tp2` policy is only meaningful with a three-target ladder, because a two-target 1.5R/3R ladder has no runner remaining after TP2. In this implementation the remaining size's stop moves to TP1 after TP2.
- Regression tests now cover BE-after-TP1, BE-after-TP2, no-BE full-stop behavior, TP1-lock stop, and conservative same-candle handling.

## 3. Important gaps and known mismatches

1. **A+ can still be awarded without independent external data.** The confirmation threshold is normalized to the number of available fields. Five available price-derived checks can reach a 5/5 ratio and the current confluence score can reach the A+ threshold. This is the known correlated-confirmation weakness; A+ should require at least one or more timestamp-valid independent derivatives/liquidity confirmations.
2. **Historical derivatives data is incomplete.** XT OI is not collected; the hourly snapshot collector gets funding and depth only. Historical CoinGlass/Tabdeal snapshots are not yet joined to the candle backtest. Current/live observations must never be assigned to historical candles.
3. **Collector data is not yet a full historical feature pipeline.** JSONL snapshots are persisted, but schema validation, stale/missing handling across providers, symbol normalization, timestamp joins, and reproducible snapshot-to-candle backtest replay still need a dedicated pipeline.
4. **No untouched holdout is yet produced by the 90-day exit experiment.** It currently splits 60% Train / 40% OOS. The separate holdout must be a later period not used in sweep selection; after viewing it, tuning invalidates it.
5. **Current-universe survivorship bias remains.** XT historical candles are reconstructed from currently listed contracts; delisted historical symbols may be absent.
6. **Risk sizing is not a liquidation model.** Cross-margin liquidation, maintenance tiers, funding debit timing, and total account exposure cannot be proven from candle-only tests.
7. **Execution is deliberately blocked.** `xt_auto_trader.py` returns DISABLED when credentials exist; leverage changes are blocked. `xt_executor.py` is a manual-review helper, not an automated order lifecycle. Exchange-side protective orders, partial-fill reconciliation, idempotency, recovery and emergency close remain unimplemented/unchecked.
8. **Entry/backtest parity still needs a formal shared-function audit.** The live scanner and research simulator share some modules and assumptions but are not yet a single fully shared signal-to-fill engine. Any divergence must be tested before interpreting the results as live expectancy.

## 4. Next work in priority order

1. Finish the isolated BE-policy / minimum-stop factorial run and record raw plus correlation-capped OOS metrics.
2. Fix A+ semantics so technical-only evidence cannot receive A+; keep unavailable independent evidence as unavailable, not as a pass.
3. Build the timestamped snapshot-to-candle feature join and replay pipeline; first include funding and depth, then OI only when a validated source is available.
4. Reserve a future untouched holdout period and wire the formal acceptance checklist into the report generator.
5. Complete a parity audit between live entry logic and backtest assumptions.
6. Only after a frozen candidate passes OOS, walk-forward, holdout and forward demo, consider the separate execution-readiness work. Auto execution remains disabled.

## 5. Non-negotiable promotion rule

No Train-only or one-run winner is promoted. A candidate needs at least 30 valid portfolio-capped OOS trades (100+ preferred), positive net expectancy, PF >= 1.20, walk-forward stability, cost sensitivity, and a later untouched holdout with positive expectancy and PF >= 1.20. Passing research gates creates a research candidate only; it does not unlock live XT orders.

See [Strategy Acceptance Gate](STRATEGY_ACCEPTANCE_GATE.md) and [Backtest History](../reports/BACKTEST_HISTORY.md).
