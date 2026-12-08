# XT Funding History Audit — Run #3 (`48110822612`)

## Provenance

- **Probe workflow run:** [`48110822612`](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48110822612)
- **Backtest / Probe Commit:** `55d888baf49a6966e9101d0c1c2a49c62caaf84b`
- **Raw Artifact:** `xt-funding-read-only-probe-3`
- **Raw Artifact SHA-256:** `eaa5e4fb4d5687a0e634e4169159eb7cc30f1c87615c8db85d082c946ef6f4d6`
- **Scope:** 15 symbols, 9 pages per symbol (135 raw response files), read-only public `GET`.

## Independently verified results

- **Totals:** 13,139 raw records; 13,139 unique symbol/timestamp records; 0 duplicates.
- **Responses:** 135/135 pages returned HTTP 200 and `returnCode=0`.
- **Pagination:** all 15 symbols completed 9 pages and stopped with `hasNext=false`; no page-cap termination or cursor stall was observed.
- **Observed bounds (all 15 symbols):** earliest `2026-02-20 00:00:00 UTC`; latest `2026-12-08 16:00:00 UTC`.
- **Requested window:** `2025-12-13 00:00:00 UTC` through `2026-12-08 08:00:00 UTC`. The earliest available record is approximately 69 days after the requested start. The latest record is 8 hours after the requested end.
- **Per-symbol raw rows:** BTC 875; each of the other 14 symbols 876. The in-window counts exclude the final 16:00 UTC record after the requested end.
- **BTC 16-hour interval:** `2026-07-19 16:00 UTC` to `2026-07-20 08:00 UTC` is consistent with `collectionInternal=57600` seconds on the destination record.
- **Gap audit:** zero unexplained gaps across all 15 symbols when each destination record's `collectionInternal` is used as the expected interval.

## Interpretation and limitations

The common earliest timestamp across all symbols, despite clean pagination and no unexplained interval gaps after that point, identifies the unresolved issue as historical source coverage rather than an observed pagination failure. The public historical-record endpoint documents cursor-style parameters (`symbol`, `direction`, `id`, `limit`) but no arbitrary start/end time filter. This audit does not establish XT's retention policy and does not prove that the web UI or a support-provided archive contains the missing records.

## Policy locks

- Keep `configured_reserve` for uncovered funding windows; do not fabricate, extrapolate, or substitute another exchange's rates.
- Keep strategy backtests locked until the missing historical funding interval is obtained and independently validated, or a separately approved research scope is explicitly defined.
- Strategy logic, entry/exit rules, SL/TP, Holdout, and live execution state (`OFF`) remain unchanged.
- This document records a read-only data audit; it does not authorize a strategy run or production change.

## Archive request

Request XT's realized historical funding records for all 15 symbols for `2025-12-13T00:00:00Z` through `2026-02-20T00:00:00Z`, including `symbol`, `timestamp`, `fundingRate`, and `collectionInternal`, preferably as original CSV or JSON. Ask XT to confirm whether the archive is complete and whether any symbol's settlement interval changed during the period.

The companion validator `verify_archive_pre_2026_02_20.py` checks schema, timestamps, required symbols, duplicates, numeric fields, requested-window bounds, overlaps at/after the Run #3 cutoff, and interval-aware gaps. It is a standalone audit utility and is not imported by or connected to the backtest engine.
