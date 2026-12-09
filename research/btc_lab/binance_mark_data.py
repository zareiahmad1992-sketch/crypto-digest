"""Checksum-verified Binance USD-M mark-price kline archives.

Mark-price OHLC is kept separate from last-trade USD-M klines. Missing source
intervals are recorded, never interpolated or filled with last-trade prices.
"""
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

ARCHIVE_BASE = "https://data.binance.vision"
SYMBOL = "BTCUSDT"
SOURCE = "binance_usdm_mark_price"
INTERVAL_MS = {"15m": 15 * 60_000, "1h": 60 * 60_000, "4h": 4 * 60 * 60_000}
CSV_FIELDS = (
    "symbol", "source", "interval", "open_time_ms", "close_time_ms",
    "open", "high", "low", "close",
)


def _interval_ms(interval: str) -> int:
    if interval not in INTERVAL_MS:
        raise ValueError("interval must be one of: 15m, 1h, 4h")
    return INTERVAL_MS[interval]


def archive_url(kind: str, interval: str, package_date: date) -> str:
    _interval_ms(interval)
    if kind == "monthly":
        filename = f"{SYMBOL}-{interval}-{package_date:%Y-%m}.zip"
    elif kind == "daily":
        filename = f"{SYMBOL}-{interval}-{package_date:%Y-%m-%d}.zip"
    else:
        raise ValueError("archive kind must be monthly or daily")
    return (
        f"{ARCHIVE_BASE}/data/futures/um/{kind}/markPriceKlines/"
        f"{SYMBOL}/{interval}/{filename}"
    )


def parse_mark_price_rows(rows, interval: str, *, now_ms: int | None = None):
    """Parse Binance markPriceKlines 12-tuples and retain fully closed candles."""
    interval_ms = _interval_ms(interval)
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    if not isinstance(rows, list):
        raise ValueError("mark-price CSV rows must be a list")

    parsed = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 12:
            raise ValueError("mark-price row must contain exactly 12 kline fields")
        try:
            open_time = int(row[0])
            open_price, high, low, close = map(float, row[1:5])
            close_time = int(row[6])
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("mark-price row has invalid timestamp/OHLC values") from exc
        prices = (open_price, high, low, close)
        if (
            open_time < 0
            or close_time != open_time + interval_ms - 1
            or not all(math.isfinite(value) and value > 0 for value in prices)
            or high < max(open_price, close, low)
            or low > min(open_price, close, high)
        ):
            raise ValueError("mark-price candle violates timestamp/OHLC constraints")
        if close_time >= now_ms:
            continue
        parsed.append({
            "symbol": SYMBOL, "source": SOURCE, "interval": interval,
            "open_time_ms": open_time, "close_time_ms": close_time,
            "open": open_price, "high": high, "low": low, "close": close,
        })

    times = [row["open_time_ms"] for row in parsed]
    if times != sorted(set(times)):
        raise ValueError("mark-price candles must be ordered without duplicates")
    return parsed


def describe_mark_price_gaps(candles, interval: str):
    """Return explicit missing intervals; non-aligned timestamp deltas are errors."""
    interval_ms = _interval_ms(interval)
    gaps = []
    ordered = sorted(candles, key=lambda row: int(row["open_time_ms"]))
    for previous, current in zip(ordered, ordered[1:]):
        previous_open = int(previous["open_time_ms"])
        current_open = int(current["open_time_ms"])
        delta = current_open - previous_open
        if delta <= 0:
            raise ValueError("mark-price timestamps are duplicated or unordered")
        if delta % interval_ms:
            raise ValueError(
                f"mark-price timestamp delta is not interval-aligned: "
                f"previous={previous_open}, current={current_open}, "
                f"delta_ms={delta}, interval_ms={interval_ms}"
            )
        missing = delta // interval_ms - 1
        if missing > 0:
            first_missing = previous_open + interval_ms
            last_missing = current_open - interval_ms
            gaps.append({
                "previous_open_time_ms": previous_open,
                "next_open_time_ms": current_open,
                "first_missing_open_time_ms": first_missing,
                "last_missing_open_time_ms": last_missing,
                "missing_candles": missing,
                "missing_duration_ms": missing * interval_ms,
            })
    return gaps


