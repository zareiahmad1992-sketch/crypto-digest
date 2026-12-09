# BTC Research Architecture — Progress Assessment

## Scope and scoring

This assessment covers only the isolated BTC research branch `lab/btc-direction-candidate-sweep`. It is not a percentage for the entire Crypto Digest repository: the repository also contains XT futures alerts, derivatives, Iranian-market analysis, analyst forwarding, Telegram delivery, and other workflows that were not modified by this BTC lab.

Percentages below measure engineering implementation/readiness of each architecture layer, not trading profitability.

## Architecture flow

```text
Public market data
  ├─ Binance USD-M Last Price OHLC ──> candidate signal generation
  ├─ Binance USD-M Mark Price OHLC ──> execution replay / entry reference
  └─ Deribit DVOL ───────────────────> volatility context only
                 |
                 v
Candidate research (1h / 4h / 12h)
                 |
                 v
Closed-15m entry-confirmation gate
                 |
                 v
Structural stop + 1R / 2R / 3R replay
                 |
                 v
Fail-closed research risk calculator
                 |
                 v
Frozen prospective observer + cumulative ledger
                 |
                 v
Paper-only adapter / event-sourced position ledger (reconciliation partial)
                 |
                 v
[LOCKED] Exchange order execution
```

## Layer-by-layer status

| Architecture layer | Readiness | Evidence / remaining work |
|---|---:|---|
| Market-data ingestion and provenance | 100% | Three years of Last Price and Mark Price archives; checksum validation, daily gap repair, explicit missing-bar handling, separate signal and execution sources. |
| Candidate research and no-lookahead replay | 100% | Three horizons, fixed candidate families, chronological splits, neutral baseline comparison; no candidate has demonstrated a robust edge. |
| Mark Price execution simulation | 100% | Next-bar entry, structural stops, 1R/2R/3R scenarios, adverse-first same-bar resolution, gap-through-stop handling, assumed fee/slippage. Funding and actual account costs remain unmodeled. |
| Entry-confirmation gate | 100% | Closed 15m confirmation, four-bar timeout, opposite-break invalidation, Mark Price entry reference, 14 dedicated tests and historical replay. |
| Risk controls prototype | 89% | Fail-closed hypothetical sizing, daily/open-risk/notional/spread/stale-data limits, ledger-derived multi-position open exposure and UTC-day realized PnL, explicit-equity requirement, optional persistent file-backed paper safety latch with restart recovery and acknowledged reset, plus standalone verified contract-filter and funding-cost validators. Equity is caller-supplied and not exchange-verified; verified metadata/funding are not yet wired into the sizing lifecycle, and liquidation/unattended session orchestration remain unimplemented. |
| Prospective evaluation infrastructure | 85% | Frozen policy, strict post-freeze boundary, cumulative artifact merge, public REST tail adapter and fail-closed fallback. Hosted runner REST access was restricted/reset; archive data currently ends before the freeze boundary, so no eligible observation exists yet. |
| Paper-trading adapter and durable position state | 78% | Paper-only plan/fill/exit lifecycle is integrated with an append-only JSONL event ledger, file locking, complete-write loop, fsync, hash integrity, restart recovery, idempotent duplicate protection, and ledger-derived portfolio risk snapshots. Exchange-verified equity and integration of verified contract/funding inputs into the complete paper sizing lifecycle, plus unattended session orchestration remain; the new latch is local to the paper simulator, not an exchange kill switch. |
| Live execution and exchange safety integration | 0% | Intentionally locked. No credentials, no order route, no production changes, no live orders. |

## Overall estimate

