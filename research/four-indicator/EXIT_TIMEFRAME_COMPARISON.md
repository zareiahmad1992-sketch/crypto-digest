# Futures timeframe and exit-policy comparison

- Research-only. No live orders, no production changes, no Telegram sends.
- Data: existing GitHub Actions OHLCV artifact `htma-markittick-historical-research`, 29 USDT symbols, 15m/1h/4h available, 2026-09-15 to 2026-12-14.
- Signal/execution TFs compared: 15m and 1h. 15m additionally requires closed 1h and 4h context; 1h requires closed 4h context.
- Entry: next bar open after a closed-bar four-indicator consensus transition.
- Risk sizing: 1% of realized equity, max 5x notional, max 8 concurrent positions, one open position per symbol.
- Costs: 0.05% taker fee per side, 0.02% slippage per side, funding proxy 0.01% per 8h (not symbol-specific historical funding).
- Stop sensitivity: 1.0 / 1.5 / 2.0 x ATR(14); target sensitivity: 1.5R / 2R / 2.5R; time exit 72h. If stop and target touch in the same bar, stop first.
- Supertrend inputs use the supplied source defaults: ATR 14, multiplier 5.0.

## Full 90-day sample — first 40 trades where available

| TF | Stop | Target | Trades | Final equity | Return | Win rate | PF | Max realized DD |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1h | 1 ATR | 1.5R | 40 | $194.45 | -2.78% | 45.0% | 0.892 | 14.72% |
| 1h | 1.5 ATR | 2R | 40 | $195.73 | -2.14% | 37.5% | 0.924 | 17.48% |
| 1h | 2 ATR | 1.5R | 40 | $216.98 | +8.49% | 55.0% | 1.440 | 10.18% |
| 1h | 2 ATR | 2R | 40 | $220.54 | +10.27% | 47.5% | 1.438 | 11.49% |
| 1h | 2 ATR | 2.5R | 40 | $224.80 | +12.40% | 42.5% | 1.508 | 11.06% |
| 15m | 1.5 ATR | 2R | 24 | $196.44 | -1.78% | 37.5% | 0.900 | 5.06% |
| 15m | 2 ATR | 2R | 23 | $218.57 | +9.28% | 52.17% | 1.663 | 4.79% |
| 15m | 2 ATR | 2.5R | 23 | $223.46 | +11.73% | 47.83% | 1.744 | 5.45% |

15m produced only 23–24 qualifying trades in this window, so it did not reach the requested 40 without extending the sample. The complete 3x3 stop/target grid and trade ledger were generated in the local research run; this branch currently stores the summary report.

## Last 30 days — validation slice, not an untouched holdout

| TF | Stop | Target | Trades | Final equity | Return | Win rate | PF | Max realized DD |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1h | 1.5 ATR | 1.5R | 36 | $242.35 | +21.17% | 66.67% | 2.597 | 4.09% |
| 1h | 2 ATR | 1.5R | 30 | $248.46 | +24.23% | 76.67% | 4.004 | 3.93% |
| 1h | 1.5 ATR | 2R | 34 | $242.14 | +21.07% | 58.82% | 2.303 | 4.64% |
| 1h | 2 ATR | 2R | 26 | $230.48 | +15.24% | 61.54% | 2.411 | 7.47% |

The 30-day sample contained only SHORT trades. This is regime-concentrated and is not evidence that the system is robust in both directions. The 15m 30-day sample had only 7 qualifying trades.

## Interpretation

- The previous 1.5 ATR stop / 2R target setting was not demonstrably optimal. In the 90-day 1h sample it lost 2.14% with PF 0.924.
- A 2 ATR stop materially improved this same sample: 2R target returned +10.27%, PF 1.438, with 19 SL / 16 TP / 5 time exits. 2.5R returned +12.40%, PF 1.508, but this is the best result from a small parameter grid and must not be treated as an optimized setting.
- The 1h timeframe is the more practical candidate in this run: it generated 40 trades; 15m produced only 23–24 and its results were less stable.
- Provisional baseline for the next untouched test: 1h, 2 ATR stop, 2R target, 72h time exit. This is a conservative research baseline, not a live-trading recommendation.

## Important fidelity and statistical limitations

