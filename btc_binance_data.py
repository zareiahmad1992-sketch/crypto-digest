"""Read-only BTCUSDT USD-M candles from official Binance public archives."""
from __future__ import annotations

import csv
import hashlib
import io
import math
import os
import tempfile
import time
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

BINANCE_USDM_KLINES_URL = "https://fapi.binance.com/fapi/v1/klines"
BINANCE_ARCHIVE_BASE_URL = "https://data.binance.vision"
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
    """Normalize Binance 12-field kline tuples; exclude not-yet-closed candles."""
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
        if close_time >= now_ms:
            continue
        parsed.append({
            "symbol": SYMBOL, "source": "binance_usdm", "interval": interval,
            "open_time_ms": open_time, "close_time_ms": close_time,
            "open": open_price, "high": high, "low": low,
            "close": close, "volume": volume,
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
    interval: str, *, start_time_ms: int, end_time_ms: int | None = None,
    limit: int = 1000, now_ms: int | None = None, request_get=None,
):
    """Fetch closed, paginated BTCUSDT USD-M klines from the public REST endpoint."""
    interval_ms = _validate_interval(interval)
    start_time_ms = int(start_time_ms)
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    end_time_ms = now_ms if end_time_ms is None else int(end_time_ms)
    if start_time_ms < 0 or end_time_ms < start_time_ms:
        raise ValueError("invalid start/end timestamp range")
    if not 1 <= int(limit) <= 1500:
        raise ValueError("limit must be between 1 and 1500")
    get = request_get or requests.get
    cursor, collected = start_time_ms, []
    while cursor <= end_time_ms:
        params = {
            "symbol": SYMBOL, "interval": interval,
            "startTime": cursor, "endTime": end_time_ms, "limit": int(limit),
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
        next_cursor = max(int(row[0]) for row in raw_rows) + interval_ms
        if next_cursor <= cursor:
            raise ValueError("Binance pagination did not advance")
        if len(raw_rows) < int(limit):
            break
        cursor = next_cursor
    validate_candle_sequence(collected, interval)
    return collected


def _next_month(day: date) -> date:
    return date(day.year + (day.month == 12), day.month % 12 + 1, 1)


def _archive_url(kind, interval, package_date):
    if kind == "monthly":
        filename = f"{SYMBOL}-{interval}-{package_date:%Y-%m}.zip"
    else:
        filename = f"{SYMBOL}-{interval}-{package_date:%Y-%m-%d}.zip"
    return (
        f"{BINANCE_ARCHIVE_BASE_URL}/data/futures/um/{kind}/klines/"
        f"{SYMBOL}/{interval}/{filename}"
    )


def _download_verified_zip(url: str, get):
    response = get(url, timeout=30)
    response.raise_for_status()
    payload = response.content
    checksum_response = get(url + ".CHECKSUM", timeout=15)
    checksum_response.raise_for_status()
    checksum_text = checksum_response.text.strip()
    expected = checksum_text.split()[0].lower() if checksum_text else ""
    if len(expected) != 64 or any(char not in "0123456789abcdef" for char in expected):
        raise ValueError(f"invalid SHA256 CHECKSUM for {url}")
    if hashlib.sha256(payload).hexdigest() != expected:
        raise ValueError(f"SHA256 checksum mismatch for {url}")
    return payload


def _csv_rows_from_zip(payload):
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
            if len(names) != 1:
                raise ValueError("Binance archive must contain exactly one CSV")
            with archive.open(names[0]) as stream:
                text = io.TextIOWrapper(stream, encoding="utf-8", newline="")
                rows = []
                for row in csv.reader(text):
                    if not row:
                        continue
                    try:
                        int(row[0])
                    except (ValueError, TypeError):
                        continue  # header row, if present
                    rows.append(row)
                return rows
    except zipfile.BadZipFile as exc:
        raise ValueError("Binance archive is not a valid ZIP") from exc


def _fetch_one_archive(kind, interval, package_date, get):
    url = _archive_url(kind, interval, package_date)
    payload = _download_verified_zip(url, get)
    return parse_binance_kline_rows(
        _csv_rows_from_zip(payload), interval, now_ms=2**63 - 1
    )


def _is_not_found(exc):
    return getattr(getattr(exc, "response", None), "status_code", None) == 404


def fetch_binance_archive_history(
    interval: str, *, start_time_ms: int, end_time_ms: int | None = None,
    now_ms: int | None = None, request_get=None,
):
    """Fetch checksum-verified monthly/daily archives for closed Binance UM bars.

    Past months use monthly packages. Current UTC month uses daily packages.
    If a past monthly package is not published (404), daily files are used.
    """
    _validate_interval(interval)
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    end_time_ms = now_ms if end_time_ms is None else int(end_time_ms)
    start_time_ms = int(start_time_ms)
    if start_time_ms < 0 or end_time_ms < start_time_ms:
        raise ValueError("invalid start/end timestamp range")
    get = request_get or requests.get
    start_day = datetime.fromtimestamp(start_time_ms / 1000, timezone.utc).date()
    end_day = datetime.fromtimestamp(end_time_ms / 1000, timezone.utc).date()
    current_day = datetime.fromtimestamp(now_ms / 1000, timezone.utc).date()
    last_available_day = current_day - timedelta(days=1)
    effective_end_day = min(end_day, last_available_day)
    if effective_end_day < start_day:
        raise ValueError("archive source has no completed UTC day in requested range")

    collected = []
    month = date(start_day.year, start_day.month, 1)
    while month <= effective_end_day:
        next_month = _next_month(month)
        month_end = min(next_month - timedelta(days=1), effective_end_day)
        use_daily = month.year == current_day.year and month.month == current_day.month
        if not use_daily:
            month_start_ms = int(datetime.combine(
                month, datetime.min.time(), timezone.utc
            ).timestamp() * 1000)
            month_end_ms = int(datetime.combine(
                month_end + timedelta(days=1), datetime.min.time(), timezone.utc
            ).timestamp() * 1000)
            try:
                rows = _fetch_one_archive("monthly", interval, month, get)
                collected.extend(
                    row for row in rows
                    if start_time_ms <= row["open_time_ms"] < end_time_ms
                    and month_start_ms <= row["open_time_ms"] < month_end_ms
                )
            except requests.HTTPError as exc:
                if not _is_not_found(exc):
                    raise
                use_daily = True

        if use_daily:
            day = max(month, start_day)
            while day <= month_end:
                try:
                    rows = _fetch_one_archive("daily", interval, day, get)
                except requests.HTTPError as exc:
                    if _is_not_found(exc) and day >= current_day:
                        break
                    raise
                collected.extend(
                    row for row in rows
                    if start_time_ms <= row["open_time_ms"] < end_time_ms
                )
                day += timedelta(days=1)
        month = next_month

    collected.sort(key=lambda item: item["open_time_ms"])
    if not collected:
        raise ValueError("Binance archive returned no closed BTCUSDT candles")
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
        candles = [{
            "symbol": row["symbol"], "source": row["source"],
            "interval": row["interval"], "open_time_ms": int(row["open_time_ms"]),
            "close_time_ms": int(row["close_time_ms"]), "open": float(row["open"]),
            "high": float(row["high"]), "low": float(row["low"]),
            "close": float(row["close"]), "volume": float(row["volume"]),
        } for row in csv.DictReader(handle)]
    validate_candle_sequence(candles, interval)
    return candles
