# Four-indicator futures confluence — research only

## Current status
This is an **exploratory reproduction**, not a production strategy and not a verified faithful execution of all four Pine scripts. It places no orders, changes no live motor, and sends no Telegram messages.

## Dataset and execution
- Source: GitHub Actions artifact `htma-markittick-historical-research`, run `49228108051`, artifact `16724525207`.
- Dataset: 29 USDT symbols, OHLCV for 5m, 15m, 1h and 4h; 2026-09-01 through 2026-12-14.
- Signal chart: 1h. MTF MA/RSI uses 4h as higher-timeframe confirmation. Other chart timeframes are present but are not separate strategy runs in this version.
- Entry: next 1h bar open after a confirmed 1h signal. Entry only on a fresh transition into four-way directional consensus.
- Stop: 1.5 × ATR(14) from entry. Target: 2R. Time exit: 72 hours.
- Sizing: 1% of realized equity risk per trade; max 5× notional; maximum 8 concurrent positions; one position per symbol.
- Costs: 0.05% taker fee each side; 0.02% slippage each side; funding estimated at 0.01% per 8 hours. Funding is a proxy, not historical symbol-specific funding.
- If stop and target are both touched in one candle, stop is assumed first.

## Indicator mapping and fidelity caveat
1. **MTF MAs & RSI Confluence**: reconstructed from supplied source using EMA50/EMA200 on 1h and 4h, plus RSI(14) above/below 50 and its SMA(14). The original is a dashboard indicator, not a single entry strategy; this directional mapping is a research interpretation.
2. **Hilbert Transform Moving Average [MarkitTick]**: core Hilbert/HTMA state reproduced from supplied Pine source with Fast Limit 0.5, Slow Limit 0.05, smoothing off.
3. **Supertrend Extensions [BOSWaves]**: direction state recreated from the available conversation specification/settings (ATR length 11, multiplier 6.5). Exact original source file was not available in the research workspace; this is not line-for-line Pine parity.
4. **AI Trend Navigator**: KNN direction recreated from available code summary/defaults (hl2, SMA5, RMA close5, k=3, window=30, prediction smoothing 3). Exact original source file was not available; this is not line-for-line Pine parity.

The missing exact Pine files for indicators 3 and 4 are the main blocker to treating these results as a faithful four-script test. The MTF indicator mapping is also a chosen interpretation, not a signal explicitly defined by its script.

## Results

### First 40 trades in the full 90-day sample (exploratory / in-sample)
- Trades: 40 across 21 symbols; 7 long, 33 short.
- Starting equity: $200.00; ending realized equity: $201.54; net +$1.54 (+0.77%).
- Win rate: 42.5%; profit factor: 1.03; average net expectancy: +0.031R.
- Maximum closed-trade realized-equity drawdown: 8.98%. Open positions are not marked to market in this drawdown figure.
- Exits: 23 SL, 13 TP 2R, 4 time exits.
- Fees: $5.10; slippage cost: $2.04; estimated funding: $1.14.

### Last 30 days (validation slice; not an untouched holdout)
- Trades: 26 across 16 symbols; all short in this sample.
- Starting equity: $200.00; ending realized equity: $228.02; net +$28.02 (+14.01%).
- Win rate: 57.69%; profit factor: 2.09; average net expectancy: +0.526R.
- Maximum closed-trade realized-equity drawdown: 4.33%.
- Exits: 11 SL, 13 TP 2R, 2 time exits.
- Fees: $3.73; slippage cost: $1.49; estimated funding: $0.60.

The last-30-day slice is **not a fully independent holdout**: 1h was selected partly because the prior standalone HTMA analysis showed it as the strongest timeframe over this same period. The full-90-day first-40 result is weak and should carry more weight until a fresh, untouched period is tested.

## Decision
**Do not promote this to live or semi-automatic trading.** The full-sample 40-trade PF of 1.03 and +0.031R expectancy are too weak, especially with an 8.98% realized drawdown. The stronger last-30-day slice is promising but not conclusive, given the source-code reconstruction caveat, timeframe selection bias, funding proxy and small sample.

## Re-run
The accompanying workflow downloads the historical artifact and runs both the full 90-day first-40 sample and the last-30-day validation slice. It uploads outputs as a GitHub Actions artifact. No live trading or Telegram integration is involved.
