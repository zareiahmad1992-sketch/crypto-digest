# HTMA Telegram monitoring and simulated position lifecycle

- Indicator: Hilbert Transform Moving Average [MarkitTick].
- Scheduled timeframe: 1h, scanned every 15 minutes; only confirmed closed-candle crossovers open alerts.
- Universe: 50 XT USDT perpetual symbols (30 existing core plus 20 additions). Unavailable symbols are reported as per-symbol errors, not silently substituted.
- Telegram uses existing BOT_TOKEN and CHANNEL_ID secrets. No new secret names.
- No exchange order endpoints or order execution.

## Explicit research assumptions (not previously specified by user)
- Reference equity $200; risk 1% = $2 per signal.
- Targets 1R / 2R / 3R; simulated partial allocation one-third at each target.
- After TP1, stop moves to entry from the next candle; after TP2, stop moves to TP1 from the next candle.
- If stop and next target both touch within one OHLC candle, stop is assumed first. Gap-through stops fill at the worse candle open.
- No opposite-crossover exit; new same-symbol signals are ignored while a position remains open.
- Final PnL is before fees, slippage and funding; dollar PnL uses the $2 risk reference.

## Notifications
- Entry card, TP1 update, TP2 update, TP3 final report, or SL final report.
- No heartbeat messages. State is stored in data/htma_position_state.json. Corrupt state and missing secrets fail closed.
- GitHub Actions schedule every 15 minutes; scheduled scan is 1h/50 symbols. Manual workflow dispatch supports 15m, 1h, 4h and 40/45/50 symbols.

## Activation
- Schedule starts only after merging into default branch main.
- GitHub Actions must allow workflows and GITHUB_TOKEN content write permission.
- Existing repository secrets BOT_TOKEN and CHANNEL_ID must exist.
