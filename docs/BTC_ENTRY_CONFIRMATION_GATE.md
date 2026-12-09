# BTC 15m Entry Confirmation Gate

**Purpose:** A directional setup is not an entry. It must pass a closed-candle confirmation gate before the research engine marks an entry as ready.

## Isolation
- Research-only files on `lab/btc-direction-candidate-sweep`.
- No production, Telegram, order-routing, or main-branch changes.
- The gate never submits an exchange order. `ENTRY_READY` is an internal research authorization only.

## Frozen confirmation rule
1. The existing candidate engine emits a LONG or SHORT setup only after the relevant 1h/4h source candles are closed.
2. Starting strictly after the setup 15m candle closes, inspect at most four subsequent **closed** 15m Last Price candles.
3. LONG confirms only on a bullish candle whose close is above the highest high of the preceding four closed 15m candles.
4. SHORT confirms only on a bearish candle whose close is below the lowest low of the preceding four closed 15m candles.
5. Before confirmation, an opposite-direction close-break of the preceding four-bar range invalidates the setup.
6. A setup with no confirmation after four closed bars expires. When fewer than four post-setup bars are available, its state remains `WAITING`.
7. Any missing 15m interval in the observation window blocks the setup as `DATA_GAP`. No bars are interpolated.

## Entry authorization
- After confirmation, the only acceptable entry reference is the first Binance USD-M Mark Price 15m bar whose open timestamp is exactly one millisecond after the confirmation candle close timestamp.
- The entry tool verifies `symbol=BTCUSDT`, `source=binance_usdm_mark_price`, `interval=15m`, candle boundaries, valid OHLC, sorted timestamps and exact entry timestamp.
- Missing or mismatched Mark Price data blocks authorization. Last Price is never substituted.
- Before `ENTRY_READY`, the gate requires a non-empty 1h structure history and positive ATR(1h). Every supplied 1h close time must be at or before the confirmation close, and the supplied history must have no 1h timestamp gaps.
- The existing confirmed-swing stop rule is then applied at the exact Mark Price entry: nearest confirmed 1h swing +/- 0.25 × ATR(1h). If no valid stop can be built, entry is blocked. The result includes structural stop and 1R/2R/3R targets.
- `ENTRY_READY` therefore means confirmation + exact Mark Price entry + valid structural stop/targets are present. It still returns `order_submitted=false`.

## States
`WAITING`, `CONFIRMED`, `INVALIDATED`, `EXPIRED`, `DATA_GAP`, `INSUFFICIENT_HISTORY`, `MISSING_ENTRY_MARK_PRICE`, `INVALID_MARK_PRICE_DATA`, `INVALID_MARK_PRICE_ORDER`, `MISSING_STRUCTURE_STOP_INPUT`, `INVALID_STRUCTURE_STOP_INPUT`, `LOOKAHEAD_STRUCTURE_DATA`, `STRUCTURE_DATA_GAP`, `NO_VALID_STRUCTURE_STOP`, `ENTRY_READY`.


## Developer usage

The caller must pass the setup candle index, the closed BTCUSDT Last Price 15m sequence, the closed 1h structure rows, and the matching closed ATR(1h):

```python
from research.btc_lab.entry_confirmation import authorize_mark_price_entry

decision = authorize_mark_price_entry(
    candles_15m=closed_last_price_15m,
    mark_price_15m=mark_price_15m,
    setup_index=setup_candle_index,
    side=setup_side,  # LONG or SHORT
    history_1h=closed_hourly_history,
    atr_1h=closed_hourly_history[-1]["atr14"],
)

if decision["status"] == "ENTRY_READY":
    # Use returned entry_mark_price, risk_plan.stop_loss and targets
    # for the next account/risk checks. This tool does not place an order.
    pass
```

## Validation
Run:
```bash
python -m unittest discover -s tests -p 'test_btc_entry_confirmation.py' -v
```

The test suite covers long/short confirmation, wick-only false confirmation, invalidation, expiry, waiting state, gap rejection, missing Mark Price, and prevention of Last Price substitution.

## Important research caveat
The prior three-year candidate/Mark Price study was NO-GO after assumed fees and slippage. This confirmation gate is an execution-quality filter to test, not evidence that the underlying strategy has positive expectancy. It must be evaluated prospectively on genuinely new data before any live-use decision. Position sizing, account limits, funding, spread, actual fills, and liquidation checks remain separate mandatory gates.

- Last Price metadata is mandatory and exact: BTCUSDT / binance_usdm / 15m. Mark Price metadata is mandatory and exact: BTCUSDT / binance_usdm_mark_price / 15m. Both OHLC inputs require finite positive prices and exact interval boundaries.
- The 1h structure sequence must have continuous hourly close timestamps, use only closes no later than the 15m confirmation close, and the supplied ATR must exactly match the last row's closed ATR(14).

- Future 1h data is classified as `LOOKAHEAD_STRUCTURE_DATA` before checks for hourly alignment or continuity, so look-ahead is explicitly reported and always blocks the entry.