def validate_mark_price_sequence(candles, interval: str, *, allow_gaps=False):
    """Validate source, OHLC and ordering. Gaps are opt-in and always measurable."""
    _interval_ms(interval)
    if not candles:
        raise ValueError("mark-price candle sequence is empty")
    previous = None
    for candle in candles:
        if candle.get("symbol") != SYMBOL or candle.get("source") != SOURCE:
            raise ValueError("mark-price source/symbol mismatch; keep it separate from last price")
        if candle.get("interval") != interval:
            raise ValueError("mixed mark-price intervals are not allowed")
        try:
            open_time = int(candle["open_time_ms"])
            close_time = int(candle["close_time_ms"])
            prices = tuple(float(candle[key]) for key in ("open", "high", "low", "close"))
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError("mark-price candle requires timestamp and numeric OHLC") from exc
        if (
            close_time != open_time + _interval_ms(interval) - 1
            or not all(math.isfinite(value) and value > 0 for value in prices)
            or prices[1] < max(prices[0], prices[3], prices[2])
            or prices[2] > min(prices[0], prices[3], prices[1])
        ):
            raise ValueError("invalid mark-price OHLC or interval boundaries")
        if previous is not None and open_time <= previous:
            raise ValueError("mark-price sequence contains duplicate or unordered timestamps")
        previous = open_time

    gaps = describe_mark_price_gaps(candles, interval)
    if gaps and not allow_gaps:
        first = gaps[0]
        raise ValueError(
            "mark-price sequence contains missing intervals: "
            f"previous={first['previous_open_time_ms']}, "
            f"next={first['next_open_time_ms']}, "
            f"missing_candles={first['missing_candles']}"
        )
    return True


def _next_month(day: date) -> date:
    return date(day.year + (day.month == 12), day.month % 12 + 1, 1)


def _is_not_found(exc):
    return getattr(getattr(exc, "response", None), "status_code", None) == 404


def _download_verified_zip(url: str, get):
    response = get(url, timeout=30)
    response.raise_for_status()
    payload = response.content
    checksum_response = get(url + ".CHECKSUM", timeout=15)
    checksum_response.raise_for_status()
    checksum = checksum_response.text.strip().split()
    expected = checksum[0].lower() if checksum else ""
    if len(expected) != 64 or any(char not in "0123456789abcdef" for char in expected):
        raise ValueError(f"invalid SHA256 sidecar for {url}")
    if hashlib.sha256(payload).hexdigest() != expected:
        raise ValueError(f"SHA256 checksum mismatch for {url}")
    return payload


def _rows_from_zip(payload):
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            csv_files = [name for name in archive.namelist() if name.lower().endswith(".csv")]
            if len(csv_files) != 1:
                raise ValueError("mark-price ZIP must contain exactly one CSV")
            with archive.open(csv_files[0]) as raw:
                text = io.TextIOWrapper(raw, encoding="utf-8", newline="")
                rows = []
                for row in csv.reader(text):
                    if not row:
                        continue
                    try:
                        int(row[0])
                    except (ValueError, TypeError):
                        continue
                    rows.append(row)
                return rows
    except zipfile.BadZipFile as exc:
        raise ValueError("Binance mark-price archive is not a valid ZIP") from exc


def _fetch_package(kind, interval, package_date, get, now_ms):
    url = archive_url(kind, interval, package_date)
    payload = _download_verified_zip(url, get)
    return parse_mark_price_rows(_rows_from_zip(payload), interval, now_ms=now_ms)


