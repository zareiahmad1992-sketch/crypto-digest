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


## Follow-up source review (2026-12-09)

### CCXT is not an alternate historical archive

The CCXT XT adapter exposes a `since` argument for `fetchFundingRateHistory`, but the current adapter implementation does not pass `since` to XT's funding-record request. It fetches a page using `symbol` and `limit`, parses the returned rows, sorts them, and then applies `filterBySymbolSinceLimit(..., since, limit)` locally. Its optional cursor pagination still calls the same XT funding-record endpoint. Therefore, the presence of CCXT's `since` parameter is not evidence of a server-side historical time-range query and cannot recover records that the XT endpoint does not return.

- XT endpoint documentation: https://doc.xt.com/docs/futures/MarketData/get-funding-rate-records
- CCXT adapter source reviewed at commit `5fe8da9f1d418b62e0641331cbfd5ac7af12b91b`: https://github.com/ccxt/ccxt/blob/5fe8da9f1d418b62e0641331cbfd5ac7af12b91b/js/src/xt.js
- Relevant adapter behavior: cursor pagination is optional; without it, one page is fetched; `since` filtering is applied after response parsing and sorting.

### What the official UI documentation establishes

XT's guide published 2026-09-21 says the futures market page has a dedicated Funding Rate History view organized by contract and settlement window, with examples of recent multi-day periods. It separately identifies account-level funding payments as a different record from market-wide rates. The guide does not state a guaranteed lookback period, an oldest available timestamp, or a downloadable market-wide archive. The public BTC/USDT futures page currently renders a dynamic loading state to text-only inspection, so the actual oldest UI record remains unverified and must be checked in a signed-in browser session.

- XT UI guide: https://www.xt.com/en/blog/post/reading-the-funding-rate-history
- BTC/USDT market page: https://www.xt.com/en/futures/trade/btc_usdt
- Official support request form: https://xtsupport.zendesk.com/hc/en-us/requests/new

### Distinguish market-wide rates from personal funding ledger

XT's UI guide explicitly distinguishes market-wide funding-rate history from a user's own funding payments. An account-level endpoint or export may help reconcile a specific account's realized fees, but it is not a substitute for the market-wide `fundingRate` series required for this backtest. Do not use account-ledger exports to fill the missing 69-day market-wide history.

### Follow-up decision

No newly verified public source in this review closes the pre-`2026-02-20T00:00:00Z` gap. Continue to request an XT-provided market-wide archive and perform the authenticated UI check. Keep `configured_reserve`, the backtest lock, Holdout, strategy logic, SL/TP, and live execution (`OFF`) unchanged.
