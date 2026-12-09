# BTC DVOL data and replay contract

## Source and meaning
- Instrument/index source: Deribit BTC DVOL.
- Retrieval method: Deribit public JSON-RPC `public/get_volatility_index_data`.
- API candles contain timestamp, open, high, low and close; the API also exposes
  a continuation cursor for historical pagination.
- DVOL is a 30-day forward-looking, annualized implied-volatility index.
  It estimates market-implied movement magnitude, not whether BTC will move up
  or down. It must not be interpreted as a directional signal or guaranteed
  range.

## Units
The Deribit API documentation example contains fractional values, e.g. 0.210,
while the production response observed during collection returned
percentage-point values, e.g. 37.63. The collector normalizes both formats:
- values below 5 are interpreted as fractional annualized volatility and
  multiplied by 100;
- values from 5 through below 500 are interpreted as percent already;
- normalized output is stored in `*_iv_pct` columns with the input scale
  recorded separately for audit.
This is a compatibility heuristic based on the documented example and the
observed production payload. The source scale and values must continue to be
checked when Deribit changes API behavior.

## Time alignment
- DVOL is collected at 1-hour resolution.
- Only completed hourly DVOL candles are stored.
- At each BTC forecast origin, replay selects the latest DVOL close whose
  close timestamp is no later than the 15-minute forecast origin.
- The selected DVOL reading must be no older than two hours.
- Missing or stale readings are reported, never filled from future values.
- DVOL is from Deribit; price outcomes remain Binance USD-M BTCUSDT. These
  datasets are stored separately and joined only by timestamp.

## Expected move and evaluation
For a horizon of `h` hours, the symmetric one-standard-deviation move is
computed as:

`price * (DVOL_percent / 100) * sqrt(h / (365 * 24))`

The replay reports:
- count of available and missing/stale readings;
- empirical fraction of absolute close-to-close realized moves that fall
  within that symmetric expected-move band;
- mean expected movement percentage and mean absolute realized return;
- ratio of mean expected move to mean absolute realized move (ratio of means).

This is descriptive range calibration only. It is not a probability guarantee,
does not test intrabar excursions or execution fills, and does not create a
directional signal. The nominal one-standard-deviation label should not be
mistaken for empirical coverage until measured on the same horizon and sample.

## Current model decision
The 3-year Binance USD-M directional replay without DVOL still underperforms
the always-neutral benchmark at 1h, 4h and 12h. DVOL is an independent
magnitude-context experiment; its presence cannot be used to claim directional
predictive skill. Keep all work research-only until separate prospective
direction and range acceptance criteria pass.
