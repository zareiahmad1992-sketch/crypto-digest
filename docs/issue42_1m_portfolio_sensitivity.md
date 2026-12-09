# XT 1m traded-price portfolio sensitivity

This is a separate diagnostic built from the immutable XT public 1m Kline
artifact. It is **not** historical XT Mark Price, tick data, liquidation-price
proof, or a strategy approval.

## Method
- Replays the frozen A_next_open OOS trades for the four existing variants.
- Uses observed XT traded-price 1m OHLC closes for floating marks.
- Applies stop/target logic from the existing 1m trade-path audit.
- Applies XT funding only when the exact 1m candle at the settlement timestamp
  exists; a missing settlement minute causes a hard failure, not forward-fill.
- Reconciles gross R, fees, slippage and funding against immutable source rows.
- Emits R-normalized portfolio curves at 1x and 1.5x costs.
- Missing 1m candles remain missing. The last observed state is carried until
  the next observed event; no candle or price is synthesized.

## Limitations
- OHLC cannot establish tick ordering within a minute.
- The source is XT traded-price Kline, not XT historical Mark Price.
- No USD sizing or account-equity assumptions are made.
- The OOS sample remains below the minimum 30 trades; risk-of-ruin is not
  estimated.
- Holdout remains untouched and live trading remains disabled.