This run is an exploratory reconstruction, not line-by-line TradingView/Pine parity. MTF MAs/RSI and HTMA were implemented from the supplied sources; the Supertrend direction logic uses supplied defaults; the AI Navigator direction was reconstructed from the earlier supplied-code description and has not been verified against the full Pine file in this workspace. The MTF indicator is a dashboard, so converting its multiple panels into one entry direction is a research interpretation. Funding is a proxy, not historical per-symbol funding. Drawdown is realized-equity drawdown and does not mark open positions to market. The 30-day slice is not an untouched holdout, and all its 1h trades were shorts. Do not promote this to live or semi-automatic trading.


## Additional robustness checks — all eligible events (not capped at 40)

A second pass removed the 40-trade cap and processed every eligible consensus transition in the same 90-day data window. This is a broader in-sample diagnostic, not an independent holdout.

| TF | Stop | Target | Trades | Final equity | Return | Win rate | PF | Max realized DD | Long / short |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1h | 2 ATR | 1.5R | 68 | $262.42 | +31.21% | 63.24% | 2.122 | 10.18% | 5 / 63 |
| 1h | 2 ATR | 2R | 63 | $247.74 | +23.87% | 52.38% | 1.705 | 11.49% | 5 / 58 |
| 1h | 2 ATR | 2.5R | 62 | $236.60 | +18.30% | 45.16% | 1.491 | 11.06% | 5 / 57 |
| 15m | 2 ATR | 1.5R | 23 | $206.23 | +3.12% | 52.17% | 1.230 | 5.26% | 4 / 19 |
| 15m | 2 ATR | 2R | 23 | $218.57 | +9.28% | 52.17% | 1.663 | 4.79% | 4 / 19 |
| 15m | 2 ATR | 2.5R | 23 | $223.46 | +11.73% | 47.83% | 1.744 | 5.45% | 4 / 19 |

### Transaction-cost stress test

The 1h all-event ledger was recalculated with total modeled fees plus funding multiplied by 1.5x and 2x. This holds the original trade sizes fixed, so it is a cost-sensitivity check rather than a full equity-path rerun.

| 1h policy | Base PF | PF at 1.5x costs | PF at 2x costs | Net PnL at 2x costs |
|---|---:|---:|---:|---:|
| 2 ATR / 1.5R | 2.122 | 1.997 | 1.880 | +$52.20 |
| 2 ATR / 2R | 1.705 | 1.603 | 1.508 | +$37.28 |
| 2 ATR / 2.5R | 1.491 | 1.406 | 1.327 | +$26.30 |

### What the additional check changes

- The broader 1h sample remains positive under the modeled costs, including a 2x cost stress. The strongest result in this historical window is 2 ATR / 1.5R, not 2 ATR / 2R.
- The 1h result is heavily short-biased: 63 of 68 trades for the 1.5R policy were shorts; only five were longs, and their combined net PnL was slightly negative. This is not proof of a symmetric long/short edge.
- The last 30-day segment also consisted entirely of shorts. The recent profit is therefore strongly exposed to the prevailing market regime.
- The 15m sample still has only 23 trades; it is too small to compare confidently with 1h.
- These all-event figures are in-sample and do not establish that the four Pine indicators are faithfully reproduced. The MTF dashboard-to-direction mapping and AI Navigator remain reconstructed rather than line-by-line verified.

## Current decision

**Research status: promising but not validated.** Do not deploy, connect to live execution, or resume Telegram alerts. The next meaningful gate is to obtain/verify all four exact Pine sources, reproduce their closed-bar outputs against TradingView on the same candles, then freeze the rules and test a genuinely untouched chronological holdout with both long and short coverage. If that parity/holdout gate fails, the apparent edge should be rejected rather than tuned further.


## Source-code audit update (2026-12-14)

A later audit recovered the full original Pine files for **MTF MAs & RSI Confluence** and **Hilbert Transform Moving Average [MarkitTick]** from the user's Library. This exposed additional fidelity gaps in the combined Python prototype:

