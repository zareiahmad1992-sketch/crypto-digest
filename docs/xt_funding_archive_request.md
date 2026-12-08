# XT Support Request — Historical Market-Wide Funding Archive

## Purpose

Request the missing **market-wide realized funding-rate records** for the XT USDT perpetual contracts listed below. This is not a request for the user's personal funding-fee ledger.

## Exact request

**Subject:** Request for historical realized funding-rate data (15 USDT perpetual symbols, 2025-12-13 to 2026-02-20 UTC)

Hello XT Support / Data Team,

We are conducting a read-only historical market-data audit and need the original realized funding-rate records for the following XT USDT perpetual contracts:

`BTC_USDT, ETH_USDT, SOL_USDT, BNB_USDT, XRP_USDT, ADA_USDT, LTC_USDT, DOGE_USDT, LINK_USDT, AVAX_USDT, BCH_USDT, TRX_USDT, DOT_USDT, UNI_USDT, XLM_USDT`.

**Requested interval (UTC):**
- Inclusive start: `2025-12-13T00:00:00Z`
- Exclusive end: `2026-02-20T00:00:00Z`

The public endpoint `/future/market/v1/public/q/funding-rate-record` currently exposes cursor pagination fields (`symbol`, `direction`, `id`, `limit`) but no documented time-range parameters. A complete pagination audit across all 15 symbols returned records beginning at `2026-02-20T00:00:00Z` for every symbol, leaving the requested earlier interval uncovered.

Could you please provide the original market-wide settlement records for this interval as CSV or JSON, including at least:

- `symbol`
- `timestamp` (please specify seconds or milliseconds and timezone)
- `fundingRate` (realized/settled rate, not an estimate or current predicted rate)
- `collectionInternal` (billing/settlement interval in seconds)

Please also confirm:

1. Whether the supplied data is complete for every requested symbol and settlement during the interval.
2. Whether any symbol had a non-standard settlement interval or a change to `collectionInternal`.
3. Whether the public history endpoint has a documented retention or pagination boundary at `2026-02-20T00:00:00Z`.
4. Whether an official export, archive endpoint, or downloadable history source exists for older market-wide funding records.

If this exact archive cannot be supplied, please state the earliest available timestamp per symbol and the reason older records are unavailable.

Thank you.

## UI history verification checklist

The XT help article says a dedicated Funding Rate History view is available from a futures market page and describes it as organized by contract and settlement window. It does **not** publish a guaranteed historical retention period. Verify this in an authenticated browser session and record evidence; do not infer a date range from the article alone.

- [ ] Open the XT futures market page for BTC/USDT and locate the Funding Rate History view (not the current/estimated funding-rate field).
- [ ] Check whether the history view offers a date range, pagination, or export.
- [ ] Inspect the earliest selectable/displayed settlement and record it in UTC.
- [ ] Repeat for ETH/USDT and SOL/USDT.
- [ ] If the UI permits older dates, spot-check at least one record per symbol against the requested pre-cutoff interval.
- [ ] If the UI exposes only recent multi-day periods, record the earliest visible timestamp and ask support whether older records are available by export.
- [ ] Do not use the personal account funding-fee ledger as a substitute for market-wide funding rates; they are different datasets.
- [ ] Save screenshots or original exports with retrieval time, contract, selected range, and timezone.

## Evidence and acceptance

Attach the Run #3 audit reference when submitting:

- Probe run: https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48110822612
- Raw artifact SHA-256: `eaa5e4fb4d5687a0e634e4169159eb7cc30f1c87615c8db85d082c946ef6f4d6`
- Audit report: `docs/audit_run3_funding_coverage.md`

Do not merge archive data into the research dataset until the file passes `verify_archive_pre_2026_02_20.py`, its provenance is confirmed by XT, and any reported gaps or interval changes are reconciled. A clean validator result alone does not authenticate the source or prove completeness before the first supplied row.


## Important distinction confirmed by XT's UI guide

XT describes the market-wide Funding Rate History view separately from each user's personal funding-payment entries. The requested archive must be the **market-wide settled rate series**, not an account-specific fee ledger or transaction export. XT's guide mentions recent multi-day settlement windows but does not guarantee how far back the UI can display.

Official guide: https://www.xt.com/en/blog/post/reading-the-funding-rate-history

The public support form is available at https://xtsupport.zendesk.com/hc/en-us/requests/new. Submit the request while signed in and attach the Run #3 audit report or quote its artifact SHA-256. Do not treat a personal funding-fee export as a successful response to this request.
