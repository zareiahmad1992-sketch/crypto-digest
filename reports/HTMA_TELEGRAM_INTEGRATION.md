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


## Trace IDs and duplicate suppression
- Every entry gets a deterministic trace ID: HTMA-{SYMBOL}-{TIMEFRAME}-{DIRECTION}-{SIGNAL_CANDLE_TIMESTAMP_MS}.
- The same ID is included in the entry card and every TP/SL/final lifecycle message, so the full history can be correlated.
- A persistent sent_signal_ids registry suppresses re-sending the same signal after workflow restarts and after the position has closed; it retains the latest 5,000 IDs.
- A symbol with an open simulated position does not open another signal. The registry is updated only after Telegram accepts the entry message.
- Telegram's send API does not provide an idempotency key; a process crash after Telegram accepts a message but before GitHub Actions commits state can still cause a retry duplicate. Normal scheduled reruns are deduplicated.

## Operational reliability follow-up (2026-12-15)

- Legacy active and closed position records are migrated to canonical HTMA trace IDs. IDs are backfilled into the persistent deduplication registry without sending Telegram messages.
- A bounded signal audit records each latest-candle signal candidate and whether it was sent, already sent, blocked by an open position, stale, or failed delivery. Scan summaries expose detected and suppressed counts.
- Schedule is offset to minutes 7, 22, 37, and 52 to reduce congestion around common quarter-hour boundaries. An enabled workflow does not prove GitHub has delivered scheduled runs; scheduled-event runs must be observed in Actions.
- XT response errors now include safe metadata (return code, message, result type, and keys) to diagnose invalid responses without logging credentials or full payloads.
- The three existing open positions were migrated in state only. No Telegram messages were sent by this migration.

- Recent closed-candle crossovers are recovered from the full returned signal history for up to 1.5 candle intervals, rather than relying only on a crossover on the newest candle. Older candidates are audited as stale and not sent.
- A daily Telegram summary is sent once after 23:55 Asia/Yerevan time, with sent signals, closed positions, win/loss counts, realized R/USD estimate, and remaining open positions. A dedicated 19:58 UTC schedule triggers the end-of-day check.

- Removed PEPE, BONK, and FLOKI from the XT scan universe after the futures K-line endpoint returned `invalid_symbol` for all three. The remaining 47-symbol universe stays within the requested 40–50 range; TON, SHIB, and ZETA remain included but are reported when candle history is insufficient.