def fetch_mark_price_history(
    interval: str, *, start_time_ms: int, end_time_ms: int | None = None,
    now_ms: int | None = None, request_get=None, diagnostics=None,
):
    """Fetch Binance mark-price bars; repair monthly holes from daily ZIPs.

    Past UTC months use monthly ZIPs. The current UTC month uses daily ZIPs
    through yesterday. A missing past monthly ZIP falls back to daily ZIPs.
    Holes remaining inside a monthly package are checked against daily archives
    for only the affected UTC days. Any unrepaired hole is returned in diagnostics.
    """
    interval_ms = _interval_ms(interval)
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    start_time_ms = int(start_time_ms)
    end_time_ms = now_ms if end_time_ms is None else int(end_time_ms)
    if start_time_ms < 0 or end_time_ms < start_time_ms:
        raise ValueError("invalid mark-price start/end timestamps")

    get = request_get or requests.get
    start_day = datetime.fromtimestamp(start_time_ms / 1000, timezone.utc).date()
    end_day = datetime.fromtimestamp(end_time_ms / 1000, timezone.utc).date()
    today = datetime.fromtimestamp(now_ms / 1000, timezone.utc).date()
    last_full_day = today - timedelta(days=1)
    effective_end_day = min(end_day, last_full_day)
    if effective_end_day < start_day:
        raise ValueError("no completed UTC day exists in the requested range")

    collected = {}
    diag = {
        "monthly_packages": 0,
        "daily_packages": 0,
        "daily_fallback_packages": 0,
        "gap_repair_days_checked": 0,
        "recovered_candles": 0,
        "daily_archives_missing": [],
    }

    def merge(rows):
        for row in rows:
            timestamp = int(row["open_time_ms"])
            existing = collected.get(timestamp)
            if existing is not None and existing != row:
                raise ValueError(
                    f"conflicting mark-price observations for open_time_ms={timestamp}"
                )
            collected[timestamp] = row

    month = date(start_day.year, start_day.month, 1)
    while month <= effective_end_day:
        next_month = _next_month(month)
        month_end = min(next_month - timedelta(days=1), effective_end_day)
        is_current_month = (month.year, month.month) == (today.year, today.month)
        use_daily = is_current_month

        if not use_daily:
            try:
                monthly = _fetch_package("monthly", interval, month, get, now_ms)
                diag["monthly_packages"] += 1
                merge(
                    row for row in monthly
                    if start_time_ms <= row["open_time_ms"] <= end_time_ms
                    and month <= datetime.fromtimestamp(
                        row["open_time_ms"] / 1000, timezone.utc
                    ).date() <= month_end
                )
            except requests.HTTPError as exc:
                if not _is_not_found(exc):
                    raise
                use_daily = True

        if use_daily:
            day = max(month, start_day)
            while day <= month_end:
                try:
                    daily = _fetch_package("daily", interval, day, get, now_ms)
                    diag["daily_packages"] += 1
                    if not is_current_month:
                        diag["daily_fallback_packages"] += 1
                    merge(
                        row for row in daily
                        if start_time_ms <= row["open_time_ms"] <= end_time_ms
                    )
                except requests.HTTPError as exc:
                    if not _is_not_found(exc):
                        raise
                    diag["daily_archives_missing"].append(day.isoformat())
                day += timedelta(days=1)
        month = next_month

    ordered = [collected[key] for key in sorted(collected)]
    if not ordered:
        raise ValueError("Binance archive returned no BTCUSDT mark-price candles")

    # Repair holes in monthly files by checking only the daily files intersecting
    # each missing segment. Never use ordinary last-trade klines as a substitute.
    initial_gaps = describe_mark_price_gaps(ordered, interval)
    diag["gap_windows_before_daily_repair"] = initial_gaps
    for gap in initial_gaps:
        first_day = datetime.fromtimestamp(
            gap["first_missing_open_time_ms"] / 1000, timezone.utc
        ).date()
        last_day = datetime.fromtimestamp(
            gap["last_missing_open_time_ms"] / 1000, timezone.utc
        ).date()
        day = first_day
        while day <= last_day:
            diag["gap_repair_days_checked"] += 1
            try:
                daily = _fetch_package("daily", interval, day, get, now_ms)
                diag["daily_packages"] += 1
                if day.month != today.month or day.year != today.year:
                    diag["daily_fallback_packages"] += 1
                before = len(collected)
                merge(
                    row for row in daily
                    if gap["first_missing_open_time_ms"]
                    <= row["open_time_ms"]
                    <= gap["last_missing_open_time_ms"]
                )
                diag["recovered_candles"] += len(collected) - before
            except requests.HTTPError as exc:
                if not _is_not_found(exc):
                    raise
                if day.isoformat() not in diag["daily_archives_missing"]:
                    diag["daily_archives_missing"].append(day.isoformat())
            day += timedelta(days=1)

    ordered = [collected[key] for key in sorted(collected)]
    validate_mark_price_sequence(ordered, interval, allow_gaps=True)
    remaining = describe_mark_price_gaps(ordered, interval)
    diag["remaining_gap_windows"] = remaining
    diag["total_candles"] = len(ordered)
    diag["start_open_time_ms"] = ordered[0]["open_time_ms"]
    diag["end_close_time_ms"] = ordered[-1]["close_time_ms"]
    if diagnostics is not None:
        diagnostics.update(diag)
    return ordered


