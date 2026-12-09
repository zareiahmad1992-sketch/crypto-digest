"""Read-only Deribit BTC DVOL history adapter.

Deribit's API response examples can use fractional values (e.g. 0.75), while
the production feed may return percentage-point values (e.g. 37.63). This
adapter accepts both encodings per candle and normalizes every output to percent.
"""
from __future__ import annotations

import csv
import math
import os
import tempfile
import time
from pathlib import Path

import requests


DERIBIT_DVOL_URL = "https://www.deribit.com/api/v2/public/get_volatility_index_data"
RESOLUTION_MS = {
    "60": 60_000,
    "3600": 60 * 60_000,
    "43200": 12 * 60 * 60_000,
    "1D": 24 * 60 * 60_000,
}
CSV_FIELDS = (
    "source", "currency", "resolution", "open_time_ms", "close_time_ms",
    "open_iv_pct", "high_iv_pct", "low_iv_pct", "close_iv_pct",
    "input_scale",
)


def _resolution_ms(resolution: str) -> int:
    if resolution not in RESOLUTION_MS:
        raise ValueError("DVOL resolution must be 60, 3600, 43200 or 1D")
    return RESOLUTION_MS[resolution]


def parse_deribit_dvol_response(payload, resolution: str, *, now_ms: int | None = None):
    """Parse JSON-RPC DVOL rows into completed candles normalized to percent."""
    interval_ms = _resolution_ms(resolution)
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    if not isinstance(payload, dict):
        raise ValueError("Deribit response must be a JSON object")
    if payload.get("error"):
        raise ValueError(f"Deribit DVOL API error: {payload['error']}")
    result = payload.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("data"), list):
        raise ValueError("Deribit response is missing result.data")

    candles = []
    for row in result["data"]:
        if not isinstance(row, (list, tuple)) or len(row) != 5:
            raise ValueError("Deribit DVOL candle must contain timestamp and OHLC")
        try:
            open_time = int(row[0])
            raw_open, raw_high, raw_low, raw_close = map(float, row[1:5])
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("Deribit DVOL candle contains invalid numeric values") from exc

        raw_values = (raw_open, raw_high, raw_low, raw_close)
        if (open_time < 0 or not all(math.isfinite(value) for value in raw_values)
                or min(raw_values) <= 0 or max(raw_values) >= 500
                or raw_high < max(raw_open, raw_close, raw_low)
                or raw_low > min(raw_open, raw_close, raw_high)):
            raise ValueError(
                "Deribit DVOL candle violates value/OHLC constraints: "
                f"timestamp={open_time}, ohlc={raw_values!r}"
            )

        # Production observations use percentage points (e.g. 37.63), while
        # documented example payloads can be fractional (e.g. 0.212). BTC
        # annualized DVOL below 5 is treated as fractional and scaled to percent.
        scale = 100.0 if max(raw_values) < 5.0 else 1.0
        normalized = tuple(value * scale for value in raw_values)
        if max(normalized) >= 500:
            raise ValueError("normalized DVOL exceeds the supported 500% limit")

        close_time = open_time + interval_ms - 1
        if close_time >= now_ms:
            continue
        candles.append({
            "source": "deribit_dvol",
            "currency": "BTC",
            "resolution": resolution,
            "open_time_ms": open_time,
            "close_time_ms": close_time,
            "open_iv_pct": normalized[0],
            "high_iv_pct": normalized[1],
            "low_iv_pct": normalized[2],
            "close_iv_pct": normalized[3],
            "input_scale": "fraction" if scale == 100.0 else "percent",
        })

    timestamps = [item["open_time_ms"] for item in candles]
    if timestamps != sorted(set(timestamps)):
        raise ValueError("Deribit DVOL candles must be ordered without duplicates")
    return candles


