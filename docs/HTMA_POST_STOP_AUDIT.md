# HTMA post-stop follow-up audit

## Purpose
Record what the market did after each simulated HTMA position exited through its active stop. This is a read-only market-data audit, not a change to entry/exit logic and not a live-trading feature.

## Data and timing
- Source: XT USDT-M public OHLC candles, using the position's recorded timeframe (the current archive is predominantly 1h).
- The stop-hit candle is excluded. Measurement starts with the next fully closed candle.
- Each stop exit is measured over the next 24 and 48 fully closed candles after the stop candle. The archive stores the stop candle's open timestamp rather than its exact intrabar fill time, so the first post-stop candle begins one interval later.
- The report stores MFE and MAE relative to the recorded exit price, normalized by the original risk distance (R), whether original TP1 was revisited, and when adverse thresholds were reached.
- Missing candles, gaps, unsupported timeframes, and API errors are explicitly marked; they are never silently treated as a valid result.

## Classifications
- `stop_correct_adverse_continuation`: price extended at least 1R further against the original position and did not revisit TP1 in the window.
- `stop_correct_adverse_continuation_then_tp1_later`: adverse 1R extension occurred first, then TP1 was revisited later.
- `possibly_too_tight_tp1_revisited`: TP1 was revisited while maximum further adverse excursion stayed below 0.5R.
- `mixed_tp1_then_adverse_continuation`: TP1 was revisited before adverse continuation reached 1R.
- `mixed_same_candle_ambiguous`: both thresholds occurred in the same candle; OHLC cannot establish intrabar order.
- `inconclusive_no_clear_threshold`: neither clear condition was met.
- `pending`, `incomplete_data`, and `fetch_error`: insufficient time or data.

These are descriptive labels, not proof that a stop was wrong: the trade was already closed and the counterfactual path is not a replay of execution, spread, slippage, or liquidity.

## Operation and safety
- Run manually with `python htma_post_stop_audit.py` or via the hourly GitHub Actions workflow.
- The workflow reads the existing position archive and writes `data/htma_post_stop_reviews.json`.
- It does not import or invoke Telegram send functions, does not need Telegram secrets, does not modify position state, and does not submit exchange orders.
- Existing Telegram workflows are untouched by this research branch.
