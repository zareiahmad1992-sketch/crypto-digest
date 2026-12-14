# BOSWaves Exit Diagnostics (Research Only)

## Scope
This branch extends the isolated historical BOSWaves replay. It does not modify the production signal engine, execute orders, or call Telegram APIs. Do not merge this branch into production without a separate review.

## Three investigations
1. **Reversal exits:** report trade count, realized gross/cost/net R, expectancy, profit factor, LONG/SHORT split, TP progress before reversal, and holding duration.
2. **Partial TP then stop:** separate same-candle tightened-stop exits from later-candle stop exits; report which TP levels had been reached and the resulting R distribution.
3. **Top five symbols:** re-evaluate the five highest-expectancy symbols from the prior base-cost ranking, with each symbol's overall, reversal, and partial-stop results.

## Reproduction
Run:
`python boswaves_historical_net_pnl_backtest.py --days 90 --limit 40`

Outputs:
- `artifacts/boswaves_historical_net_pnl.json`
- `artifacts/boswaves_exit_diagnostics.json`

The diagnostic file uses equal 25% TP allocations and illustrative base costs of 5 bps fee plus 2 bps slippage on each side. It also records the 70/30 chronological OOS baseline for context.

## Interpretation limits
- OHLC candles cannot establish the true intrabar sequence. The same-candle TP followed by tightened-stop exit is a conservative simulation assumption, not tick-level evidence.
- Reversal is valued at the opposite flip candle close; actual alert arrival and executable fill are not reconstructed.
- Top-five symbols are selected using the same historical sample and are exploratory, not an independent holdout.
- Current top-40 membership replayed backward creates survivorship/selection bias.
- Fee/slippage assumptions are illustrative; actual venue tier, funding, spread, and fills are not included.
- Research only: no Telegram, no live orders, no production engine changes.
