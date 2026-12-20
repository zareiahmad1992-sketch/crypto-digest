# HTMA direction-edge research

This branch is isolated from `main` and contains no Telegram sender or exchange-order code.

The workflow rebuilds closed-trade OHLCV forensics from the committed simulated position state, then compares LONG and SHORT outcomes and entry-context features. It only uploads research artifacts; it does not commit state or modify production strategy settings.

Interpretation rules: descriptive associations only; minimum sample warnings remain visible; no settings are promoted to production without a separate walk-forward and out-of-sample validation.
