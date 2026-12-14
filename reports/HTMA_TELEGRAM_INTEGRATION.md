# HTMA MarkitTick Telegram adapter — isolated implementation

- Indicator: Hilbert Transform Moving Average [MarkitTick], ported from the user-supplied Pine v6 source.
- Default timeframe: 1h, because it was the strongest tested timeframe in the initial OOS study; 15m and 4h are available as manual previews.
- Markets: the project's 30-symbol XT USDT perpetual core list.
- Signal: confirmed HTMA / HTMA Signal crossover on a fully closed candle.
- Stop: ATR(14) × 2.0, as in the supplied Pine code.
- Targets: 1R, 2R, 3R, as in the supplied Pine code.
- Entry card: follows the established Persian signal-card sections (direction, symbol/id, timeframe/confirmed candle, entry, stop, targets, risk estimate, indicator trigger, safety disclaimer).
- Delivery: isolated from futures_alerts.py and all existing signal engines. The sender requires HTMA_TELEGRAM_SEND_ENABLED=1 plus BOT_TOKEN and CHANNEL_ID. The new workflow is manual-only and sets the gate to 0; it does not contain Telegram secrets and cannot send messages.
- Orders: no exchange order API or order execution path is included.
- State: deduplication state is written only after Telegram accepts a message; corrupt state fails closed. Old signals are baselined rather than replayed.
- Scope limitation: this first integration renders entry cards only. It does not yet send TP/SL lifecycle updates or persist simulated position state.
- Validation: run `python -m unittest discover -s tests -p "test_htma_markittick.py" -v`.
- Research caveat: initial 1h OOS PF was 1.096 and expectancy +0.043R, below the project's PF >= 1.20 acceptance threshold. This is not evidence of a proven profitable system.
