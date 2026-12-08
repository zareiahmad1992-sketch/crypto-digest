# Issue #42 — next-phase portfolio stress protocol

This phase is a read-only sensitivity analysis over the same immutable OOS
trade snapshots used by the verified replay. It does not rerun or retune the
strategy.

## Scenarios

- Cost multipliers: 1.0x, 1.5x, 2.0x and 3.0x applied separately and linearly
  to recorded fee, slippage and funding debits.
- Concurrency caps: uncapped, one open position, and two open positions.
- Admission rule: chronological first-entry order; if a slot is unavailable,
  the later setup is skipped. A position whose terminal event is at timestamp
  T releases its slot before another entry at T. Same-time entry ties are
  resolved by setup_id for determinism.
- Outputs: accepted/skipped setup IDs, concurrent-position peak, open-risk
  peak, floating drawdown and final equity, all in R.

## Interpretation limits

These are deliberately hypothetical portfolio constraints, not evidence that
the strategy would have generated the same future signals after a trade was
skipped. Linear cost scaling is a sensitivity assumption; real slippage,
market impact and funding may not scale linearly. Marks remain 15m OHLC close
marks and cannot resolve intrabar mark-price paths.

The sample remains only 2–5 OOS trades per variant. No risk-of-ruin estimate,
USD account curve, 1% account-risk inference, or approval conclusion is valid
from this sample. The existing minimum OOS acceptance rule remains at least
30 trades, positive expectancy and PF >= 1.20 at both 1x and 1.5x costs.

No Holdout access, strategy changes, alerts, or live execution are part of
this phase. XT funding history before 2026-02-20 remains a separate blocker.
