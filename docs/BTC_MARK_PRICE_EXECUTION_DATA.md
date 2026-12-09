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

The dedicated data workflow is marker-gated to `lab/btc-direction-candidate-sweep` and runs only on a commit message containing `[BTC-LAB-DATA]`. The narrow candidate CI also runs only when `[BTC-LAB-CI]` is present.