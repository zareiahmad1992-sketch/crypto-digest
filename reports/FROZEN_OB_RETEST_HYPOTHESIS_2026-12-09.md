# Frozen Research Specification — OB First-Touch / One-Bar Confirmation

**Freeze date:** 2026-12-09  
**Status:** Research candidate only — NOT APPROVED  
**Source implementation:** PRs [#106](https://github.com/zareiahmad1992-sketch/crypto-digest/pull/106) and [#107](https://github.com/zareiahmad1992-sketch/crypto-digest/pull/107)  
**Historical diagnostic:** [Run 48295433274](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48295433274), artifact [16280276145](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48295433274/artifacts/16280276145)

## 1. Purpose and evidence boundary

This document freezes one Train-derived research hypothesis for a future, untouched forward-validation period. It prevents the historical OOS sanity result from becoming a source of further parameter tuning.

The 292-day historical study window ended at **2026-12-09 00:00 UTC**. Its 60% Train / 40% OOS split and the candidate outcomes are documented in the consolidated research report. The OOS segment has already been examined for the baseline strategy and is therefore **not independent final validation** for this candidate.

The historical evidence motivating this freeze is limited:

- Train: 28 first-touch / next-bar confirmation events; 13 passed stop and TP1 quality gates; 11 remained after portfolio and correlation/concurrency caps.
- Historical OOS sanity check: 16 qualifying events; 8 passed quality gates and remained after portfolio caps.
- The historical OOS check was one-time, not used for tuning, did not enter the formal baseline acceptance gate, and does not approve this candidate.
- IID bootstrap intervals for both small samples crossed zero. These intervals also do not correct for candidate dependence, serial dependence, or selection effects.

## 2. Frozen hypothesis

A candidate is eligible only when the first valid 15-minute two-of-three confirmation closes:

1. On the first 15-minute candle that touches the already-known causal 1-hour Order Block; or
2. On the immediately following 15-minute candle.

The next 15-minute candle open is the assumed entry price.

**There is no entry-distance gate in this frozen candidate.** The previous 0.5 × ATR15m limit is not applied to this hypothesis. It must not be replaced with a different distance limit during validation. The earlier strict 0.5 ATR diagnostic retained too few candidates to provide useful statistical evidence.

Only the first qualifying confirmation per OB is counted. Multiple later signals from the same OB are not additional independent candidate opportunities.

## 3. Rules that remain unchanged

### Universe and data
- Frozen cohort: `btc_usdt, eth_usdt, sol_usdt, bnb_usdt, xrp_usdt, ada_usdt, ltc_usdt, doge_usdt, link_usdt, avax_usdt, bch_usdt, trx_usdt, dot_usdt, uni_usdt, xlm_usdt`.
- Exchange/source: XT USDT-M public futures only.
- Use fully closed 1-hour candles for the regime and causal OB state.
- Use closed 15-minute candles for the confirmation; enter at the next 15-minute open.
- No alternate-exchange data substitution.

### Regime and 15-minute confirmation
- Asset EMA20/EMA50 and ADX20/+DI/-DI direction must agree.
- BTC EMA20/EMA50 and ADX20/+DI/-DI direction must independently agree.
- The asset direction does not have to copy BTC direction.
- The confirmation is any two of:
  - EMA20 pullback/reclaim;
  - prior-20-bar Donchian breakout;
  - relative volume at least 1.5× the preceding 20-bar average.

### OB, stop, and exit
- Use the latest causal 1-hour BOS Order Block, knowable only after the impulse has completed.
- Require the OB to be available before the touch candle.
- Stop: distal OB edge plus 0.25 × ATR1H buffer.
- Stop distance must remain between 0.8% and 3.5% of entry.
- Targets: 1.382 / 1.500 / 1.618 Fibonacci extensions of the OB-creating impulse.
- Allocation: 50% / 25% / 25%.
- Move the remaining stop to fee-aware breakeven after TP1.
- TP1 net reward/risk must be at least 1.1R under the 1.5× taker-fee and slippage assumption.
- Maximum holding period: 48 hours.
- A simulated trade is scoreable only when its entire 48-hour horizon is within the relevant validation window. Boundary candidates are excluded; no candle from outside the validation period may resolve a trade.

## 4. Cost and funding methodology

- Report 1.0×, 1.5×, and 2.0× execution-cost scenarios.
- Scale taker fees and the slippage reserve by the cost multiplier.
- Keep observed XT historical Funding cash flows fixed across the cost multipliers. Do not multiply real historical Funding by the hypothetical execution-cost stress factor.
- Funding must be fully covered for all 15 symbols. Any reserve fallback or incomplete coverage makes the study ineligible for acceptance.
- Do not lower fees, slippage, funding assumptions, or coverage requirements to improve results.

## 5. Formal acceptance gate — unchanged

The frozen candidate can only be considered eligible for a later independent review when all of the following are true:

1. At least **30 portfolio/correlation/concurrency-capped OOS trades** in the untouched forward period.
2. Strictly positive capped OOS expectancy.
3. Profit factor at least **1.20 at 1.5×** execution costs.
4. Profit factor at least **1.20 at 2.0×** execution costs.
5. Complete XT Funding coverage for all 15 symbols, with no reserve fallback.

All results remain R-normalized. No account equity or leverage assumption may be introduced. The 30-trade threshold must not be reduced.

## 6. No-tuning protocol

- Freeze this exact specification before the forward period begins.
- Do not evaluate alternate touch windows, distance caps, volume thresholds, ADX settings, OB definitions, stop buffers, Fibonacci levels, allocation splits, break-even rules, or maximum holding periods on the forward-validation data.
- Do not remove symbols or impose long-only/short-only restrictions based on the forward results.
- Do not repeatedly rerun variants against the same forward window.
- If the frozen hypothesis fails the gate, record the failure. Any new hypothesis must be formulated from a separate Train-only dataset and then receive a new, untouched forward period.
- The historical OOS sanity run above must never be relabeled as independent validation.

## 7. Forward-only evaluator and cadence

The repository's forward evaluator is invoked with the fixed `--forward-only` mode. The start timestamp is hard-coded and regression-tested as **2026-12-09 00:00 UTC** (`1796774400000` milliseconds); any different start override is rejected. In forward-only mode, the historical 60/40 Train/OOS split is disabled and the scored interval runs from the freeze timestamp to the current UTC end.

The evaluator downloads five days of pre-freeze candles only for closed-bar indicator and causal OB warmup. These warmup bars cannot become scored entries or exit outcomes. A candidate must have a complete 48-hour resolution horizon ending before the current evaluation cutoff.
A pre-freeze OB touch is also ineligible to start a forward candidate: the first-touch timestamp must be at or after the registered freeze time. Earlier candles may establish indicator and causal OB context, but neither their touches nor their signal outcomes may qualify the forward retest lane. This boundary was added and regression-tested in [PR #114](https://github.com/zareiahmad1992-sketch/crypto-digest/pull/114).

GitHub Actions workflow `.github/workflows/xt-ob-retest-forward.yml` is configured to run **daily at 01:17 UTC (05:17 Armenia time)**, with manual dispatch also available. Daily snapshots reduce reporting delay but do not change the frozen candidate or accelerate the minimum 48-hour trade-resolution requirement. The first run capable of scoring a full 48-hour trade is **2026-12-11 at 01:17 UTC**. It only fetches public market/funding history, calculates R-based research metrics, evaluates the unchanged acceptance gate and uploads a 90-day artifact. It has read-only repository permissions and contains no order-routing or exchange-authentication steps.

The forward gate is calculated only from the frozen first-touch/one-bar retest lane after portfolio and concurrency/correlation caps. The legacy 0.5 ATR baseline is context only and cannot satisfy or replace the frozen candidate gate. Each daily GitHub Actions run also publishes a compact Step Summary with candidate counts, capped R/PF at both stress levels, Funding coverage and per-cost gate status; the raw JSON/CSV artifacts remain available for audit.

## 8. Operational safety and approval state


- Live trading: **OFF**.
- Automated order execution: **OFF**.
- Holdout: **NOT ACCESSED**.
- Strategy approval: **NONE**.
- Account equity/leverage: **NOT ASSUMED**.

Passing the forward gate would only qualify the research candidate for a separate, independent Holdout review. It would not activate trading, alter the live order path, or constitute deployment approval. Any future move toward live execution requires a separate review and explicit authorization.
