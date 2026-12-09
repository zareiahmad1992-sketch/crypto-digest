# BTCUSDT USD-M direction replay

btc_direction_replay.py evaluates the isolated 4H/1H/15m analyzer using only
closed Binance USD-M BTCUSDT candles.

## No-lookahead rules
- Forecast origin is a completed 15m candle close.
- 4H and 1H inputs are limited to candles whose close_time_ms is no later
  than the forecast timestamp.
- Confirmed swing pivots already require two closed bars on their right.
- The future label uses the first 15m candle close at or after the requested
  1h, 4h or 12h horizon.
- Each horizon is sampled at its own horizon interval to avoid overlapping
  outcome windows within that horizon.
- The rolling input window defaults to 120 completed bars per timeframe.

## Metrics
For each horizon the report includes:
- Three-class exact accuracy (BULLISH / BEARISH / NEUTRAL).
- Directional precision: correct directional calls divided by all directional calls.
- Directional recall: correct directional calls divided by all directional outcomes.
- Prediction/outcome counts, confusion matrix and skipped-sample reasons.

The future outcome is classified using a symmetric neutral band:
ATR(1h) * neutral_atr_multiple * sqrt(horizon_hours).
The default multiple of 0.5 is a provisional research setting. It is not a
validated BTC threshold, confidence interval, or probability. Run sensitivity
with different multiples before drawing conclusions.

## Limits
- Outcomes are based on close-to-close last-trade OHLC, not mark price.
- The report does not simulate entries, fills, fees, funding, stops or targets.
- Predictions sampled at fixed horizon intervals remain market observations,
  not independent experimental trials.
- No old Kraken/XBTUSD archive is read by this tool; the source is enforced as
  Binance USD-M BTCUSDT.
- This is research only and is not connected to Telegram alerts or order routing.

## Run
After collect_btc_market_data.py has produced the three CSV archives:

python btc_direction_replay.py --neutral-atr-multiple 0.5

Sensitivity examples: --neutral-atr-multiple 0.25 and --neutral-atr-multiple 0.75.
