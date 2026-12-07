# HTF 1H OB / 15m Ichimoku-Fib Diagnostic v2

This diagnostic revision preserves Run #28 rules and Fibonacci extension targets 1.382, 1.500, 1.618. It does not tune parameters, alter the frozen 15-symbol cohort, or access Holdout.

## Changes
- MAE/MFE are positive magnitudes in initial-risk R for LONG and SHORT, using the correct adverse/favorable candle extremes.
- Excursion calculations include only candles between entry and actual close.
- The 15m rejection funnel now records prior OB touch, Ichimoku pass, volume pass, BOS pass, entry-distance pass, and the failed condition.
- Funding coverage is summarized per symbol with completeness, record count, coverage endpoints, and errors; configured reserve fallback remains explicit.
- Frozen 15-symbol cohort, 360-day sample, chronological 60/40 Train/OOS split, 1.0x and 1.5x costs, strict 1.5x TP1 RR gate, and correlation cap remain unchanged.

## Guardrails
- This is a diagnostic rerun, not an independent holdout.
- Do not promote symbols or tune filters from this run alone.
- Historical funding is used only where requested-window coverage is proven complete; otherwise configured reserve is used.
- OBs remain OHLC proxies; historical spread/depth and queue position are unavailable.
- Live execution and auto mode remain disabled.

## Review
Compare funnel stages and OOS MAE/MFE distributions with Run #28. If the sample remains too small, isolate one hypothesis for a separately versioned experiment rather than loosening multiple filters together.
