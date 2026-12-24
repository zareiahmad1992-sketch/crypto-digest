# HTMA 90-day OOS research

A separate branch runs a read-only 90-day XT USDT-M 1h replay. It uses the production HTMA signal calculation but no production lifecycle state or Telegram delivery.

It uses a chronological 70/30 train/OOS split, strict continuous-candle validation, entry at signal close and exits from the next closed candle. TP1/TP2/TP3 are each one-third, stop moves to breakeven after TP1 and to TP1 after TP2. Same-candle stop-first handling is conservative. Costs are 0.05% fee plus 0.03% slippage per side, stress-tested at 1x/1.5x/2x.

Variants: no trend filter, current 6-bar trend alignment, 12-bar SHORT-only alignment (LONG remains 6), 12-bar all-direction, 20-bar all-direction. All 45 symbols are reported for data availability; incomplete/gapped histories are excluded from performance stats. Historical live blacklist is excluded to prevent OOS leakage. Funding and global portfolio cap are not modeled.

No production strategy, live state, or Telegram channel is changed. A candidate only qualifies for a shadow trial with >=30 OOS trades, expectancy >0, PF >=1.20, and positive expectancy at both 1.5x and 2x costs.

Stop exits use the same production OHLCV diagnostic function: prior-six-bar trend alignment, exit-candle range vs prior-20 median, exit volume vs prior-20 median, and same-candle stop/target collisions. This does not establish news causality or market manipulation.

Strong OOS coin-direction label: at least 5 closed OOS trades, win rate >=60%, PF >=1.5, and average realized R >=0.20. Weak label: at least 5 closed OOS trades, negative expectancy and PF <1.0. Labels are exploratory only.


## Portfolio-level Plan B replay (follow-up)

The follow-up synchronizes all valid symbols on closed 1h candles and enforces a global maximum of eight concurrent positions. Each entry risks a fixed $2 (1% of initial $200 equity). It compares Plan B ranking with unranked deterministic selection under the same cap. Plan B ranks coin/direction pairs using training-period expectancy, profit factor, win rate and sample count; only training data determines priority, never OOS outcomes. Unproven candidates remain eligible as fallback. Reports include capacity-skipped signals, direction mix, max concurrency, net USD and drawdown USD. This is a research simulation with fixed risk, no compounding, no funding and no actual exchange execution.


## Plan B ranking robustness audit (follow-up)

The portfolio comparison includes matched alphabetical tie-break controls (ascending and descending) so the ranking effect is not confused with symbol ordering. It also compares the original minimum-five-trade raw expectancy rule against a shrunk expectancy score (10 zero-R pseudo-trades; minimum eight observed trades) and a minimum-ten-trade raw score. All ranking inputs are computed from training trades only. These are research diagnostics, not live settings.


## Multi-window chronological walk-forward (follow-up)

The research workflow now adds three expanding-window folds over the same strictly validated 90-day, 1h dataset: 45 days initial training followed by a 15-day test, then 60/15, then 75/15. The three test windows are disjoint; positions start flat at each fold boundary and training results are reported separately from test results. All predeclared trend-filter variants are evaluated at 1x, 1.5x and 2x fee/slippage. This checks temporal stability and does not tune or select a live strategy from the test windows. A variant is not promoted unless sample size and the existing OOS acceptance gates are met; portfolio priority remains research-only.