- **MTF MAs & RSI Confluence is an indicator/dashboard, not a single binary entry signal.** It plots multiple timeframe EMA/SMA values and separately reports RSI regime, momentum, RSI-vs-MA, recent RSI/MA cross, and divergence. The prototype's EMA50/EMA200 + RSI>50 + RSI>SMA14 rule is only a heuristic interpretation; it is not a faithful implementation of a source-defined signal.
- **HTMA defaults and warm-up are explicit in the original source:** Fast Limit 0.5, Slow Limit 0.05, no smoothing, 50-bar warm-up, ATR 14, 2 ATR stop, and 1R/2R/3R targets. The source's direction is HTMA relative to its signal line, while its entry events are confirmed crossovers. The combined prototype did not enforce the 50-bar warm-up. It also used the state for consensus, not the indicator's own crossover entry event.
- The complete original **Supertrend Extensions [BOSWaves]** and **AI Trend Navigator [Zeiierman]** sources were not available in the recovered Library files during this audit. Their combined-test implementations therefore remain unverified reconstructions.

### Public-source recovery update (2026-12-14)

A follow-up source search recovered the complete 126-line Pine v5 **AI Trend Navigator [K-Neighbor]** implementation credited to Zeiierman from a public mirror of the TradingView script. The retrieved source confirms the defaults: PriceValue=hl2, maLen=5, TargetValue=Price Action, maLen_=5, K=3, smoothingPeriod=50, and windowSize=max(K,30). It also exposes the exact KNN neighbor-selection loop, prediction vote over the prior ten bars, WMA(3) smoothing, plotted WMA(5) KNN line, RMA(50) baseline, and alert conditions. This corrects the earlier statement that the AI source itself was unavailable; however, it does **not** establish that the Python prototype matches the exact code or the user's chart settings.

The official TradingView listing confirms **Supertrend Extensions [BOSWaves]** is open-source and documents its architecture and suggested baseline: ATR multiplier 5.0, ATR length 14, deviation size 2.7, deviation count 4. It is not a plain Supertrend direction-only indicator: it also projects range-scaled extension levels and captures volume at level crossings. The full Pine source text was not extracted in this audit, so exact implementation parity remains unverified.

Sources reviewed:
- AI Trend Navigator source mirror: https://forex-station.com/attach/file/3527425
- Official AI Trend Navigator description: https://www.zeiierman.com/indicators/ai-trend-navigator
- Official Supertrend Extensions TradingView page: https://www.tradingview.com/script/eRDuDQdy-Supertrend-Extensions-BOSWaves/

**Consequence:** the positive combined-test figures above remain exploratory diagnostics only and must not be presented as validated performance of the four original TradingView indicators. AI source recovery improves the audit but does not prove bar-by-bar parity; Supertrend full-source parity and the MTF direction-mapping rule remain unresolved. The current result is therefore **inconclusive / not yet validated**, not a pass. Next gate: port the recovered AI source literally, obtain/extract the full Supertrend Pine source, and compare all four indicators' closed-bar outputs against TradingView on identical candles before any new combined backtest.


## Literal AI Navigator source audit — implementation defect found (2026-12-14)

The complete Pine v5 source was inspected line by line from the public mirror (126 source lines). This inspection found a material behavior detail that the earlier high-level description missed:

- In the `knn(price)` function, the loop iterates over `j = 1..10`, but the `Pos_count` / `Neg_count` increment is nested inside the condition that replaces the current nearest index. That condition can succeed only when a new minimum distance is found. Consequently, the function does **not** accumulate ten neighbor votes; it records at most one vote, from the single closest prior bar, and returns +1 only when that bar's `c < o`; otherwise it returns -1. It is therefore not a conventional 10-neighbor majority classifier as the comments suggest.
- The source's classifier prediction is then smoothed with WMA(3). The plotted KNN line is WMA(5) of `knnMA`, compared with an RMA(50) baseline for crossover alerts. The separate `Knn Switch Up/Down` alerts use a one-bar slope-turn condition. These are distinct event definitions and must not be collapsed into one generic bullish/bearish state.
- The source's `green` and `red` background predicates are `prediction < 0.5` and `prediction > -0.5`; they overlap for intermediate smoothed values. The script's background/alert presentation therefore must be reproduced literally rather than interpreted as mutually exclusive colors.
- The mirror identifies the source as © Zeiierman and explicitly carries CC BY-NC-SA 4.0. This license is non-commercial and share-alike; do not copy the source into this repository or redistribute a modified source file. A clean-room behavioral implementation, if later required, needs a license review and must not reproduce the Pine text.

