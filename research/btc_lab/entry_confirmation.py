"""Closed-candle confirmation gate for isolated BTC research.

The gate never sends orders. It returns ENTRY_READY only after a directional
15m close-confirmation and an exact next-open Binance USD-M Mark Price bar.
"""
from __future__ import annotations

import math

from research.btc_lab.mark_price_execution_replay import make_structure_plan

BAR_15M_MS = 15 * 60_000
MARK_SOURCE = "binance_usdm_mark_price"
SYMBOL = "BTCUSDT"


def _validate_candle_15m(row):
    try:
        open_time = int(row["open_time_ms"])
        close_time = int(row["close_time_ms"])
        open_price, high, low, close = (
            float(row[key]) for key in ("open", "high", "low", "close")
        )
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError("15m candle requires timestamps and numeric OHLC") from exc
    if (
        row.get("symbol") != SYMBOL
        or row.get("source") != "binance_usdm"
        or row.get("interval") != "15m"
        or open_time < 0
        or open_time % BAR_15M_MS != 0
        or close_time != open_time + BAR_15M_MS - 1
        or not all(math.isfinite(value) and value > 0 for value in (open_price, high, low, close))
        or high < max(open_price, close, low)
        or low > min(open_price, close, high)
    ):
        raise ValueError("invalid 15m candle boundaries or OHLC")
    return open_time, close_time, open_price, high, low, close


def evaluate_entry_confirmation(
    candles_15m,
    *,
    setup_index,
    side,
    lookback=4,
    max_wait_bars=4,
):
    """Evaluate a setup using only fully closed 15m candles after its close.

    Confirmation:
      LONG  = bullish candle close above the prior lookback highs.
      SHORT = bearish candle close below the prior lookback lows.

    Invalidation:
      LONG  = bearish close below the prior lookback lows.
      SHORT = bullish close above the prior lookback highs.

    A gap in the required observation window blocks the setup. If fewer than
    max_wait_bars have elapsed and no decision exists, the result is WAITING.
    """
    side = str(side).upper()
    if side not in ("LONG", "SHORT"):
        raise ValueError("side must be LONG or SHORT")
    if not isinstance(setup_index, int) or setup_index < 0 or setup_index >= len(candles_15m):
        raise ValueError("setup_index is outside the candle list")
    if not isinstance(lookback, int) or lookback < 2:
        raise ValueError("lookback must be an integer >= 2")
    if not isinstance(max_wait_bars, int) or max_wait_bars < 1:
        raise ValueError("max_wait_bars must be an integer >= 1")
    if setup_index < lookback - 1:
        return {"status": "INSUFFICIENT_HISTORY", "side": side}

    _, setup_close, *_ = _validate_candle_15m(candles_15m[setup_index])
    available = min(max_wait_bars, len(candles_15m) - setup_index - 1)
    if available <= 0:
        return {
            "status": "WAITING",
            "side": side,
            "setup_close_time_ms": setup_close,
            "bars_elapsed": 0,
            "bars_remaining": max_wait_bars,
        }

    for offset in range(1, available + 1):
        index = setup_index + offset
        previous = candles_15m[index - 1]
        current = candles_15m[index]
        prev_open, prev_close, *_ = _validate_candle_15m(previous)
        cur_open, cur_close, open_price, _, _, close_price = _validate_candle_15m(current)

        # Check all bars used to construct the breakout range. Do not bridge gaps.
        first = index - lookback
        prior_rows = candles_15m[first:index]
        if len(prior_rows) != lookback:
            return {"status": "INSUFFICIENT_HISTORY", "side": side}
        for left, right in zip(prior_rows, prior_rows[1:]):
            left_open, left_close, *_ = _validate_candle_15m(left)
            right_open, _, *_ = _validate_candle_15m(right)
            if right_open != left_close + 1:
                return {
                    "status": "DATA_GAP",
                    "side": side,
                    "gap_after_close_time_ms": left_close,
                    "next_open_time_ms": right_open,
                }
        if cur_open != prev_close + 1:
            return {
                "status": "DATA_GAP",
                "side": side,
                "gap_after_close_time_ms": prev_close,
                "next_open_time_ms": cur_open,
            }
        if cur_open <= setup_close:
            return {"status": "INVALID_TIMESTAMP_ORDER", "side": side}

        prior_high = max(float(row["high"]) for row in prior_rows)
        prior_low = min(float(row["low"]) for row in prior_rows)
        bullish = close_price > open_price
        bearish = close_price < open_price

        if side == "LONG":
            if bearish and close_price < prior_low:
                return {
                    "status": "INVALIDATED",
                    "side": side,
                    "confirmation_index": index,
                    "confirmation_close_time_ms": cur_close,
                    "invalidation_level": prior_low,
                    "bars_elapsed": offset,
                }
            if bullish and close_price > prior_high:
                return {
                    "status": "CONFIRMED",
                    "side": side,
                    "confirmation_index": index,
                    "confirmation_close_time_ms": cur_close,
                    "trigger_level": prior_high,
                    "confirmation_close": close_price,
                    "bars_elapsed": offset,
                }
        else:
            if bullish and close_price > prior_high:
                return {
                    "status": "INVALIDATED",
                    "side": side,
                    "confirmation_index": index,
                    "confirmation_close_time_ms": cur_close,
                    "invalidation_level": prior_high,
                    "bars_elapsed": offset,
                }
            if bearish and close_price < prior_low:
                return {
                    "status": "CONFIRMED",
                    "side": side,
                    "confirmation_index": index,
                    "confirmation_close_time_ms": cur_close,
                    "trigger_level": prior_low,
                    "confirmation_close": close_price,
                    "bars_elapsed": offset,
                }

    if available < max_wait_bars:
        return {
            "status": "WAITING",
            "side": side,
            "setup_close_time_ms": setup_close,
            "bars_elapsed": available,
            "bars_remaining": max_wait_bars - available,
        }
    return {
        "status": "EXPIRED",
        "side": side,
        "setup_close_time_ms": setup_close,
        "bars_elapsed": available,
    }


