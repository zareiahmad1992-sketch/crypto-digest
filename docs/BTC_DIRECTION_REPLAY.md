# BTCUSDT USD-M direction replay

btc_direction_replay.py evaluates the isolated 4H/1H/15m analyzer using only
closed Binance USD-M BTCUSDT candles.

## No-lookahead rules
- Forecast origin is a completed 15m candle close.
- 4H and 1H inputs are limited to candles whose close_time_ms is no later
  than the forecast timestamp.
- Confirmed swing pivots require two closed bars on their right.
- The future label uses the first 15m candle close at or after the requested
  1h, 4h or 12h horizon.
- Each horizon is sampled at its own horizon interval to avoid overlapping
  outcome windows within that horizon.
- The rolling input window defaults to 120 completed bars per timeframe.

## Metrics and baselines
For each horizon the report includes:
- Three-class exact accuracy (BULLISH / BEARISH / NEUTRAL).
- Directional precision and directional recall.
- Prediction/outcome counts and confusion matrix.
- An always-NEUTRAL baseline and accuracy delta against that baseline.
- Ablation scores for combined 4H/1H direction, each timeframe's full vote,
  each timeframe's structure-only vote, each timeframe's EMA+DMI-only vote,
  and EMA+DMI agreement across both timeframes.
- Stage diagnostics count how often each timeframe/condition votes BULLISH,
  BEARISH or NEUTRAL.

The future outcome is classified using a symmetric neutral band:
ATR(1h) * neutral_atr_multiple * sqrt(horizon_hours).
The default multiple of 0.5 is a provisional research setting, not a validated
BTC threshold, confidence interval or probability. Results at 0.25, 0.50 and
0.75 must be compared to the always-NEUTRAL baseline before claiming value.

## Limits
- Outcomes are based on close-to-close last-trade OHLC, not mark price.
- The report does not simulate entries, fills, fees, funding, stops or targets.
- A large neutral class can inflate three-class accuracy; the always-NEUTRAL
  baseline is therefore mandatory context.
- Directional precision includes neutral outcomes as misses for directional
  calls. Directional recall compares correct directional predictions with all
  realized directional outcomes outside the neutral band.
- Predictions sampled at fixed intervals remain market observations, not
  independent experimental trials.
- The data source is Binance USD-M BTCUSDT only; older Kraken/XBTUSD archives
  are never mixed into the sample.
- This is research only and is not connected to Telegram alerts or order routing.

## Run
After collect_btc_market_data.py has produced the three CSV archives:

python btc_direction_replay.py --neutral-atr-multiple 0.5

Sensitivity examples: --neutral-atr-multiple 0.25 and --neutral-atr-multiple 0.75.