Source inspected: https://forex-station.com/attach/file/3527425 (Pine lines 43–169 in the page rendering).

## MTF direction rule — unresolved, not silently guessed

The user's MTF MAs & RSI Confluence file is a multi-panel dashboard, not a canonical long/short signal. It separately calculates moving-average structure, RSI regime (overbought / above 50 / below 50 / oversold), RSI momentum, RSI-vs-RSI-MA state, recent RSI-MA cross, and divergence. Any single directional flag is therefore a research rule, not a source-defined output. The previous EMA50/EMA200 + RSI>50 + RSI>SMA14 shortcut is not accepted as source parity. Before a combined run, freeze and label one explicit mapping, preserve the dashboard's separate component outputs in the trade ledger, and report the effect of requiring vs. not requiring recent-cross/divergence confirmation. No tuning against the holdout.

## Supertrend source retrieval status

The official TradingView page is explicitly marked open-source and its public description confirms the 100-bar SMA(high-low) deviation spacing, ATR-scaled Supertrend flip engine, volume-at-crossing labels, and 200-bar volume-standard-deviation candle intensity. However, the page's source-code pane did not yield the actual Pine text through the accessible public page/search rendering in this pass. This is a retrieval limitation, not evidence that the code is private. Do not substitute a generic `ta.supertrend()` implementation and call it exact parity.

## Gate decision after this stage

- AI source: recovered and line-audited; a source-level classifier behavior defect has been documented. Python parity has **not** been run yet.
- MTF source: recovered; no canonical single direction exists, so a test mapping still needs to be explicitly specified.
- HTMA source: recovered; exact warm-up and confirmed-cross behavior must be implemented in the isolated parity harness.
- Supertrend Extensions source: official open-source page and architecture verified; full Pine text still not extracted.
- Combined four-indicator backtest: **blocked** until the above are resolved and closed-bar values can be compared on identical candles. The prior positive results remain exploratory only.

No production code, live trading, or Telegram workflow was changed.


## Execution attempt — source/parity gate and backtest decision (2026-12-14)

This pass rechecked the exact MTF source in the Library and the official Supertrend Extensions publication.

### MTF source recovered and inspected
The original `MTF MAs & RSI Confluence` v1.6.1 Pine v6 file is present in the Library (58,569 bytes; MPL-2.0). It is a visualization/dashboard with independently configurable EMA/SMA timeframe rows and RSI dashboard components. It does not define one combined binary long/short signal. Therefore a four-way "all indicators aligned" test cannot honestly claim source-defined MTF direction. Any mapping must be a separately declared research rule and must preserve the individual dashboard fields.

### Supertrend Extensions — exact source still unavailable in this execution environment
The official TradingView publication is confirmed open-source and its full descriptive specification is visible, including:
- Supertrend flips on a close through the opposing trailing band;
- extension spacing = SMA(high-low, 100) multiplied by deviation size;
- levels are projected from the flip close and reset at the next flip;
- level crossings record crossing-bar volume;
- volume intensity uses rolling standard deviation over 200 bars;
- suggested inputs: ATR multiplier 5.0, ATR length 14, deviation size 2.7, deviation count 4.

However, the accessible publication rendering exposes only the description and a "Source code" UI control; it does not expose the Pine source text. No TradingView source-code connector/action is available in the connected tool set in this session. The description is not sufficient to reconstruct exact band initialization, ATR smoothing, trailing-band recurrence, and edge-case behavior. A generic Supertrend substitution would not satisfy the user's request for exact source parity.

### Candle-data availability
The Library contains the 29-symbol, 90-day XT OHLCV research JSON (`htma_markittick_report.json`, approximately 28 MB) and its HTMA summary. The existing GitHub Actions artifact inspected for Run #58 is an unrelated SMC/Ichimoku artifact, not the four-indicator OHLCV dataset. The HTMA JSON includes the source candle data and metadata, but availability of candles does not solve the missing Supertrend source and missing TradingView reference outputs.