def authorize_mark_price_entry(
    candles_15m,
    mark_price_15m,
    *,
    setup_index,
    side,
    lookback=4,
    max_wait_bars=4,
    history_1h=None,
    atr_1h=None,
    atr_buffer=0.25,
):
    """Return ENTRY_READY only when confirmation, Mark Price and a valid stop exist.

    This is a research authorization record, not an exchange order and not a
    substitute for position sizing, account checks, or human risk controls.
    """
    confirmation = evaluate_entry_confirmation(
        candles_15m,
        setup_index=setup_index,
        side=side,
        lookback=lookback,
        max_wait_bars=max_wait_bars,
    )
    if confirmation["status"] != "CONFIRMED":
        return {
            **confirmation,
            "authorization": "BLOCKED",
            "trade_entry_authorized": False,
            "order_submitted": False,
        }

    expected_open = int(confirmation["confirmation_close_time_ms"]) + 1
    seen_times = []
    for row in mark_price_15m:
        try:
            open_time = int(row["open_time_ms"])
            close_time = int(row["close_time_ms"])
            prices = tuple(float(row[key]) for key in ("open", "high", "low", "close"))
        except (KeyError, TypeError, ValueError, OverflowError):
            return {
                **confirmation,
                "status": "INVALID_MARK_PRICE_DATA",
                "authorization": "BLOCKED",
                "trade_entry_authorized": False,
                "order_submitted": False,
            }
        if (
            row.get("symbol") != SYMBOL
            or row.get("source") != MARK_SOURCE
            or row.get("interval") != "15m"
            or close_time != open_time + BAR_15M_MS - 1
            or not all(math.isfinite(value) and value > 0 for value in prices)
            or prices[1] < max(prices[0], prices[3], prices[2])
            or prices[2] > min(prices[0], prices[3], prices[1])
        ):
            return {
                **confirmation,
                "status": "INVALID_MARK_PRICE_DATA",
                "authorization": "BLOCKED",
                "trade_entry_authorized": False,
                "order_submitted": False,
            }
        seen_times.append(open_time)

    if seen_times != sorted(set(seen_times)):
        return {
            **confirmation,
            "status": "INVALID_MARK_PRICE_ORDER",
            "authorization": "BLOCKED",
            "trade_entry_authorized": False,
            "order_submitted": False,
        }

    match = next(
        (row for row in mark_price_15m if int(row["open_time_ms"]) == expected_open),
        None,
    )
    if match is None:
        return {
            **confirmation,
            "status": "MISSING_ENTRY_MARK_PRICE",
            "expected_entry_open_time_ms": expected_open,
            "authorization": "BLOCKED",
            "trade_entry_authorized": False,
            "order_submitted": False,
        }

    if not history_1h or atr_1h is None:
        return {
            **confirmation,
            "status": "MISSING_STRUCTURE_STOP_INPUT",
            "authorization": "BLOCKED",
            "trade_entry_authorized": False,
            "order_submitted": False,
        }
    try:
        history_close_times = [int(row["close_time_ms"]) for row in history_1h]
        atr_value = float(atr_1h)
        buffer_value = float(atr_buffer)
    except (KeyError, TypeError, ValueError, OverflowError):
        return {
            **confirmation,
            "status": "INVALID_STRUCTURE_STOP_INPUT",
            "authorization": "BLOCKED",
            "trade_entry_authorized": False,
            "order_submitted": False,
        }
    try:
        last_history_atr = float(history_1h[-1]["atr14"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return {
            **confirmation,
            "status": "INVALID_STRUCTURE_STOP_INPUT",
            "authorization": "BLOCKED",
            "trade_entry_authorized": False,
            "order_submitted": False,
        }
    if (
        not math.isfinite(atr_value)
        or atr_value <= 0
        or not math.isfinite(buffer_value)
        or buffer_value < 0
        or not math.isfinite(last_history_atr)
        or last_history_atr <= 0
        or not math.isclose(atr_value, last_history_atr, rel_tol=1e-9, abs_tol=1e-9)
    ):
        return {
            **confirmation,
            "status": "INVALID_STRUCTURE_STOP_INPUT",
            "authorization": "BLOCKED",
            "trade_entry_authorized": False,
            "order_submitted": False,
        }
    if any(close_time > int(confirmation["confirmation_close_time_ms"]) for close_time in history_close_times):
        return {
            **confirmation,
            "status": "LOOKAHEAD_STRUCTURE_DATA",
            "authorization": "BLOCKED",
            "trade_entry_authorized": False,
            "order_submitted": False,
        }
    if any(
        close_time % (60 * 60_000) != 60 * 60_000 - 1
        for close_time in history_close_times
    ):
        return {
            **confirmation,
            "status": "INVALID_STRUCTURE_STOP_INPUT",
            "authorization": "BLOCKED",
            "trade_entry_authorized": False,
            "order_submitted": False,
        }
    if any(
        current - previous != 60 * 60_000
        for previous, current in zip(history_close_times, history_close_times[1:])
    ):
        return {
            **confirmation,
            "status": "STRUCTURE_DATA_GAP",
            "authorization": "BLOCKED",
            "trade_entry_authorized": False,
            "order_submitted": False,
        }

    risk_plan = make_structure_plan(
        history_1h,
        float(match["open"]),
        side,
        atr_value,
        buffer_value,
    )
    if risk_plan is None:
        return {
            **confirmation,
            "status": "NO_VALID_STRUCTURE_STOP",
            "authorization": "BLOCKED",
            "trade_entry_authorized": False,
            "order_submitted": False,
        }

    return {
        **confirmation,
        "risk_plan": risk_plan,
        "status": "ENTRY_READY",
        "authorization": "RESEARCH_ONLY",
        "trade_entry_authorized": True,
        "order_submitted": False,
        "entry_source": MARK_SOURCE,
        "entry_open_time_ms": expected_open,
        "entry_mark_price": float(match["open"]),
    }
