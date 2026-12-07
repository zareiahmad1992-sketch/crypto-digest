"""XT public historical funding-rate pagination and trade cost accounting."""
from concurrent.futures import ThreadPoolExecutor

FUNDING_ENDPOINT = "/future/market/v1/public/q/funding-rate-record"


def _timestamp_ms(value):
    try:
        ts = int(value)
    except (TypeError, ValueError):
        return None
    return ts * 1000 if ts < 100_000_000_000 else ts


def _as_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y"}
    return False


def _parse_page(payload):
    if not isinstance(payload, dict):
        return [], False, False, "non-object response"
    code = payload.get("returnCode")
    if code not in (None, 0, "0"):
        error = payload.get("error") or {}
        return [], False, False, f"returnCode={code}; error={error}"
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
    return parsed, _as_bool(result.get("hasPrev")), _as_bool(result.get("hasNext")), None


def fetch_funding_history(exchange, symbol, start_ms, end_ms, limit=100, max_pages=100):
    """Fetch cursor-paginated public funding events and prove requested-window coverage.

    XT documents the id cursor and PREV/NEXT flags but not a timestamp filter.
    Each direction therefore advances from the corresponding edge of the
    immediately preceding page (first item for PREV, last item for NEXT).
    A direction has its own page budget; a stalled cursor or exhausted history
    is surfaced explicitly and never treated as complete coverage.
    """
    symbol = str(symbol).strip().lower()
    base_url = f"{exchange.XT_API_BASE}{FUNDING_ENDPOINT}"
    first = exchange.http_get_json(
        base_url, {"symbol": symbol, "limit": limit}, retries=2, timeout=15
    )
    records, has_prev, has_next, error = _parse_page(first)
    if error:
        return [], {
            "symbol": symbol, "pages": 1, "records": 0, "records_in_requested_window": 0,
            "coverage_complete": False, "error": error, "page_trace": [],
            "limit": limit, "max_pages_per_direction": max_pages,
        }

    by_id = {r["id"]: r for r in records}
    pages = 1
    page_trace = [{
        "direction": "INITIAL", "cursor": None, "items": len(records),
        "new_records": len(by_id),
        "first_id": records[0]["id"] if records else None,
        "last_id": records[-1]["id"] if records else None,
        "first_time_ms": records[0]["time"] if records else None,
        "last_time_ms": records[-1]["time"] if records else None,
        "has_prev": has_prev, "has_next": has_next, "error": None,
    }]
    direction_state = {}

    def within_window():
        times = [row["time"] for row in by_id.values()]
        if not times:
            return False
        intervals = []
        for row in by_id.values():
            try:
                interval = int(row.get("collection_interval_seconds") or 0) * 1000
                if 0 < interval <= 86_400_000:
                    intervals.append(interval)
            except (TypeError, ValueError):
                pass
        tolerance = max(intervals, default=28_800_000)
        return min(times) <= start_ms + tolerance and max(times) >= end_ms - tolerance

    def follow(direction, active):
        nonlocal pages, error
        if not active or not records:
            direction_state[direction] = {"pages": 0, "has_more": bool(active), "stalled": False}
            return
        page_rows = records
        cursor = page_rows[0]["id"] if direction == "PREV" else page_rows[-1]["id"]
        seen_cursors = {cursor}
        has_more = bool(active)
        direction_pages = 0
        stalled = False
        while has_more and direction_pages < max_pages:
            if within_window():
                break
            payload = exchange.http_get_json(
                base_url,
                {"symbol": symbol, "direction": direction, "id": cursor, "limit": limit},
                retries=2, timeout=15,
            )
            page, prev_flag, next_flag, page_error = _parse_page(payload)
            pages += 1
            direction_pages += 1
            before = len(by_id)
            for row in page:
                by_id[row["id"]] = row
            new_count = len(by_id) - before
            page_trace.append({
                "direction": direction, "cursor": cursor, "items": len(page),
                "new_records": new_count,
                "first_id": page[0]["id"] if page else None,
                "last_id": page[-1]["id"] if page else None,
                "first_time_ms": page[0]["time"] if page else None,
                "last_time_ms": page[-1]["time"] if page else None,
                "has_prev": prev_flag, "has_next": next_flag, "error": page_error,
            })
            if page_error:
                error = f"{direction}: {page_error}"
                break
            if not page or new_count == 0:
                stalled = True
                break
            next_cursor = page[0]["id"] if direction == "PREV" else page[-1]["id"]
            if next_cursor in seen_cursors or next_cursor == cursor:
                stalled = True
                break
            seen_cursors.add(next_cursor)
            cursor = next_cursor
            page_rows = page
            has_more = prev_flag if direction == "PREV" else next_flag
        reached_requested_window = within_window()
        if reached_requested_window:
            has_more = False
        direction_state[direction] = {
            "pages": direction_pages, "has_more": bool(has_more),
            "stalled": stalled, "cursor": cursor,
            "reached_requested_window": reached_requested_window,
            "max_pages_reached": bool(has_more and direction_pages >= max_pages),
        }

    # Walk older and newer pages independently from the initial response edges.
    follow("PREV", has_prev)
    if not within_window():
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
        and not any(v.get("stalled") or v.get("max_pages_reached") or v.get("has_more")
                    for v in direction_state.values())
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
        "limit": limit,
        "max_pages_per_direction": max_pages,
        "direction_state": direction_state,
        "page_trace": page_trace,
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
        "method": "XT public funding cursor pagination; explicit reserve fallback unless requested time coverage is proven",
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