def validate_dvol_sequence(candles, resolution: str):
    """Validate source, interval boundaries, ordered times and percent OHLC."""
    interval_ms = _resolution_ms(resolution)
    if not candles:
        raise ValueError("DVOL sequence is empty")
    previous = None
    for candle in candles:
        if candle.get("source") != "deribit_dvol" or candle.get("currency") != "BTC":
            raise ValueError("DVOL source/currency mismatch")
        if candle.get("resolution") != resolution:
            raise ValueError("mixed DVOL resolutions are not allowed")
        if candle.get("input_scale") not in ("fraction", "percent"):
            raise ValueError("DVOL input scale must be explicitly audited")
        try:
            timestamp = int(candle["open_time_ms"])
            close_time = int(candle["close_time_ms"])
            values = tuple(float(candle[key]) for key in (
                "open_iv_pct", "high_iv_pct", "low_iv_pct", "close_iv_pct"
            ))
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError("DVOL candles require timestamp and numeric IV OHLC") from exc
        if close_time != timestamp + interval_ms - 1:
            raise ValueError("DVOL close time does not match its resolution")
        if (not all(math.isfinite(value) for value in values)
                or min(values) <= 0 or max(values) >= 500
                or values[1] < max(values[0], values[2], values[3])
                or values[2] > min(values[0], values[1], values[3])):
            raise ValueError("DVOL percent OHLC values are invalid")
        if previous is not None and timestamp <= previous:
            raise ValueError("DVOL timestamps must be strictly increasing")
        previous = timestamp
    return True


def fetch_deribit_dvol_history(
    *,
    start_time_ms: int,
    end_time_ms: int | None = None,
    resolution: str = "3600",
    now_ms: int | None = None,
    request_post=None,
    max_pages: int = 1000,
):
    """Download public BTC DVOL candles, following Deribit's continuation cursor."""
    _resolution_ms(resolution)
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    start_time_ms = int(start_time_ms)
    end_time_ms = now_ms if end_time_ms is None else int(end_time_ms)
    if start_time_ms < 0 or end_time_ms < start_time_ms:
        raise ValueError("invalid DVOL start/end timestamp range")
    if max_pages <= 0:
        raise ValueError("max_pages must be positive")

    post = request_post or requests.post
    cursor_end = end_time_ms
    collected = {}
    seen_cursors = set()

    for page_number in range(max_pages):
        request_body = {
            "jsonrpc": "2.0",
            "id": page_number + 1,
            "method": "public/get_volatility_index_data",
            "params": {
                "currency": "BTC",
                "start_timestamp": start_time_ms,
                "end_timestamp": cursor_end,
                "resolution": resolution,
            },
        }
        response = post(DERIBIT_DVOL_URL, json=request_body, timeout=20)
        response.raise_for_status()
        payload = response.json()
        page = parse_deribit_dvol_response(payload, resolution, now_ms=now_ms)
        for candle in page:
            if start_time_ms <= candle["open_time_ms"] <= end_time_ms:
                previous = collected.get(candle["open_time_ms"])
                if previous is not None and previous != candle:
                    raise ValueError("Deribit returned conflicting DVOL candles")
                collected[candle["open_time_ms"]] = candle

        result = payload.get("result") if isinstance(payload, dict) else None
        continuation = result.get("continuation") if isinstance(result, dict) else None
        if continuation is None:
            break
        try:
            next_cursor = int(continuation)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("Deribit continuation cursor is invalid") from exc
        if next_cursor < start_time_ms:
            break
        if next_cursor >= cursor_end or next_cursor in seen_cursors:
            raise ValueError("Deribit continuation cursor did not move backward")
        seen_cursors.add(next_cursor)
        cursor_end = next_cursor
    else:
        raise ValueError("Deribit DVOL pagination exceeded max_pages")

    candles = [collected[key] for key in sorted(collected)]
    if not candles:
        raise ValueError("Deribit returned no completed BTC DVOL candles")
    validate_dvol_sequence(candles, resolution)
    return candles


def save_dvol_csv(path, candles, resolution: str):
    """Atomically persist a separately sourced DVOL archive."""
    validate_dvol_sequence(candles, resolution)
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


def load_dvol_csv(path, resolution: str = "3600"):
    with Path(path).open(newline="", encoding="utf-8") as handle:
        candles = [{
            "source": row["source"],
            "currency": row["currency"],
            "resolution": row["resolution"],
            "open_time_ms": int(row["open_time_ms"]),
            "close_time_ms": int(row["close_time_ms"]),
            "open_iv_pct": float(row["open_iv_pct"]),
            "high_iv_pct": float(row["high_iv_pct"]),
            "low_iv_pct": float(row["low_iv_pct"]),
            "close_iv_pct": float(row["close_iv_pct"]),
            "input_scale": row.get("input_scale", "unknown"),
        } for row in csv.DictReader(handle)]
    validate_dvol_sequence(candles, resolution)
    return candles
