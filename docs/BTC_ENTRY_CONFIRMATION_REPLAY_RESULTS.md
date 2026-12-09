# BTC Entry-Confirmation Replay Results

## Decision

**NO-GO for live or paper-trading promotion.** The closed-15m confirmation gate reduced the number of entries, but it did not improve assumed net expectancy in any of the 27 candidate × horizon × target scenarios. All 27 confirmation-gated mean net-R results are negative.

This is a historical research comparison, not a blind out-of-sample test: the wider history has already been inspected in prior experiments. Do not describe these figures as prospective or independent OOS evidence.

## Reproducibility

- GitHub Actions run: [48313806596](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48313806596)
- Commit: `ce234582fc37c9c23b61103f3a498a94d576eac8`
- Branch: `lab/btc-direction-candidate-sweep`
- Signal and confirmation data: Binance USD-M Last Price OHLC.
- Entry, stop/target path, and fills: separate Binance USD-M Mark Price OHLC.
- Mark Price bars: 105,065 (15m), 26,266 (1h), 6,566 (4h).
- Archive repair: 96 / 24 / 6 missing bars recovered from official daily archives; zero unresolved gaps in all three intervals.
- Evaluation cutoff: 2026-05-04 02:44:59.999 UTC.
- Partition: first 80% of the archive only; chronological 75/25 opportunity split; validation slice simulated.
- Confirmation: bullish 15m close above the preceding four-bar high for LONG; bearish close below the preceding four-bar low for SHORT; maximum four closed 15m bars.
- Costs: assumed 5 bps fee + 2 bps slippage per side. Funding, real account fee tiers, actual spread, partial fills, and liquidation effects are not included.
- Targets are independent full-exit 1R / 2R / 3R scenarios. Same-bar stop/target ambiguity resolves adversely.

## Direct vs confirmation-gated mean net R

Each cell is **direct-entry / confirmation-entry** mean net R under the same assumed costs. Confirmation count is the number of setups that passed the gate and had a valid structure stop and Mark Price entry.

| Horizon | Candidate | Setups | Confirmed | 1R direct / confirmed | 2R direct / confirmed | 3R direct / confirmed |
|---|---|---:|---:|---:|---:|---:|
| 1h | donchian20 | 464 | 175 (37.7%) | -0.184 / -0.819 | -0.173 / -0.803 | -0.149 / -0.747 |
| 1h | momentum_breakout | 386 | 145 (37.6%) | -0.174 / -0.824 | -0.158 / -0.842 | -0.138 / -0.769 |
| 1h | ema4h_rsi65 | 785 | 269 (34.3%) | -0.092 / -0.881 | -0.077 / -0.796 | -0.068 / -0.734 |
| 4h | donchian20 | 120 | 47 (39.2%) | -0.242 / -0.527 | -0.220 / -0.357 | -0.180 / -0.500 |
| 4h | momentum_breakout | 92 | 36 (39.1%) | -0.250 / -0.582 | -0.254 / -0.387 | -0.199 / -0.381 |
| 4h | ema4h_rsi65 | 190 | 68 (35.8%) | -0.097 / -1.011 | -0.083 / -0.791 | -0.066 / -0.670 |
| 12h | donchian20 | 49 | 24 (49.0%) | -0.184 / -0.887 | -0.051 / -0.595 | -0.083 / -0.887 |
| 12h | momentum_breakout | 36 | 19 (52.8%) | -0.202 / -0.983 | -0.079 / -0.773 | -0.073 / -0.878 |
| 12h | ema4h_rsi65 | 50 | 13 (26.0%) | -0.051 / -0.998 | -0.008 / -0.691 | +0.015 / -0.691 |

## Confirmation funnel

- 1h: 1,635 setups; 589 confirmed (36.0%).
- 4h: 402 setups; 151 confirmed (37.6%).
- 12h: 135 setups; 56 confirmed (41.5%).
- No observed confirmation data gaps, missing entry Mark Price bars, blocked stop inputs, confirmations after the cutoff, or horizon overruns in the validation slice.
- Remaining setups were invalidated or expired before a confirming close.

## Interpretation

1. Confirmation is selective, but selectivity alone is not evidence of edge.
2. The confirmation-gated sample is materially smaller and all 27 mean net-R outcomes remain negative.
3. In some 4h cases confirmation improves gross R, but the assumed costs erase that improvement. The confirmation entry can be closer to the frozen structural stop, increasing transaction costs when expressed in R.
4. Direct entry is also not validated for deployment: its net outcomes are negative in 26 of 27 scenarios; the single positive case is 12h ema4h_rsi65 at 3R (+0.015R mean, only 50 trades), which is too small and not blind OOS evidence.
5. These assumed cost estimates are not actual exchange/account costs and exclude funding. Actual performance may be worse.

## Next work

- Keep the confirmation gate as a research-only control; do not connect it to Telegram or an order endpoint.
- Do not optimize the gate thresholds against this already-inspected archive. Freeze the current rules and start a prospective forward log on newly arriving data, without changing the rule during the measurement window.
- Before any future execution trial, separately validate position sizing, maximum account risk, exposure caps, funding, exchange filters, precision, stale-data rejection, and kill-switch behavior.
- No changes to `main`; no live orders were submitted.
