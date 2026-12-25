# HTMA SHORT Trend + MACD shadow research

## Scope and safety
This is an isolated research harness. It does not import the Telegram lifecycle,
does not read Telegram credentials, does not mutate live position state, and does
not place orders. The public HTMA workflow remains configured with
`HTMA_ALLOW_SHORTS=0`. LONG production logic is untouched.

## Hypothesis
A confirmed HTMA SHORT cross is filtered by a bearish EMA trend
(EMA50 below EMA200 and close below EMA50) plus bearish MACD(12,26,9)
(MACD below its signal and below zero). Stops use 2 x ATR(14); three equal
target fractions are modeled at 1R, 2R and 3R. If stop and target are both
touched in one candle, stop is assumed first.

## Validation
The manually dispatched workflow evaluates up to 1,500 closed 1h candles per
symbol. It reports the first 70% as development, the last 30% as chronological
OOS, four chronological OOS folds, and fee/slippage stress at 1x, 1.5x and 2x.
The report includes a baseline HTMA SHORT comparison.

## Important limitation
This is a reproducible proxy for the previously discussed Trend + MACD idea.
The exact original research parameter manifest was not present in the main
branch at implementation time, so this must not be described as an exact
reproduction of the prior headline statistics. The 1,500-candle API cap is
also shorter than a full 180-day 1h history. Treat results as preliminary
screening, not production approval. Require adequate trade counts, positive
OOS expectancy, PF >= 1.20, stable folds and cost robustness before any
Telegram integration.

## Run
GitHub Actions -> "HTMA SHORT Trend-MACD shadow research" -> Run workflow.
The resulting JSON is uploaded as an artifact. This workflow is manual only.