### Decision — do not run a misleading combined backtest
A fresh combined backtest was **not run**. The two remaining validity gates are:
1. obtain the actual Pine source for Supertrend Extensions (not its prose description); and
2. define/freeze the MTF dashboard-to-direction mapping as a clearly labeled research rule, then compare closed-bar values against TradingView on identical candles.

The prior combined results in this report remain exploratory and are not validated performance of the four original indicators. No parameter optimization, production change, live order, or Telegram send was performed.

### Required input to unblock exact parity
The shortest route is for the user to export/copy the Supertrend Extensions Pine source from TradingView's Source code pane (open the script on chart, choose Source code, copy the complete script) and provide a TradingView export of its plotted series for a shared symbol/timeframe/date slice. Without those reference values, no bar-by-bar TradingView parity claim can be made.


## User-provided Supertrend Extensions source and combined-test readiness (2026-12-14)

The user supplied the complete BOSWaves Pine v6 source in chat, under MPL-2.0. This removes the previous source-access blocker. The exact source logic is now available for a faithful port:

- ATR: `ta.atr(14)` (Pine RMA-based ATR), raw bands `hl2 ± ATR*5.0`.
- Trailing lower band: retain max(previous lower, raw lower) while previous close is above previous lower; otherwise reset to raw lower.
- Trailing upper band: retain min(previous upper, raw upper) while previous close is below previous upper; otherwise reset to raw upper.
- Trend state initializes at 0; close above trailUpper sets +1; close below trailLower sets -1. Flip is a state change only after prior trend was nonzero.
- Deviation distance: `SMA(high-low,100)*2.7`; levels are visual targets only and do not define entries/exits.
- Volume normalization and candle colors are visual only; they do not alter trend direction.
- All signal evaluation must occur on completed candles; no intrabar flip is credited.

### Frozen MTF research mapping (explicit proxy, not a signal defined by the indicator author)
Because the MTF script is a dashboard rather than a single combined trade signal, the test rule is frozen as follows:
- MA regime: on both 1H and 4H, EMA50 > EMA200 for LONG; EMA50 < EMA200 for SHORT.
- RSI confluence: on both 1H and 4H, RSI(14) > 50 and RSI(14) > SMA(RSI,14) for LONG; RSI(14) < 50 and RSI(14) < SMA(RSI,14) for SHORT.
- Mixed/neutral states reject the setup.
- The MTF component agrees only if all four checks (1H MA, 4H MA, 1H RSI, 4H RSI) point the same way.
This is a transparent research mapping of the dashboard's MA and RSI fields, not a claim that the published indicator itself emits that binary signal. RSI regime/momentum/MA definitions in the source are preserved as dashboard components.

### Data audit — why the four-way backtest still cannot be calculated from the currently available artifact
The only materialized 28 MB JSON artifact available in the Library is named `htma_markittick_report.json`. It contains:
- metadata and coverage counts for 116 symbol/timeframe series;
- already-computed HTMA trade records (entry/exit, direction, stop/targets, terminal R);
- no OHLCV candle arrays.

A direct inspection of its top-level structure confirms that candle rows are not included. Therefore it is impossible to compute Supertrend, AI Trend Navigator, MTF EMA/RSI states, or bar-by-bar four-way confluence from this artifact. Filtering HTMA trades using later trend labels would be invalid and would introduce look-ahead. The earlier Run #58 GitHub artifact is unrelated SMC/Ichimoku output and is not a substitute.

### Current outcome
- BOSWaves source blocker: **resolved** by the user's pasted source.
- MTF directional rule: **frozen** above as an explicit research proxy.
- Four-indicator bar-by-bar parity: **not established**; no TradingView exported indicator series are present.
- Combined backtest: **not run**, because the raw OHLCV arrays are absent from the available artifact. No performance figures are fabricated or inferred from HTMA-only trades.
- Required data to proceed: raw OHLCV candle files (or a downloadable archive) for the same 29 symbols and 5m/15m/1h/4h windows. The source candles must include timestamp, open, high, low, close, and volume. Then run source-faithful implementations, chronological 60d/30d split, close-only signals, costs/funding, stop-first ambiguous-bar handling, and separate long/short statistics.

No production strategy, live trading, or Telegram behavior was changed.
