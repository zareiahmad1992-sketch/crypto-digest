"""XT public historical funding-rate pagination and trade cost accounting."""
from concurrent.futures import ThreadPoolExecutor

FUNDING_ENDPOINT = "/future/market/v1/public/q/funding-rate-record"


def _timestamp_ms(value):
    try:
        ts = int(value)
    except (TypeError, ValueError):
        return None
    return ts * 1000 if ts < 100_000_000_000 else ts


def _parse_page(payload):
    if not isinstance(payload, dict):
        return [], False, False, "non-object response"
    code = payload.get("returnCode")
    if code not in (None, 0, "0"):
        return [], False, False, f"returnCode={code}"
    result = payload.get("result")
    if not isinstance(result, dict):
        return [], False, False, "missing result object"
    parsed = []
    for item in result.get("items") or []:
        if not isinstance(item, dict):
            continue
        ts = _timestamp_ms(item.get("createdTime"))
        try:
            rate = float(item.get("fundingRate"))
            record_id = int(item.get("id"))
        except (TypeError, ValueError):
            continue
        if ts is None or not -0.05 <= rate <= 0.05:
            continue
        parsed.append({
            "id": record_id,
            "time": ts,
            "symbol": str(item.get("symbol") or "").strip().lower(),
            "funding_rate": rate,
            "collection_interval_seconds": item.get("collectionInternal"),
        })
    return parsed, bool(result.get("hasPrev")), bool(result.get("hasNext")), None


def fetch_funding_history(exchange, symbol, start_ms, end_ms, limit=100, max_pages=50):
    """Fetch cursor-paginated public funding events for one symbol.

    The endpoint's default page is the anchor. PREV and NEXT are followed
    independently until the requested time interval is covered or pagination
    is exhausted. Incomplete coverage is explicitly reported to force reserve
    fallback rather than silently treating partial history as complete.
    """
    symbol = str(symbol).strip().lower()
    base_url = f"{exchange.XT_API_BASE}{FUNDING_ENDPOINT}"
    first = exchange.http_get_json(
        base_url, {"symbol": symbol, "limit": limit}, retries=2, timeout=15
    )
    records, has_prev, has_next, error = _parse_page(first)
    if error:
        return [], {
            "symbol": symbol, "pages": 1, "records": 0,
            "coverage_complete": False, "error": error,
        }

    by_id = {r["id"]: r for r in records}
    pages = 1

    def follow(direction, active):
        nonlocal pages, error
        if not active:
            return
        cursor_key = "min" if direction == "PREV" else "max"
        has_more = active
        seen_cursors = set()
        while has_more and pages < max_pages:
            ids = list(by_id)
            if not ids:
                break
            cursor = min(ids) if cursor_key == "min" else max(ids)
            if cursor in seen_cursors:
                break
            seen_cursors.add(cursor)
            payload = exchange.http_get_json(
                base_url,
                {"symbol": symbol, "direction": direction, "id": cursor, "limit": limit},
                retries=2, timeout=15,
            )
            page, prev_flag, next_flag, page_error = _parse_page(payload)
            pages += 1
            if page_error:
                error = page_error
                break
            before = len(by_id)
            for row in page:
                by_id[row["id"]] = row
            if len(by_id) == before:
                break
            has_more = prev_flag if direction == "PREV" else next_flag
            times = [x["time"] for x in by_id.values()]
            if times and min(times) <= start_ms and max(times) >= end_ms:
                break

    follow("PREV", has_prev)
    follow("NEXT", has_next)

    ordered = sorted(by_id.values(), key=lambda x: (x["time"], x["id"]))
    times = [x["time"] for x in ordered]
    coverage_start = min(times) if times else None
    coverage_end = max(times) if times else None
    intervals = []
    for row in ordered:
        try:
            value = int(row.get("collection_interval_seconds") or 0) * 1000
            if 0 < value <= 86_400_000:
                intervals.append(value)
        except (TypeError, ValueError):
            pass
    coverage_tolerance_ms = max(intervals, default=28_800_000)
    coverage_complete = bool(
        ordered
        and coverage_start <= start_ms + coverage_tolerance_ms
        and coverage_end >= end_ms - coverage_tolerance_ms
        and error is None
    )
    filtered = [x for x in ordered if start_ms <= x["time"] <= end_ms]
    diagnostics = {
        "symbol": symbol,
        "pages": pages,
        "records": len(ordered),
        "records_in_requested_window": len(filtered),
        "coverage_start_ms": coverage_start,
        "coverage_end_ms": coverage_end,
        "coverage_complete": coverage_complete,
        "coverage_tolerance_ms": coverage_tolerance_ms,
        "error": error,
    }
    return filtered, diagnostics


def fetch_funding_universe(exchange, symbols, start_ms, end_ms, max_workers=4):
    """Fetch funding history for a symbol set with bounded parallelism."""
    unique = sorted({str(s).strip().lower() for s in symbols if str(s).strip()})
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        pairs = list(pool.map(
            lambda sym: (sym, fetch_funding_history(exchange, sym, start_ms, end_ms)),
            unique,
        ))
    records = {sym: result[0] for sym, result in pairs}
    diagnostics = {
        "endpoint": FUNDING_ENDPOINT,
        "symbols_requested": len(unique),
        "symbols_with_complete_coverage": sum(1 for _, (_, d) in pairs if d["coverage_complete"]),
        "symbols_using_reserve_fallback": [sym for sym, (_, d) in pairs if not d["coverage_complete"]],
        "per_symbol": {sym: diag for sym, (_, diag) in pairs},
        "method": "XT public historical funding records; reserve fallback on incomplete symbol coverage",
    }
    return records, diagnostics


def funding_cost_r(events, entry_ms, close_ms, side, entry_price, stop_distance):
    """Full-notional fallback helper for tests and reporting; sign-aware funding cost in R."""
    if stop_distance <= 0:
        return 0.0
    sign = 1.0 if side == "LONG" else -1.0
    return sum(
        sign * row["funding_rate"] * entry_price / stop_distance
        for row in events
        if entry_ms < row["time"] <= close_ms
    )
