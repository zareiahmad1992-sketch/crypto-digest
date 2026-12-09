# BTC mark-price archive contract

## Source separation
- Last-trade signal candles remain in `data/btc_usdm_history/` with source `binance_usdm`.
- Execution/risk replay candles are a separate dataset in `data/btc_usdm_mark_price_history/` with source `binance_usdm_mark_price`.
- The mark-price collector reads the official Binance USD-M archive path `data/futures/um/{monthly|daily}/markPriceKlines/BTCUSDT/{interval}/...`.
- Every ZIP is verified against its sibling SHA-256 `.CHECKSUM` before parsing.
- No mark-price gap is ever filled from last-trade OHLC, and the adapter rejects mixed source, symbol, interval, duplicate, reordered and missing timestamps.

## CSV schema
The official `/fapi/v1/markPriceKlines` response is a 12-field tuple. The adapter retains open time, mark-price OHLC and close time; the other API tuple fields are ignored. Only bars whose close time has passed are stored.

| Field | Meaning |
|---|---|
| `open_time_ms` | UTC interval open, milliseconds |
| `close_time_ms` | UTC interval close, milliseconds |
| `open`, `high`, `low`, `close` | Mark-price OHLC |
| `symbol`, `source`, `interval` | Explicit data provenance |

## Replay safety requirements
- An entry forecast timestamp must be later than the completed signal candle.
- Entry mark price is the first available mark-price open strictly after the signal close; no fill at an already completed candle close is assumed.
- Stops and targets are checked against mark-price OHLC only.
- If both stop and a target are crossed inside the same OHLC candle, assume stop first (conservative ambiguity handling).
- Gap-through-stop fills must use the worse opening mark price when it is beyond the stop, not the stop price.
- The current collector does not provide order-book spread, actual slippage, user-specific fees or funding. Those must be separately sourced or explicitly marked as scenario assumptions; they must not be fabricated.
- Every backtest result must report signal source versus execution source separately, sample count, missing-data rate, entry-fill rule and collision rule.

## Reproduction

`python -m research.btc_lab.collect_mark_price --days 1095`

`python -m research.btc_lab.mark_price_execution_replay --last-price-dir data/btc_usdm_history --mark-price-dir data/btc_usdm_mark_price_history`

The dedicated data workflow is marker-gated to `lab/btc-direction-candidate-sweep` and runs only on a commit message containing `[BTC-LAB-DATA]`. The narrow candidate CI also runs only when `[BTC-LAB-CI]` is present.
## Missing archive intervals
- The collector first reads complete monthly ZIPs and separately checks only the UTC daily packages that intersect detected holes.
- Recovered rows are merged only when the mark-price timestamp is absent; conflicting observations are rejected.
- Monthly and daily ZIPs both require SHA-256 sidecar verification.
- Remaining missing intervals are preserved as gaps and written to `mark_price_collection_manifest.json` with start/end timestamps and missing-candle counts.
- No interpolation, forward-fill, or last-price substitution is allowed. A trade whose entry-to-exit window intersects an unresolved gap must be excluded from execution scoring and reported as data-incomplete.
## Execution replay workflow
- The full 3-year workflow is separate and marker-gated to this lab branch. A commit must include `[BTC-LAB-REPLAY]` to collect last-price candles, Deribit DVOL, mark-price candles and run execution replay.
- Last-trade and DVOL collection runs in parallel with mark-price collection in the same isolated workflow.
- Artifact output includes price CSVs, mark-price gap manifest and the execution replay JSON report.
- Default scenario costs are explicitly assumed at 5 bps fee and 2 bps slippage per side; these are sensitivity assumptions, not verified account/exchange costs. Funding is not included.