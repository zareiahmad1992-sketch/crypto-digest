from __future__ import annotations

import argparse
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE_URL = "https://fapi.xt.com"
ENDPOINT = "/future/market/v1/public/q/funding-rate-record"
DEFAULT_SYMBOLS = ["BTC/USDT", "XRP/USDT", "LINK/USDT"]
DEFAULT_START = "2025-12-13T00:00:00Z"
DEFAULT_END = "2026-12-08T08:00:00Z"
DEFAULT_MAX_PAGES = 100

SAFE_HEADERS = {
    "content-type", "content-length", "date", "server", "via", "cf-ray",
    "cf-cache-status", "x-cache", "x-ratelimit-limit",
    "x-ratelimit-remaining", "x-ratelimit-reset",
}
SENSITIVE_HEADERS = {
    "authorization", "cookie", "set-cookie", "x-api-key", "api-key",
    "x-auth-token", "proxy-authorization",
}


def parse_utc_ms(value: str) -> int:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def iso_utc(ms: int | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_ts_ms(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if number <= 0:
        return None
    return number * 1000 if number < 10_000_000_000 else number


def parse_flag(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        value = value.strip().lower()
        if value in {"true", "1", "yes"}:
            return True
        if value in {"false", "0", "no"}:
            return False
    return None


def is_success_return_code(value: Any) -> bool:
    # bool is a subclass of int: reject it before testing numeric zero.
    if isinstance(value, bool):
        return False
    if value is None:
        return True
    if isinstance(value, int):
        return value == 0
    if isinstance(value, str):
        return value.strip() == "0"
    return False


def safe_headers(headers: Any) -> dict[str, str]:
    result = {}
    for key, value in dict(headers or {}).items():
        key = str(key).lower()
        if key in SENSITIVE_HEADERS:
            result[key] = "[REDACTED]"
        elif key in SAFE_HEADERS:
            result[key] = str(value)
    return result


def http_get_raw(base_url: str, params: dict[str, Any], timeout: float):
    url = f"{base_url.rstrip('/')}{ENDPOINT}?{urlencode({k: v for k, v in params.items() if v is not None})}"
    request = Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "xt-funding-read-only-probe/1.5"},
        method="GET",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            status = response.getcode()
            headers = safe_headers(response.headers.items())
            raw = response.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            return status, headers, raw, None, f"JSONDecodeError: {exc}"
        if status < 200 or status >= 300:
            return status, headers, raw, payload, f"HTTPStatusError: {status}"
        return status, headers, raw, payload, None
    except HTTPError as exc:
        try:
            raw = exc.read().decode("utf-8", errors="replace")
        except Exception:
            raw = None
        return exc.code, safe_headers(exc.headers.items() if exc.headers else {}), raw, None, f"HTTPError: {exc.code} {exc.reason}"
    except URLError as exc:
        return None, {}, None, None, f"URLError: {exc.reason}"
    except Exception as exc:
        return None, {}, None, None, f"UnexpectedError: {type(exc).__name__}: {exc}"


def extract_id(row: dict[str, Any]) -> Any:
    for key in ("id", "recordId", "record_id"):
        if row.get(key) is not None:
            return row[key]
    return None


def extract_ts(row: dict[str, Any]) -> int | None:
    for key in ("createdTime", "created_time", "timestamp", "time", "fundingTime", "funding_time"):
        if key in row:
            ts = normalize_ts_ms(row.get(key))
            if ts is not None:
                return ts
    return None


def record_key(row: dict[str, Any], ts_ms: int | None) -> str:
    record_id = extract_id(row)
    if record_id is not None:
        return f"id:{record_id}"
    canonical = json.dumps(row, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return f"ts:{ts_ms}|payload:{canonical}"


def parse_xt_page(payload: Any):
    """Return raw items, dict rows, pagination flags, returnCode and parse error."""
    if not isinstance(payload, dict):
        return [], [], None, None, None, "PayloadRootNotDict"
    code = payload.get("returnCode")
    result = payload.get("result")
    if not isinstance(result, dict):
        message = payload.get("msg") or payload.get("message") or ""
        error = None if is_success_return_code(code) else f"XTNonSuccessReturnCode: returnCode={code!r}, msg={message}"
        return [], [], None, None, code, error or "MissingOrInvalidResultDict"
    raw_items = result.get("items")
    prev = parse_flag(result.get("hasPrev"))
    nxt = parse_flag(result.get("hasNext"))
    if not isinstance(raw_items, list):
        message = payload.get("msg") or payload.get("message") or ""
        error = None if is_success_return_code(code) else f"XTNonSuccessReturnCode: returnCode={code!r}, msg={message}"
        return [], [], prev, nxt, code, error or "ResultItemsNotList"
    dict_rows = [row for row in raw_items if isinstance(row, dict)]
    if not is_success_return_code(code):
        message = payload.get("msg") or payload.get("message") or ""
        return raw_items, dict_rows, prev, nxt, code, f"XTNonSuccessReturnCode: returnCode={code!r}, msg={message}"
    return raw_items, dict_rows, prev, nxt, code, None


def classify_order(timestamps: list[int]) -> str:
    if len(timestamps) <= 1:
        return "single_or_empty"
    if all(a > b for a, b in zip(timestamps, timestamps[1:])):
        return "descending"
    if all(a < b for a, b in zip(timestamps, timestamps[1:])):
        return "ascending"
    if all(a == b for a, b in zip(timestamps, timestamps[1:])):
        return "flat"
    return "mixed"


def collection_interval_ms(rows: list[dict[str, Any]]) -> int | None:
    # XT's collectionInternal in the production funding records is seconds (e.g. 28800 = 8h).
    values = []
    for row in rows:
        for key in ("collectionInternal", "collection_interval", "collection_interval_seconds"):
            value = row.get(key)
            if value is None or isinstance(value, bool):
                continue
            try:
                seconds = float(value)
            except (TypeError, ValueError):
                continue
            if 0 < seconds <= 7 * 24 * 3600:
                values.append(int(seconds * 1000))
    if not values:
        return None
    values.sort()
    return values[len(values) // 2]


def expected_interval_ms(rows: list[dict[str, Any]], unique_ts: list[int]) -> int:
    interval = collection_interval_ms(rows)
    if interval:
        return interval
    diffs = sorted(b - a for a, b in zip(sorted(set(unique_ts)), sorted(set(unique_ts))[1:]) if b > a)
    return diffs[len(diffs) // 2] if diffs else 8 * 60 * 60 * 1000


def find_time_gaps(
    unique_ts: list[int], expected_ms: int,
    rows: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Detect missing settlements using each destination record's billing cycle.

    XT documents collectionInternal as the billing cycle in seconds. A record
    may therefore legitimately follow the previous record after a longer or
    shorter interval than the symbol-wide median. When a row-level interval is
    unavailable, fall back to the median interval inferred from the dataset.
    """
    timestamps = sorted(set(unique_ts))
    intervals_by_timestamp: dict[int, list[int]] = {}
    for row in rows or []:
        timestamp = extract_ts(row)
        interval = collection_interval_ms([row])
        if timestamp is not None and interval is not None:
            intervals_by_timestamp.setdefault(timestamp, []).append(interval)

    gaps = []
    for previous, current in zip(timestamps, timestamps[1:]):
        delta = current - previous
        observed_intervals = sorted(intervals_by_timestamp.get(current, []))
        row_interval_ms = (
            observed_intervals[len(observed_intervals) // 2]
            if observed_intervals else None
        )
        step_ms = row_interval_ms or expected_ms
        tolerance = min(900_000, max(60_000, step_ms // 4))
        if delta > step_ms + tolerance:
            gaps.append({
                "from_utc": iso_utc(previous),
                "to_utc": iso_utc(current),
                "gap_ms": delta,
                "gap_hours": round(delta / 3_600_000, 3),
                "expected_step_hours": round(step_ms / 3_600_000, 3),
                "expected_interval_source": (
                    "record_collectionInternal" if row_interval_ms else "dataset_median_fallback"
                ),
            })
    return gaps


def write_raw(raw_dir: Path, symbol: str, page: int, raw: str | None) -> str | None:
    if raw is None:
        return None
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", symbol).strip("_").lower()
    folder = raw_dir / slug
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"page_{page:03d}_raw.json"
    path.write_text(raw, encoding="utf-8")
    return str(path)


def probe_symbol(
    symbol: str, start_ms: int, end_ms: int, *, base_url: str = BASE_URL,
    page_limit: int = 100, max_pages: int = DEFAULT_MAX_PAGES,
    raw_dir: Path = Path("probe_artifacts/raw_pages"),
    sleep_sec: float = 0.15, timeout_sec: float = 15,
) -> dict[str, Any]:
    xt_symbol = symbol.strip().lower().replace("/", "_").replace("-", "_")
    pages: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    status_counts: dict[str, int] = {}
    primary: dict[str, tuple[dict[str, Any], int]] = {}
    exploratory_next: dict[str, tuple[dict[str, Any], int]] = {}
    page_no = 0

    def request(phase: str, direction: str | None, cursor: Any):
        nonlocal page_no
        page_no += 1
        params = {"symbol": xt_symbol, "limit": page_limit}
        if direction is not None:
            params["direction"] = direction
        if cursor is not None:
            params["id"] = cursor
        status, headers, raw, payload, transport_error = http_get_raw(base_url, params, timeout_sec)
        raw_path = write_raw(raw_dir, symbol, page_no, raw)
        status_key = str(status) if status is not None else "network_error"
        status_counts[status_key] = status_counts.get(status_key, 0) + 1

        if transport_error:
            raw_items, dict_rows, prev, nxt, code, error = [], [], None, None, None, transport_error
        else:
            raw_items, dict_rows, prev, nxt, code, error = parse_xt_page(payload)

        valid_rows = []
        for row in dict_rows:
            ts = extract_ts(row)
            if ts is not None:
                valid_rows.append((row, ts))
        pages.append({
            "page_index": page_no, "phase": phase, "request_params": params,
            "http_status": status, "response_headers": headers,
            "raw_response_file": raw_path, "return_code": code,
            "raw_item_count": len(raw_items), "dict_item_count": len(dict_rows),
            "valid_record_count": len(valid_rows),
            "first_record_id": extract_id(dict_rows[0]) if dict_rows else None,
            "last_record_id": extract_id(dict_rows[-1]) if dict_rows else None,
            "ts_order": classify_order([ts for _, ts in valid_rows]),
            "has_prev": prev, "has_next": nxt,
            "min_utc": iso_utc(min((ts for _, ts in valid_rows), default=None)),
            "max_utc": iso_utc(max((ts for _, ts in valid_rows), default=None)),
            "error": error,
        })
        if error:
            errors.append({"page_index": page_no, "phase": phase, "http_status": status,
                           "return_code": code, "error": error, "raw_response_file": raw_path})
        if sleep_sec > 0:
            time.sleep(sleep_sec)
        return valid_rows, prev, nxt, error

    def add_rows(target: dict[str, tuple[dict[str, Any], int]], rows):
        duplicate_count = 0
        for row, ts in rows:
            key = record_key(row, ts)
            if key in target:
                duplicate_count += 1
            else:
                target[key] = (row, ts)
        return duplicate_count

    primary_duplicate_count = 0
    next_duplicate_count = 0
    primary_valid_record_count = 0
    initial, has_prev, has_next, error = request("initial", None, None)
    primary_valid_record_count += len(initial)
    initial_duplicates = add_rows(primary, initial)
    primary_duplicate_count += initial_duplicates
    pages[-1]["duplicate_record_count"] = initial_duplicates
    prev_stop = "not_run"
    next_stop = "not_run"
    prev_pages = 0
    next_pages = 0
    prev_cursor_seen: set[str] = set()
    next_cursor_seen: set[str] = set()

    if error:
        prev_stop = "error_http_or_json" if "HTTP" in error or "JSON" in error or "URLError" in error else "error_xt_response"
    elif not initial:
        prev_stop = "empty_page"
    elif has_prev is False:
        prev_stop = "has_prev_false"
    elif has_prev is None:
        prev_stop = "unknown_has_prev"
    else:
        cursor = extract_id(initial[0][0])
        if cursor is None:
            prev_stop = "missing_cursor_id"
        else:
            prev_stop = "max_pages_reached"
            while prev_pages < max_pages:
                cursor_key = str(cursor)
                if cursor_key in prev_cursor_seen:
                    prev_stop = "repeated_cursor"
                    break
                prev_cursor_seen.add(cursor_key)
                rows, pflag, nflag, page_error = request("prev", "PREV", cursor)
                prev_pages += 1
                if page_error:
                    prev_stop = "error_http_or_json" if "HTTP" in page_error or "JSON" in page_error or "URLError" in page_error else "error_xt_response"
                    break
                if not rows:
                    prev_stop = "empty_page"
                    break
                primary_valid_record_count += len(rows)
                page_duplicates = add_rows(primary, rows)
                primary_duplicate_count += page_duplicates
                pages[-1]["duplicate_record_count"] = page_duplicates
                if pflag is False:
                    prev_stop = "has_prev_false"
                    break
                if pflag is None:
                    prev_stop = "unknown_has_prev"
                    break
                new_cursor = extract_id(rows[0][0])
                if new_cursor is None:
                    prev_stop = "missing_cursor_id"
                    break
                cursor = new_cursor

    # NEXT is the observed path toward older history on this XT endpoint.
    if errors:
        next_stop = "not_run_due_to_error"
    elif has_next is False:
        next_stop = "has_next_false"
    elif has_next is None:
        next_stop = "unknown_has_next"
    elif not initial:
        next_stop = "not_run_no_initial_records"
    else:
        cursor = extract_id(initial[-1][0])
        if cursor is None:
            next_stop = "missing_cursor_id"
        else:
            next_stop = "max_pages_reached"
            while next_pages < max_pages:
                cursor_key = str(cursor)
                if cursor_key in next_cursor_seen:
                    next_stop = "repeated_cursor"
                    break
                next_cursor_seen.add(cursor_key)
                rows, pflag, nflag, page_error = request("next_probe", "NEXT", cursor)
                next_pages += 1
                if page_error:
                    next_stop = "error_http_or_json" if "HTTP" in page_error or "JSON" in page_error or "URLError" in page_error else "error_xt_response"
                    break
                if not rows:
                    next_stop = "empty_page"
                    break
                page_duplicates = add_rows(exploratory_next, rows)
                next_duplicate_count += page_duplicates
                pages[-1]["duplicate_record_count"] = page_duplicates
                if nflag is False:
                    next_stop = "has_next_false"
                    break
                if nflag is None:
                    next_stop = "unknown_has_next"
                    break
                new_cursor = extract_id(rows[-1][0])
                if new_cursor is None:
                    next_stop = "missing_cursor_id"
                    break
                cursor = new_cursor

    primary_rows = [row for row, _ in primary.values()]
    primary_ts = sorted({ts for _, ts in primary.values()})
    # Merge both traversal directions for actual observed-history coverage and gap detection.
    all_records = dict(primary)
    all_records.update(exploratory_next)
    all_rows = [row for row, _ in all_records.values()]
    all_ts = sorted({ts for _, ts in all_records.values()})
    in_window = [ts for ts in all_ts if start_ms <= ts <= end_ms]
    expected_ms = expected_interval_ms(all_rows, all_ts)
    gaps = find_time_gaps(all_ts, expected_ms, all_rows)
    earliest = all_ts[0] if all_ts else None
    latest = all_ts[-1] if all_ts else None
    coverage_start = bool(earliest is not None and earliest <= start_ms)
    coverage_end = bool(latest is not None and latest >= end_ms)
    primary_earliest = primary_ts[0] if primary_ts else None
    primary_latest = primary_ts[-1] if primary_ts else None
    return {
        "symbol": symbol, "xt_symbol": xt_symbol,
        "primary_raw_item_count": sum(p["raw_item_count"] for p in pages if p["phase"] in {"initial", "prev"}),
        "exploratory_next_raw_item_count": sum(p["raw_item_count"] for p in pages if p["phase"] == "next_probe"),
        "primary_valid_record_count": primary_valid_record_count,
        "primary_duplicate_record_count": primary_duplicate_count,
        "primary_unique_record_count": len(primary),
        "exploratory_next_duplicate_record_count": next_duplicate_count,
        "exploratory_next_unique_record_count": len(exploratory_next),
        "in_requested_window_unique_count": len(in_window),
        "pages_fetched": len(pages), "prev_pages": prev_pages, "next_pages": next_pages,
        "error_count": len(errors), "errors": errors,
        "earliest_record_utc": iso_utc(earliest), "latest_record_utc": iso_utc(latest),
        "primary_earliest_record_utc": iso_utc(primary_earliest),
        "primary_latest_record_utc": iso_utc(primary_latest),
        "covers_requested_start": coverage_start, "covers_requested_end": coverage_end,
        "coverage_complete": bool(coverage_start and coverage_end and not errors and next_stop == "has_next_false" and prev_stop in {"has_prev_false", "not_run"}),
        "expected_interval_seconds": expected_ms // 1000,
        "time_gap_count": len(gaps), "time_gaps": gaps,
        "prev_stop_reason": prev_stop, "next_stop_reason": next_stop,
        "http_status_counts": status_counts, "pages": pages,
    }


def main():
    parser = argparse.ArgumentParser(description="Read-only XT funding history probe (GET only).")
    parser.add_argument("--base-url", default=BASE_URL)
    parser.add_argument("--symbols", nargs="+", default=DEFAULT_SYMBOLS)
    parser.add_argument("--page-limit", type=int, default=100)
    parser.add_argument("--max-pages", type=int, default=DEFAULT_MAX_PAGES, help="Maximum pages per pagination direction and symbol.")
    parser.add_argument("--start-utc", default=DEFAULT_START)
    parser.add_argument("--end-utc", default=DEFAULT_END)
    parser.add_argument("--sleep-sec", type=float, default=0.15)
    parser.add_argument("--timeout-sec", type=float, default=15.0)
    parser.add_argument("--source-commit", default=os.environ.get("GITHUB_SHA", "unknown"))
    parser.add_argument("--raw-dir", default="probe_artifacts/raw_pages")
    parser.add_argument("--output", default="probe_artifacts/xt_funding_probe.json")
    args = parser.parse_args()
    start_ms, end_ms = parse_utc_ms(args.start_utc), parse_utc_ms(args.end_utc)
    if start_ms >= end_ms or args.page_limit <= 0 or args.max_pages <= 0:
        parser.error("invalid time window or non-positive page limits")
    raw_dir, output = Path(args.raw_dir), Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "probe_meta": {
            "probe_version": "1.5", "read_only": True,
            "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "source_commit": args.source_commit, "endpoint": ENDPOINT,
            "requested_window": {"start_utc": args.start_utc, "end_utc": args.end_utc},
            "page_limit": args.page_limit, "max_pages_per_direction": args.max_pages,
            "raw_pages_dir": str(raw_dir),
        },
        "symbols": [
            probe_symbol(s, start_ms, end_ms, base_url=args.base_url,
                         page_limit=args.page_limit, max_pages=args.max_pages,
                         raw_dir=raw_dir, sleep_sec=args.sleep_sec, timeout_sec=args.timeout_sec)
            for s in args.symbols
        ],
    }
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote read-only XT funding probe report: {output}")


if __name__ == "__main__":
    main()