def save_mark_price_csv(path, candles, interval: str, *, allow_gaps=False):
    validate_mark_price_sequence(candles, interval, allow_gaps=allow_gaps)
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(
        prefix=destination.name + ".", suffix=".tmp", dir=str(destination.parent)
    )
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
            writer.writeheader()
            writer.writerows(candles)
        os.replace(temp_path, destination)
    except Exception:
        try:
            os.unlink(temp_path)
        except OSError:
            pass
        raise
    return destination


def load_mark_price_csv(path, interval: str, *, allow_gaps=False):
    with Path(path).open(newline="", encoding="utf-8") as handle:
        candles = [{
            "symbol": row["symbol"], "source": row["source"],
            "interval": row["interval"], "open_time_ms": int(row["open_time_ms"]),
            "close_time_ms": int(row["close_time_ms"]), "open": float(row["open"]),
            "high": float(row["high"]), "low": float(row["low"]), "close": float(row["close"]),
        } for row in csv.DictReader(handle)]
    validate_mark_price_sequence(candles, interval, allow_gaps=allow_gaps)
    return candles



def fetch_mark_price_rest_history(
    interval: str, *, start_time_ms: int, end_time_ms: int | None = None,
    limit: int = 1500, now_ms: int | None = None, request_get=None,
):
    """Fetch fully closed mark-price bars from Binance USD-M public REST API."""
    interval_ms = _interval_ms(interval)
    start_time_ms = int(start_time_ms)
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    end_time_ms = now_ms if end_time_ms is None else int(end_time_ms)
    if start_time_ms < 0 or end_time_ms < start_time_ms:
        raise ValueError("invalid mark-price REST start/end timestamps")
    if not 1 <= int(limit) <= 1500:
        raise ValueError("mark-price REST limit must be between 1 and 1500")
    get = request_get or requests.get
    cursor, collected = start_time_ms, []
    url = "https://fapi.binance.com/fapi/v1/markPriceKlines"
    while cursor <= end_time_ms:
        response = get(
            url,
            params={
                "symbol": SYMBOL, "interval": interval,
                "startTime": cursor, "endTime": end_time_ms, "limit": int(limit),
            },
            timeout=15,
        )
        response.raise_for_status()
        raw_rows = response.json()
        if not isinstance(raw_rows, list):
            raise ValueError("Binance mark-price REST response must be a list")
        if not raw_rows:
            break
        page = parse_mark_price_rows(raw_rows, interval, now_ms=now_ms)
        collected.extend(
            row for row in page
            if start_time_ms <= row["open_time_ms"] <= end_time_ms
        )
        next_cursor = max(int(row[0]) for row in raw_rows) + interval_ms
        if next_cursor <= cursor:
            raise ValueError("Binance mark-price REST pagination did not advance")
        if len(raw_rows) < int(limit):
            break
        cursor = next_cursor
    if collected:
        validate_mark_price_sequence(collected, interval, allow_gaps=False)
    return collected