- **BTC research tooling readiness: approximately 90%.** The data, candidate, replay, confirmation and cumulative prospective-observation tools exist. The live-tail adapter is implemented and tested, but this hosted runner could not reach Binance public REST; only archive fallback is available from this environment.
- **End-to-end BTC trading architecture: approximately 74%.** Research and safety foundations are in place; paper positions persist and recover, and the risk calculator can derive open exposure and current-UTC-day realized paper PnL from the ledger, while matching the stored risk result's entry, stop and quantity against the approved plan and open position. Exchange-verified account integration and exchange execution layers remain unbuilt.
- **Deployment readiness: 0%.** The historical evidence is NO-GO: all confirmation-gated scenarios were negative after assumed costs. Tooling completion is not evidence of an exploitable edge.

These are engineering estimates with the layer weights above, not a claim that 71% of the repository's source code is complete.

## Latest verified checks

- Risk/confirmation/forward-policy CI: [48320334686](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48320334686) — success.
- Paper-only execution gate CI: [48322140065](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48322140065) — success; original paper-execution tests passed.
- Durable paper-ledger integration CI: [48325577856](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48325577856) — success; includes paper lifecycle, durable ledger recovery/integrity tests and restart/duplicate integration.
- Strict ledger-transition CI: [48326051176](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48326051176) — success; verifies persisted fill fields match the approved plan and a position cannot be marked closed unless the Mark Price replay actually closes.
- Ledger-derived portfolio risk and kill-switch CI: [48330427976](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48330427976) — success; validates open-risk reconstruction, UTC-day realized PnL, one-position limit, explicit equity, fail-closed kill-switch state, and incomplete-exit exposure retention.
- Risk-limit configuration hardening CI: [48330600384](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48330600384) — success; rejects invalid custom risk fractions and zero/invalid position caps before sizing.
- Risk/plan reconciliation CI: [48330865724](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48330865724) — success; requires risk sizing entry and stop references to match the approved structural plan, and reconciles persisted risk quantity with the open paper position.\n- Persistent paper safety latch CI: [48332261309](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48332261309) — success; compiles the research modules and passes the risk, confirmation, forward-policy, paper-execution, durable-ledger, portfolio-risk, and latch suites. The latch suite verifies restart persistence, missing/corrupt/tampered-state fail-closed behavior, and explicit reset acknowledgement.\n- Multi-position reconciliation and contract/funding guard CI: [48333125300](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48333125300) — success; verifies that all simultaneously open/incomplete paper positions contribute to aggregate exposure, while the configured one-position admission limit still blocks a new entry. Also validates fresh Binance USD-M BTCUSDT perpetual metadata/filter snapshots and funding cost arithmetic, with missing, stale, duplicate, mismatched, or unverified inputs rejected.\n- Contract-constrained paper-order validation CI: [48333537053](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48333537053) — success; adds checks for entry/stop tick alignment, market lot step and quantity bounds, and minimum notional; all risk-control workflow suites pass.
- Forward observer and cumulative-ledger workflow: [48320805766](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48320805766) — success.
- The second run successfully found, downloaded, merged and re-uploaded the previous ledger artifact.
- The current-day REST tail was attempted against Binance's documented public Kline and Mark Price Kline endpoints. The hosted runner returned HTTP 451 and later a connection reset. The collector records these restrictions and does not attempt proxies or alternate routes. Archive fallback is retained, but the latest complete archive candles are still before the freeze boundary, so the ledger remains empty.
- Cumulative artifact: `btc-forward-observations-48320805766`.

## Next engineering steps

1. Accumulate genuinely post-freeze observations without changing the frozen candidate rules.
2. Add measured spread, actual fee tier and funding to the replay cost model; retain the current assumed-cost results as a separate baseline.
3. Connect a verified account-equity source only in a separate, explicitly authorized integration; until then, keep equity caller-supplied and paper-only.
4. Wire the new verified contract metadata and funding-cost validators into the paper plan/sizing lifecycle only after the collector supplies timestamped official exchangeInfo and funding-history records. The validators exist and are tested, but no exchange data has yet been fetched or injected into a trade decision. Add unattended paper-session orchestration while keeping every control fail-closed. The local persistent paper latch is not a live/exchange kill switch.
5. Only consider a separate paper stage after prospective net expectancy is positive with adequate sample size and uncertainty reporting.

