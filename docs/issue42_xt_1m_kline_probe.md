# Issue #42 — XT 1m Kline probe protocol

This is a read-only probe of XT's public futures Kline endpoint for the exact
OOS trade intervals already present in immutable Run #60 and ablation artifacts.

## Source endpoint

XT documents the unsigned endpoint
`GET /future/market/v1/public/q/kline`, with intervals including `1m`,
`startTime`, `endTime`, and a maximum `limit` of 1,500:
https://doc.xt.com/docs/futures/MarketData/get-trading-pair-information-of-kline

The collector treats timestamp units as unverified until observed and normalizes
seconds or milliseconds. It paginates monotonically, rejects conflicting
duplicates and symbol mismatches, preserves each raw JSON page, writes normalized
OHLC CSVs, and hashes source archives and normalized CSVs.

## Scope and limits

- Only OOS `A_next_open` trades at the original 1.0x source scenario are selected.
- Requests cover each trade's entry minute through the complete 15m exit candle for SL/TP exits. TIME_EXIT uses the prior 15m candle's close boundary.
- Gaps are reported, not silently interpolated. An absent minute may be a no-trade
  interval; it still prevents claiming a complete minute-by-minute price path.
- XT's Kline response contains OHLC and volume. The endpoint is not documented
  as a historical mark-price series.
- 1m OHLC can narrow 15m same-bar ambiguity but cannot reveal tick order inside
  a minute. It cannot replace historical mark-price data for exact floating
  mark-to-market reconstruction.
- The workflow does not change strategy code, parameters, Holdout, alerts, or
  live execution.

A successful workflow means the API probe ran and outputs were preserved; it
does not automatically mean all trade windows have complete candle coverage.
