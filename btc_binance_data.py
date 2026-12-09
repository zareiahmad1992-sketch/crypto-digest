"""Read-only BTCUSDT USD-M futures candle downloader and archive helpers."""
from __future__ import annotations

import csv
import math
import os
import tempfile
import time
from pathlib import Path

import requests


BINANCE_USDM_KLINES_URL = "https://fapi.binance.com/fapi/v1/klines"
SYMBOL = "BTCUSDT"
INTERVAL_MS = {"15m": 15 * 60_000, "1h": 60 * 60_000, "4h": 4 * 60 * 60_000}
CSV_FIELDS = (
    "symbol", "source", "interval", "open_time_ms", "close_time_ms",
    "open", "high", "low", "close", "volume",
)


def _validate_interval(interval: str) -> int:
    if interval not in INTERVAL_MS:
        raise ValueError("interval must be one of: 15m, 1h, 4h")
    return INTERVAL_MS[interval]


def parse_binance_kline_rows(rows, interval: str, *, now_ms: int | None = None):
    """Normalize Binance's 12-field kline tuples; exclude candles not yet closed."""
    interval_ms = _validate_interval(interval)
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    if not isinstance(rows, list):
        raise ValueError("Binance kline response must be a list")

    parsed = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 7:
            raise ValueError("malformed Binance kline row")
        try:
            open_time = int(row[0])
            open_price, high, low, close, volume = map(float, row[1:6])
            close_time = int(row[6])
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("Binance kline row contains invalid numeric fields") from exc

        values = (open_price, high, low, close, volume)
        if (open_time < 0 or close_time < open_time
                or close_time >= open_time + interval_ms
                or not all(math.isfinite(value) for value in values)
                or min(open_price, high, low, close) <= 0 or volume < 0
                or high < max(open_price, close, low)
                or low > min(open_price, close, high)):
            raise ValueError("Binance kline row violates OHLCV constraints")

        # Binance close time is inclusive (e.g. interval end minus 1 ms).
        if close_time >= now_ms:
            continue
        parsed.append({
            "symbol": SYMBOL,
            "source": "binance_usdm",
            "interval": interval,
            "open_time_ms": open_time,
            "close_time_ms": close_time,
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        })

    timestamps = [item["open_time_ms"] for item in parsed]
    if timestamps != sorted(set(timestamps)):
        raise ValueError("Binance klines must be strictly ordered without duplicates")
    return parsed


def validate_candle_sequence(candles, interval: str):
    interval_ms = _validate_interval(interval)
    if not candles:
        raise ValueError("candle sequence is empty")
    previous = None
    for candle in candles:
        if candle.get("symbol") != SYMBOL or candle.get("source") != "binance_usdm":
            raise ValueError("candle source/symbol mismatch; do not mix exchanges")
        if candle.get("interval") != interval:
            raise ValueError("mixed candle intervals are not allowed")
        timestamp = int(candle["open_time_ms"])
        if previous is not None and timestamp - previous != interval_ms:
            raise ValueError("candle sequence contains a duplicate, disorder or time gap")
        previous = timestamp
    return True


def fetch_binance_history(
    interval: str,
    *,
    start_time_ms: int,
    end_time_ms: int | None = None,
    limit: int = 1000,
    now_ms: int | None = None,
    request_get=None,
):
    """Fetch a closed, paginated BTCUSDT USD-M kline history (public endpoint)."""
    interval_ms = _validate_interval(interval)
    start_time_ms = int(start_time_ms)
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    end_time_ms = now_ms if end_time_ms is None else int(end_time_ms)
    if start_time_ms < 0 or end_time_ms < start_time_ms:
        raise ValueError("invalid start/end timestamp range")
    if not 1 <= int(limit) <= 1500:
        raise ValueError("limit must be between 1 and 1500")

    get = request_get or requests.get
    cursor = start_time_ms
    collected = []
    while cursor <= end_time_ms:
        params = {
            "symbol": SYMBOL,
            "interval": interval,
            "startTime": cursor,
            "endTime": end_time_ms,
            "limit": int(limit),
        }
        response = get(BINANCE_USDM_KLINES_URL, params=params, timeout=15)
        response.raise_for_status()
        raw_rows = response.json()
        if not isinstance(raw_rows, list):
            raise ValueError("Binance returned a non-list kline response")
        if not raw_rows:
            break

        page = parse_binance_kline_rows(raw_rows, interval, now_ms=now_ms)
        collected.extend(
            item for item in page
            if start_time_ms <= item["open_time_ms"] <= end_time_ms
        )
        try:
            last_open_time = max(int(row[0]) for row in raw_rows)
        except (TypeError, ValueError, IndexError) as exc:
            raise ValueError("Binance page has no valid open timestamp") from exc
        next_cursor = last_open_time + interval_ms
        if next_cursor <= cursor:
            raise ValueError("Binance pagination did not advance")
        if len(raw_rows) < int(limit):
            break
        cursor = next_cursor

    # API pages must be chronological and non-overlapping. Do not silently fill gaps.
    validate_candle_sequence(collected, interval)
    return collected


def save_candles_csv(path, candles, interval: str):
    """Atomically save one exchange/interval-specific archive file."""
    validate_candle_sequence(candles, interval)
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=destination.name + ".", suffix=".tmp", dir=str(destination.parent)
    )
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
            writer.writeheader()
            writer.writerows(candles)
        os.replace(temp_name, destination)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise
    return destination


def load_candles_csv(path, interval: str):
    with Path(path).open(newline="", encoding="utf-8") as handle:
        candles = []
        for row in csv.DictReader(handle):
            candles.append({
                "symbol": row["symbol"],
                "source": row["source"],
                "interval": row["interval"],
                "open_time_ms": int(row["open_time_ms"]),
                "close_time_ms": int(row["close_time_ms"]),
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row["volume"]),
            })
    validate_candle_sequence(candles, interval)
    return candles
