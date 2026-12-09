# BTC Mark-Price Execution Replay — three-year diagnostic results

**Decision: NO-GO for live use.** No candidate / horizon / target combination in this diagnostic produced positive average net R under the stated cost assumptions.

## Isolation and provenance
- Repository branch: `lab/btc-direction-candidate-sweep`.
- No pull request opened; no merge into `main`; no imports into live futures or Telegram modules.
- Signal source: Binance USD-M BTCUSDT Last Price OHLC.
- Execution source: separate Binance USD-M BTCUSDT Mark Price OHLC.
- Volatility context: separate hourly Deribit BTC DVOL; it is not used as a directional signal in this execution replay.
- The official Binance Mark Price archives use the distinct `markPriceKlines` path and their SHA256 sidecar files; they are not mixed with ordinary trade klines. Source documentation: https://github.com/binance/binance-public-data.

## Data completeness

| Source / timeframe | Candles | Remaining gaps |
|---|---:|---:|
| Last Price 15m | 105,068 | 0 |
| Last Price 1h | 26,267 | 0 |
| Last Price 4h | 6,566 | 0 |
| Mark Price 15m | 105,068 | 0 |
| Mark Price 1h | 26,267 | 0 |
| Mark Price 4h | 6,566 | 0 |
| Deribit DVOL 1h | 26,278 | Not applicable to Mark Price gap audit |

Mark Price monthly ZIPs initially contained a one-day hole around 2026-06-29. The collector checked the corresponding official daily archive, verified its SHA256 sidecar, and recovered 96 / 24 / 6 candles at 15m / 1h / 4h respectively. The collection manifest reports zero remaining gaps. No last-price values were used to fill mark-price data.

Three-year Mark Price collection and the replay were run in the same GitHub Actions job. Completed run: https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/48307029775

## Replay protocol
- The replay uses only the first 80% of the historical time range. Within that range, opportunities are split chronologically 75% / 25%; only the later validation slice is traded.
- The latest 20% is excluded from the candidate replay, but this is not a blind holdout: earlier work inspected the full archive and the same historical period. Treat this as a diagnostic only, not independent out-of-sample proof.
- Signal logic uses closed Last Price 15m / 1h / 4h bars, with each higher-timeframe candle restricted to `close_time_ms <= signal_time`.
- Candidate entries are the fixed `donchian20`, `momentum_breakout`, and `ema4h_rsi65` rules. They were not changed during execution replay.
- The stop is placed beyond the nearest confirmed 1h swing with a 0.25 × ATR(1h) buffer. Targets are independent full-exit 1R, 2R and 3R scenarios.
- Entry is the first Mark Price 15m open exactly 1 ms after the signal candle close. All stop / target / time-exit checks use Mark Price OHLC.
- If stop and target are both touched in one OHLC bar, stop is assumed first. A gap through the stop fills at the worse opening Mark Price. A trade encountering a missing mark bar is excluded as data-incomplete.
- Scenario friction: 5 bps fee and 2 bps slippage per side. These are explicit assumptions, not verified account/exchange costs. Funding is not included.

## Net R results

Mean gross R is before the assumed costs; mean net R subtracts the assumed fee and slippage. Every cell below is negative after costs.

| Horizon | Candidate | Target | Trades | Win rate after costs | Mean gross R | Mean net R (assumed) |
|---|---|---:|---:|---:|---:|---:|
| 1h | Donchian20 | 1R | 464 | 34.3% | -0.019 | -0.209 |
| 1h | Donchian20 | 2R | 464 | 33.6% | +0.003 | -0.186 |
| 1h | Donchian20 | 3R | 464 | 33.0% | -0.005 | -0.195 |
| 1h | Momentum + breakout | 1R | 386 | 34.7% | -0.008 | -0.186 |
| 1h | Momentum + breakout | 2R | 386 | 33.9% | +0.012 | -0.166 |
| 1h | Momentum + breakout | 3R | 386 | 33.4% | +0.004 | -0.174 |
| 1h | EMA4h + RSI65 | 1R | 785 | 33.6% | +0.025 | -0.086 |
| 1h | EMA4h + RSI65 | 2R | 785 | 32.9% | +0.017 | -0.093 |
| 1h | EMA4h + RSI65 | 3R | 785 | 32.7% | +0.016 | -0.094 |
| 4h | Donchian20 | 1R | 117 | 41.0% | -0.005 | -0.163 |
| 4h | Donchian20 | 2R | 117 | 33.3% | -0.014 | -0.172 |
| 4h | Donchian20 | 3R | 117 | 32.5% | -0.009 | -0.167 |
| 4h | Momentum + breakout | 1R | 106 | 39.6% | -0.011 | -0.160 |
| 4h | Momentum + breakout | 2R | 106 | 31.1% | -0.053 | -0.203 |
| 4h | Momentum + breakout | 3R | 106 | 30.2% | -0.076 | -0.225 |
| 4h | EMA4h + RSI65 | 1R | 201 | 39.3% | +0.034 | -0.070 |
| 4h | EMA4h + RSI65 | 2R | 201 | 37.3% | +0.027 | -0.077 |
| 4h | EMA4h + RSI65 | 3R | 201 | 36.8% | +0.021 | -0.083 |
| 12h | Donchian20 | 1R | 33 | 42.4% | +0.009 | -0.167 |
| 12h | Donchian20 | 2R | 33 | 33.3% | +0.085 | -0.091 |
| 12h | Donchian20 | 3R | 33 | 30.3% | +0.054 | -0.123 |
| 12h | Momentum + breakout | 1R | 31 | 41.9% | +0.010 | -0.157 |
| 12h | Momentum + breakout | 2R | 31 | 32.3% | +0.090 | -0.077 |
| 12h | Momentum + breakout | 3R | 31 | 29.0% | +0.057 | -0.110 |
| 12h | EMA4h + RSI65 | 1R | 61 | 50.8% | +0.057 | -0.049 |
| 12h | EMA4h + RSI65 | 2R | 61 | 45.9% | +0.096 | -0.010 |
| 12h | EMA4h + RSI65 | 3R | 61 | 42.6% | -0.007 | -0.114 |

## Interpretation
1. All 27 candidate × horizon × target combinations have negative average net R under the stated assumptions. The strongest gross result is 12h EMA4h+RSI65 at 2R (+0.096R gross), but it falls to -0.010R net with 61 trades. It is not an edge after costs.
2. The 12h results have small samples (31–61 trades), so their positive gross means are unstable diagnostics, not persuasive evidence.
3. The 1h EMA4h+RSI65 scenario makes +0.016 to +0.025R gross but loses -0.086 to -0.094R net because the average risk distance is small relative to the assumed round-trip friction.
4. Time exits dominate many short-horizon scenarios, meaning that a nominal 1R/2R/3R target is often not reached within the chosen forecast horizon.
5. Funding, order-book spread, actual market/limit fill behavior, partial fills, queue priority and liquidation mechanics are not modelled. The 5/2 bps per-side scenario is not an observed realized cost schedule.
6. Historical validation periods were already inspected during prior research; there is no untouched holdout in this study.

## Decision and next gate

**NO-GO for live signals or order routing.** Do not tune these candidates on the same three-year sample. The next acceptable research step is to freeze one candidate and exact risk/exit rules now, collect genuinely new future data, and evaluate it prospectively against neutral and simple momentum baselines. Only then should fee/funding calibration with verified exchange schedules and an execution study of real fills be considered.

All code, tests, workflows, manifests and reports remain on `lab/btc-direction-candidate-sweep`. No PR is open for this lab, PR #104 remains closed unmerged, and production `main` / Telegram / order paths remain untouched.