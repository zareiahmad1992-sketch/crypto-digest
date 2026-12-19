# Six-indicator MTF alert engine

This is an isolated research branch. It does not modify \`main\`, the existing
BOSWaves/HTMA Telegram workflows, or any exchange account. It never places orders.

## Timeframe mapping
- 4h — LuxAlgo Support and Resistance Signals MTF (market structure proxy)
- 1h — %R Trend Exhaustion (Williams %R reversal proxy)
- 1h — LuxAlgo Support and Resistance Levels with Breaks (volume breakout proxy)
- 30m — LazyBear Squeeze Momentum (momentum proxy)
- 15m — SuperTrend (trend filter)
- 5m — ChrisMoody MACD (momentum confirmation)

The public descriptions/names are mapped, but these implementations are transparent
approximations, not verified line-for-line ports of the original TradingView Pine
scripts. Do not treat their signals as validated profitability evidence.

## Rule
Model B: 4h structure and 1h exhaustion must agree; at least two of the remaining
four indicators must agree. Signals are generated only from fully closed candles.
Entry is a reference price, SL is 1.5x 15m ATR (minimum 0.2%), TP1/TP2 are 1R/2R.
This is an alert-only research configuration; no exchange orders are possible.

## GitHub Secrets to add
- \`BOT_TOKEN\`: newly regenerated token for @andicatorsbot (never commit it)
- \`INDICATOR_CHAT_ID\`: the numeric group chat ID, or public @username if Telegram accepts it

The existing \`CHANNEL_ID\` secret is deliberately not changed because it may be used
by the main bot. Add the new group destination separately. The bot must be a member
of the group and have permission to post. Until both secrets are present, scans run
but no Telegram message is sent.

## Enable
Run the workflow manually after adding secrets, then inspect the report artifact.
Scheduled scans run every five minutes. Add secrets under repository Settings →
Secrets and variables → Actions. Revoke the token previously pasted into chat.
