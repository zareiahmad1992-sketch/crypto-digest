# BTC Prospective Evaluation and Risk Gates

## Research decision

Historical Last Price and Mark Price replays did not establish a deployable edge. All confirmation-gated candidate/horizon/target combinations had negative mean net R under the stated assumed costs. Keep all signals research-only. No Telegram notifications, broker credentials, exchange API keys, or order endpoints are part of this lab.

## Freeze policy

The candidate universe and confirmation logic are frozen for prospective observation; do not tune thresholds against incoming forward results.

- Candidate IDs: `donchian20`, `momentum_breakout`, `ema4h_rsi65`.
- Signal inputs: closed Binance USD-M Last Price candles only.
- Confirmation: closed 15m candle, bullish close above prior four-bar high for LONG; bearish close below prior four-bar low for SHORT.
- Confirmation timeout: four closed 15m bars.
- Invalidation: opposite-direction closed breakout.
- Entry reference: exact next 15m Mark Price open after confirmation close.
- Structural stop: last confirmed 1h swing with 0.25 × ATR(14) buffer.
- Independent exits: 1R, 2R, 3R; adverse-first resolution if stop and target occur in one OHLC bar.
- Assumed cost scenario for comparability: 5 bps fee + 2 bps slippage per side. This is not a verified account fee schedule.
- Funding, real spread, latency, partial fills, exchange precision/filters, liquidation, and actual account costs remain unmodeled.

## Prospective boundary

The historical archive used in the prior experiments has been inspected and is not a blind holdout. A forward study must begin only with candles whose close times are strictly later than the freeze commit timestamp. Do not backfill pre-freeze candles into the prospective sample, and do not call historical replay OOS.

For each observation, persist:
- UTC observation time and latest fully closed candle close time;
- policy version and commit SHA;
- source/product/interval provenance;
- setup and confirmation timestamps, side, outcome state;
- exact Mark Price entry reference and structural stop;
- 1R/2R/3R outcomes once each horizon has fully elapsed;
- data-gap, stale-data, spread, and exclusion flags.

Do not count unresolved trades as closed outcomes. Do not forward-fill gaps. Every policy change starts a new version and a new prospective sample; never overwrite old observations.

## Research-only sizing controls

`research/btc_lab/risk_controls.py` implements a fail-closed hypothetical sizing calculator. Defaults are deliberately conservative: 0.25% equity risk per trade, 1% daily loss stop, 0.50% aggregate open-risk ceiling, 1.0× equity notional cap, one open position, 5 bps maximum observed spread, and 120-second maximum data age. These are research defaults, not approved live-account settings.

The calculator blocks invalid/stale inputs, wide spreads, exhausted daily/open-risk budgets, wrong-side stops, and excess open positions. It reserves assumed round-trip fees, slippage and observed spread in per-unit risk. It does not estimate funding and does not submit orders.

## Promotion gates

No paper/live promotion until all of the following are independently demonstrated:
1. Prospective sample spans multiple market regimes and has sufficient predeclared trade count.
2. Positive net expectancy after measured fees, spread, slippage, and funding, with uncertainty intervals and drawdown reporting.
3. Independent reproduction from raw exchange archives with checksum verification and zero unresolved execution gaps.
4. Exchange-specific precision, min-notional, tick/step-size, position-mode and reduce-only behavior tests.
5. Position sizing, daily loss lock, aggregate exposure, max leverage, stale-feed rejection, duplicate-signal prevention, and kill switch independently tested.
6. A separate paper-trading stage with no real order route, followed by explicit governance review.

## Current status

**NO-GO.** Research only. No orders submitted. No production modules changed. No changes to `main`. The lab branch remains isolated.

## First forward-observer run

- Run: [48317444887](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48317444887)
- Result: workflow, frozen-policy test, collection, observer, and artifact upload all succeeded.
- Artifact: `btc-forward-observations-48317444887` (90-day retention).
- Latest fully closed Last Price and Mark Price candle in the collected public archive: 2026-12-08 23:59:59.999 UTC.
- Frozen boundary: 2026-12-09 13:45:40 UTC.
- Eligible post-freeze observations: **0**. No post-freeze candle had appeared in the public archive at this run, so the correct result is an empty prospective ledger, not a backfilled historical sample.
- The observer is now a lightweight branch-only job in the established execution workflow. A `[BTC-LAB-FORWARD]` commit or manual workflow dispatch on the lab branch runs the 90-day collection and rebuilds the cumulative post-freeze ledger. It does not rerun historical optimization or submit orders.