## Isolation and safety

All changes in this assessment are confined to `lab/btc-direction-candidate-sweep`. No merge to `main`, no production module changes, no Telegram execution path, and no live orders were performed. GitHub scheduled workflows are not used because scheduled Actions execute from the default branch; this lab uses branch-gated push markers or manual dispatch instead.

## Current-day public-data access finding

Binance documents the USD-M public endpoints `GET /fapi/v1/klines` and `GET /fapi/v1/markPriceKlines` for Last Price and Mark Price candles respectively. The live-tail adapter uses only these public market-data endpoints and excludes unfinished bars. In this hosted Actions environment, the Last Price request returned HTTP 451 and a later attempt reset the connection. The collector now records either condition, leaves archive files unchanged, and does not attempt to bypass the restriction. Until current-day data becomes available through the checksum-verified daily archive, the prospective ledger correctly remains empty. [Binance USD-M market-data documentation](https://developers.binance.com/docs/derivatives/usds-margined-futures/market-data/rest-api/Kline-Candlestick-Data).

## Paper-only order lifecycle prototype

`research/btc_lab/paper_execution.py` adds a research-only order lifecycle boundary, now optionally connected to `research/btc_lab/paper_ledger.py`:
- a setup must have both `confirmation_status=CONFIRMED` and `authorization_status=ENTRY_READY`;
- a separate successful risk result is mandatory and its entry reference must match the Mark Price entry reference;
- deterministic signal IDs prevent duplicate paper fills;
- only the exact expected 15m Mark Price open can create a paper fill;
- exit replay uses Mark Price bars and preserves incomplete data gaps as incomplete outcomes;
- every result explicitly records `order_submitted=false`, and no exchange order ID is created.

`research/btc_lab/paper_portfolio_risk.py` derives open position count, open risk, and current UTC-day realized paper PnL from the recovered ledger, then feeds those values into the research risk calculator. `research/btc_lab/paper_market_costs.py` adds standalone validators for timestamped Binance USD-M BTCUSDT perpetual metadata (contract state, asset, tick/lot/market-lot filters and staleness) and a complete funding schedule (verified source, unique timestamps, rates, Mark Prices, and signed long/short funding cashflows). It also validates proposed paper entry/stop prices and quantity against tick, market-lot and minimum-notional filters. These helpers reject absent/stale/unverified/mismatched data; they are not yet wired into sizing or fed by a live/archive collector. CI [48333537053](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48333537053) passed all risk-control suites after these order-constraint checks. Multi-position tests verify that portfolio metrics aggregate every open and incomplete position, while the configured single-open-position policy continues to block a new entry. CI [48333125300](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48333125300) passed all risk suites, including the new multi-position, contract metadata and funding tests. `research/btc_lab/paper_safety_latch.py` adds a persistent local paper-only latch: state is locked, atomically replaced and fsynced; missing/corrupt/tampered state blocks sizing; activation persists across restarts; reset requires an exact acknowledgement and a reason. It is optional at the sizing API boundary for backwards compatibility and is not an exchange or live kill switch. CI [48332261309](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48332261309) passed all existing risk and paper suites plus six dedicated latch tests. It requires explicit equity, spread, data age, timestamp, and kill-switch state; it does not infer account balance or read exchange state. A missing or active kill-switch input blocks sizing. Invalid custom risk-limit configurations also fail closed. This is paper-ledger reconciliation only, not exchange/account reconciliation. The durable event ledger validates event sequence/hash integrity, recovers state after restart, checks every persisted fill against its approved plan, and rejects illegal or duplicate transitions. A closed state is accepted only when the exit replay reports `CLOSED`. Dedicated CI [48325577856](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48325577856) passed the paper lifecycle and durable-ledger suites. Portfolio risk and kill-switch tests passed in [48330427976](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48330427976).
