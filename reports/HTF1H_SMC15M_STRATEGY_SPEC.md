# XT USDT-M — 1H OB Pullback / 15m Ichimoku-BOS / Fibonacci Extension

Status: research-only; no live execution.  
Evaluation: 360-day retrospective, chronological 60/40 Train/OOS. Holdout is not accessed.

## 1. Frozen cohort

The exact 15-symbol cohort is frozen before the test:

- Frozen large-cap cohort: `btc_usdt`, `eth_usdt`, `sol_usdt`, `bnb_usdt`, `xrp_usdt`, `ada_usdt`, `ltc_usdt`, `doge_usdt`, `link_usdt`, `avax_usdt`, `bch_usdt`, `trx_usdt`, `dot_usdt`, `uni_usdt`, `xlm_usdt`.
- Selection is ex ante: major assets with large market capitalization and sustained liquidity, active XT USDT-M perpetual contracts, and established trading history. Selection is not based on strategy performance or OOS results.
- A symbol is fully eligible only if at least 90% of expected 15m bars across the requested 360-day window are present and data reach within 10% of both window boundaries. Ineligible symbols are reported; no replacement is made after results are observed.

No symbol is dropped or replaced after seeing results. The exact cohort is frozen for reproducibility. Current XT listing availability is not proof of historical listing continuity.

## 2. Data clock and leakage controls

- Input is XT USDT-M 15m public futures OHLCV.
- 1H bars are built only from exactly four consecutive 15m bars; incomplete or duplicated hour groups are rejected.
- All indicators and pivots use closed candles only.
- A 1H OB becomes available only after the final displacement/BOS 1H candle has closed. No 15m candle timestamped before that availability time can count as its retest.
- A 15m pullback touch must occur on a closed candle strictly before the BOS signal candle.
- BOS is evaluated at the close of the signal candle; entry is the next 15m candle open.
- Confirmed swing pivots use two left and two right candles; they become usable only after both right-side candles have closed.
- Ichimoku Tenkan/Kijun use current closed candles. Senkou A/B for the current plotted cloud use source values from 26 candles earlier. Chikou is not used.
- ATR(14) is explicitly defined in this experiment as the arithmetic mean of the last 14 closed true ranges (TR), including the current closed bar. This fixed convention is used consistently for both timeframes.

## 3. 1H Ichimoku regime

- LONG: latest closed 1H close is above the correctly aligned Kumo.
- SHORT: latest closed 1H close is below the correctly aligned Kumo.
- A confirmed directional cloud exit is accepted only with matching Span A/B polarity.
- No Chikou confirmation and no legacy crossover filter are required.
- If neither direction qualifies, no setup is created.

## 4. 1H Order Block definition

- Search the latest 40 closed 1H candles (within the specified 30–50 candle window).
- Bullish OB: the final bearish candle immediately before at least two consecutive bullish impulse candles.
- Bearish OB: the final bullish candle immediately before at least two consecutive bearish impulse candles.
- Sum of impulse candle real bodies must be strictly greater than 1.8 × ATR(14).
- The final impulse candle must close through the latest swing high (LONG) or swing low (SHORT) that was already confirmed before the impulse began.
- Zone uses the full high-low range of the opposite candle (not its body).
- The zone is knowable only after the impulse/BOS 1H candle closes.
- Track first touch. The OB expires only if a touch has occurred and a later 1H candle closes completely through its distal edge: below OB low for bullish OB, above OB high for bearish OB.
- This is a deterministic OHLC price-action proxy, not evidence of actual institutional resting orders.

## 5. 15m pullback and entry

A valid entry requires all of the following in sequence:

1. At least one closed 15m candle after OB availability overlaps the 1H OB zone.
2. A later closed 15m candle makes a local BOS:
   - LONG: close crosses above the latest already-confirmed local 15m swing high.
   - SHORT: close crosses below the latest already-confirmed local 15m swing low.
3. Signal candle volume is at least 1.1 × the mean volume of the preceding 20 closed 15m candles (signal candle excluded from the baseline).
4. 15m Ichimoku momentum:
   - LONG: Tenkan > Kijun and close > Kijun.
   - SHORT: Tenkan < Kijun and close < Kijun.
   - Price is not required to be outside the 15m Kumo.
5. Entry is the next 15m candle open.
6. Distance from entry to the near edge of the OB (upper edge for LONG, lower edge for SHORT) is at most 0.5 × ATR(14) on 15m.

## 6. 1H trendline, support/resistance and structural stop

- Use only 1H swing pivots confirmed by two right-side closed candles.
- LONG requires the latest two confirmed swing lows to form a rising support trendline; the latest closed 1H candle must close above the trendline's projected value.
- SHORT requires the latest two confirmed swing highs to form a falling resistance trendline; the latest closed 1H candle must close below the projected value.
- If the required trendline or directional support/resistance pivot is unavailable, reject the setup.
- LONG: `SL = min(OB_low, latest_confirmed_1H_support) - 0.25 × ATR(14)_1H`.
- SHORT: `SL = max(OB_high, latest_confirmed_1H_resistance) + 0.25 × ATR(14)_1H`.
- Reject if stop distance is outside the inclusive 0.8%–3.5% of entry.
- Trendline projection and S/R pivots are recomputed from closed candles only; no future pivot is used.

## 7. Fibonacci extension anchors and targets

The Fibonacci impulse is the move that created the OB:

- LONG: start = low of the bullish OB candle; end = highest high of the displacement candles.
- SHORT: start = high of the bearish OB candle; end = lowest low of the displacement candles.
- Targets are extensions beyond the impulse end:
  - TP1 = 1.382, close 50%.
  - TP2 = 1.500, close 25%.
  - TP3 = 1.618, close final 25%.
- LONG targets must be strictly ascending and above entry; SHORT targets strictly descending and below entry. Otherwise reject.
- Net reward to TP1 after round-trip taker fees and slippage must be at least 1.1R.
- To keep the 1.0x and 1.5x cost comparisons on the same candidate stream, the pre-entry gate is applied conservatively at 1.5x costs. Both cost scenarios then simulate the same signals.

## 8. Backtest and portfolio accounting

- Simulate 1.0x and 1.5x cost scenarios.
- Include XT taker fee schedule, two-sided slippage reserve, and timestamped historical funding where coverage is complete; configured funding reserve otherwise.
- Use 50% / 25% / 25% exits, fee-adjusted break-even stop after TP1, max hold 48 hours, and conservative stop-first OHLC ordering.
- Report Train, uncapped OOS, and OOS portfolio after event-driven position and directional correlation caps. Correlation threshold is 0.82.
- Per-symbol table: OOS trades, win rate, net expectancy, PF, max drawdown, average total cost, Pass/Fail.
- Portfolio gate is checked independently at both cost levels. A symbol passes only if it has at least 30 OOS trades, positive net expectancy and PF >=1.20 under both cost scenarios. Prefer at least 100 trades before considering any forward validation.
- The retrospective OOS segment is not an untouched holdout. No parameter/symbol selection is permitted from it, and no live/automatic execution is enabled.

## 9. Known limitations

- Current XT listings can create survivorship bias; delisted historical contracts are not reconstructed.
- Historical spread/depth, queue position and actual fills are unavailable; slippage is modeled.
- The OB detector is a mechanical OHLC proxy.
- A passing retrospective OOS would still require frozen rules and a separate future holdout/paper sample.
