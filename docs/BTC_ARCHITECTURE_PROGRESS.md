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
[NOT BUILT] Paper-trading adapter / state reconciliation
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
| Risk controls prototype | 75% | Fail-closed hypothetical sizing and daily/open-risk/notional/spread/stale-data limits; no live account equity integration, exchange filters, funding, liquidation or portfolio-wide reconciliation. |
| Prospective evaluation infrastructure | 90% | Frozen policy, strict post-freeze boundary, branch-only workflow, immutable policy hash and cumulative artifact merge; prospective sample currently has zero eligible post-freeze observations. |
| Paper-trading adapter and durable position reconciliation | 0% | Not implemented. Requires a separate no-order state machine, restart recovery, duplicate prevention and fill/position simulation. |
| Live execution and exchange safety integration | 0% | Intentionally locked. No credentials, no order route, no production changes, no live orders. |

## Overall estimate

- **BTC research tooling readiness: approximately 95%.** The data, candidate, replay, confirmation and prospective-observation tools exist and pass their dedicated workflows. The remaining 5% is mainly broader regression coverage and operational hardening.
- **End-to-end BTC trading architecture: approximately 65%.** Research and safety foundations are in place, but paper-trading state/reconciliation and exchange execution layers are not built.
- **Deployment readiness: 0%.** The historical evidence is NO-GO: all confirmation-gated scenarios were negative after assumed costs. Tooling completion is not evidence of an exploitable edge.

These are engineering estimates with the layer weights above, not a claim that 65% of the repository's source code is complete.

## Latest verified checks

- Risk/confirmation/forward-policy CI: [48320334686](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48320334686) — success.
- Forward observer and cumulative-ledger workflow: [48320805766](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48320805766) — success.
- The second run successfully found, downloaded, merged and re-uploaded the previous ledger artifact. The resulting ledger currently contains zero eligible observations because the latest available public candles are still before the frozen prospective boundary.
- Cumulative artifact: `btc-forward-observations-48320805766`.

## Next engineering steps

1. Accumulate genuinely post-freeze observations without changing the frozen candidate rules.
2. Add measured spread, actual fee tier and funding to the replay cost model; retain the current assumed-cost results as a separate baseline.
3. Integrate the research risk calculator into a paper-only order-plan state machine after account equity and exchange contract constraints are explicit.
4. Add restart/reconciliation, duplicate-signal protection, stale-feed lockout, daily-loss lock and kill-switch tests.
5. Only consider a separate paper stage after prospective net expectancy is positive with adequate sample size and uncertainty reporting.

## Isolation and safety

All changes in this assessment are confined to `lab/btc-direction-candidate-sweep`. No merge to `main`, no production module changes, no Telegram execution path, and no live orders were performed. GitHub scheduled workflows are not used because scheduled Actions execute from the default branch; this lab uses branch-gated push markers or manual dispatch instead.
