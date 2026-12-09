"""Read-only probe of XT's date-ranged funding-rate chart endpoint.

Preserves raw responses and validates an overlap against the already archived
canonical XT funding-record endpoint before any merge is considered.
"""
from __future__ import annotations
import argparse, csv, hashlib, json, time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE_URL = "https://fapi.xt.com"
ENDPOINT = "/future/market/v1/public/q/funding-rate-record-chart"
DEFAULT_SYMBOLS = [
    "BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT",
    "ADA/USDT", "LTC/USDT", "DOGE/USDT", "LINK/USDT", "AVAX/USDT",
    "BCH/USDT", "TRX/USDT", "DOT/USDT", "UNI/USDT", "XLM/USDT",
]
GAP_START, GAP_END = "2025-12-13T00:00:00Z", "2026-02-20T00:00:00Z"
OVERLAP_START, OVERLAP_END = "2026-02-20T00:00:00Z", "2026-02-22T00:00:00Z"


def utc_ms(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def iso_utc(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_gap_windows(start_ms, end_ms, chunk_days=7):
    if end_ms <= start_ms or chunk_days <= 0:
        raise ValueError("invalid funding chart window")
    step_ms = chunk_days * 24 * 60 * 60 * 1000
    windows, cursor, index = [], start_ms, 1
    while cursor < end_ms:
        next_cursor = min(cursor + step_ms, end_ms)
        windows.append((f"gap_{index:02d}", cursor, next_cursor))
        cursor, index = next_cursor, index + 1
    return windows


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def extract_rows(payload):
    if not isinstance(payload, dict):
        raise ValueError("response root is not an object")
    code = payload.get("returnCode")
    if isinstance(code, bool) or str(code) != "0":
        raise ValueError(f"XT returnCode is not zero: {code!r}")
    result = payload.get("result")
    if isinstance(result, list):
        rows = result
    elif isinstance(result, dict):
        rows = result.get("items", result.get("data"))
    else:
        rows = None
    if not isinstance(rows, list):
        raise ValueError("result is not a list or an object with items/data")
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError("response contains a non-object funding record")
    return rows


def normalize_row(row, expected_symbol, start_ms, end_ms):
    symbol = str(row.get("symbol") or "").strip().lower()
    if symbol and symbol != expected_symbol:
        raise ValueError(f"symbol mismatch: expected {expected_symbol}, got {symbol}")
    ts_value = row.get("createdTime", row.get("timestamp", row.get("time")))
    if isinstance(ts_value, bool) or ts_value is None:
        raise ValueError("funding record has no valid createdTime")
    ts = int(ts_value)
    if ts < 10_000_000_000:
        ts *= 1000
    rate = row.get("fundingRate", row.get("funding_rate"))
    if rate is None:
        raise ValueError("funding record has no fundingRate")
    rate = float(rate)
    if not (-1.0 < rate < 1.0):
        raise ValueError(f"implausible fundingRate: {rate}")
    interval = row.get("collectionInternal")
    interval = int(interval) if interval is not None else None
    return {
        "symbol": symbol or expected_symbol, "timestamp_ms": ts,
        "timestamp_utc": iso_utc(ts), "funding_rate": rate,
        "collection_internal_seconds": interval, "id": str(row.get("id") or ""),
        "in_requested_window": start_ms <= ts < end_ms,
    }


def load_canonical_archive(root):
    result = {}
    files = sorted(root.rglob("*_raw.json"))
    if not files:
        raise ValueError("canonical funding artifact has no *_raw.json files")
    for path in files:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if str(payload.get("returnCode")) != "0":
            raise ValueError(f"canonical XT page is not successful: {path}")
        page = payload.get("result", {}).get("items", [])
        if not isinstance(page, list):
            raise ValueError(f"canonical page items are invalid: {path}")
        for row in page:
            if not isinstance(row, dict):
                continue
            symbol, ts = str(row.get("symbol") or "").lower(), int(row.get("createdTime") or 0)
            if ts <= 0:
                continue
            key = (symbol, ts)
            if key in result:
                if float(result[key]["fundingRate"]) != float(row["fundingRate"]):
                    raise ValueError(f"conflicting canonical duplicate: {key}")
            else:
                result[key] = row
    return result


def compare_overlap(chart_rows, canonical, symbol, start_ms, end_ms, tolerance=1e-12):
    chart = {r["timestamp_ms"]: r for r in chart_rows if start_ms <= r["timestamp_ms"] < end_ms}
    reference = {ts: row for (sym, ts), row in canonical.items()
                 if sym == symbol and start_ms <= ts < end_ms}
    common = sorted(set(chart) & set(reference))
    missing_chart = sorted(set(reference) - set(chart))
    missing_reference = sorted(set(chart) - set(reference))
    diffs = []
    for ts in common:
        a, b = chart[ts]["funding_rate"], float(reference[ts]["fundingRate"])
        if abs(a - b) > tolerance:
            diffs.append({"timestamp_utc": iso_utc(ts), "chart_rate": a, "canonical_rate": b})
    return {
        "chart_count": len(chart), "canonical_count": len(reference),
        "matched_count": len(common), "missing_from_chart_count": len(missing_chart),
        "missing_from_canonical_count": len(missing_reference),
        "rate_mismatch_count": len(diffs), "rate_mismatches": diffs[:20],
        "verified": bool(common) and not missing_chart and not missing_reference and not diffs,
    }


def detect_gaps(rows):
    ordered = sorted(rows, key=lambda r: r["timestamp_ms"])
    gaps = []
    for previous, current in zip(ordered, ordered[1:]):
        delta = current["timestamp_ms"] - previous["timestamp_ms"]
        seconds = current.get("collection_internal_seconds") or previous.get("collection_internal_seconds")
        if seconds and seconds > 0:
            expected = seconds * 1000
            if delta > expected + max(60_000, min(900_000, expected // 20)):
                gaps.append({
                    "from_utc": previous["timestamp_utc"], "to_utc": current["timestamp_utc"],
                    "delta_hours": round(delta / 3_600_000, 4),
                    "declared_interval_hours": round(seconds / 3600, 4),
                })
    return gaps


def request_chart(symbol, start_ms, end_ms, timeout):
    xt_symbol = symbol.lower().replace("/", "_").replace("-", "_")
    params = {"symbol": xt_symbol, "startTime": start_ms, "endTime": end_ms}
    url = f"{BASE_URL}{ENDPOINT}?{urlencode(params)}"
    request = Request(url, headers={
        "Accept": "application/json", "User-Agent": "xt-funding-chart-read-only-probe/1.0",
    }, method="GET")
    raw = b""
    status = None
    headers = {}
    try:
        with urlopen(request, timeout=timeout) as response:
            status, raw = response.getcode(), response.read()
            headers = {k.lower(): str(v) for k, v in response.headers.items()
                       if k.lower() in {"date", "content-type", "content-length", "server", "cf-ray"}}
        rows = extract_rows(json.loads(raw.decode("utf-8")))
        return {"request_params": params, "url": url, "http_status": status,
                "headers": headers, "raw": raw, "rows": rows, "error": None}
    except HTTPError as exc:
        return {"request_params": params, "url": url, "http_status": exc.code,
                "headers": {}, "raw": exc.read(), "rows": [], "error": f"HTTPError:{exc.code}"}
    except (URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
        return {"request_params": params, "url": url, "http_status": status,
                "headers": headers, "raw": raw, "rows": [],
                "error": f"{type(exc).__name__}:{exc}"}


def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = ["symbol", "timestamp_ms", "timestamp_utc", "funding_rate",
              "collection_internal_seconds", "id", "in_requested_window"]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def run_probe(symbols, canonical_root, out_dir, timeout=20.0, sleep_sec=0.15):
    canonical = load_canonical_archive(Path(canonical_root))
    gap_start, gap_end = utc_ms(GAP_START), utc_ms(GAP_END)
    overlap_start, overlap_end = utc_ms(OVERLAP_START), utc_ms(OVERLAP_END)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {
        "schema_version": "xt_funding_chart_range_probe_v1",
        "endpoint": ENDPOINT,
        "endpoint_contract_source": "XT published XtApis/xt-api api-docs/en/contract/biz-quotation.yml",
        "provenance": "direct public XT HTTPS GET; no authentication headers or account data",
        "requested_gap": {"start_utc": GAP_START, "end_utc_exclusive": GAP_END},
        "overlap_validation": {"start_utc": OVERLAP_START, "end_utc_exclusive": OVERLAP_END},
        "holdout_accessed": False, "live_trading_enabled": False,
        "symbols": {}, "overall_status": "pending",
    }
    for symbol in symbols:
        xt_symbol = symbol.lower().replace("/", "_").replace("-", "_")
        symbol_dir = out_dir / xt_symbol
        symbol_dir.mkdir(parents=True, exist_ok=True)
        window_results, normalized_all = {}, []
        request_windows = build_gap_windows(gap_start, gap_end) + [
            ("overlap", overlap_start, overlap_end)
        ]
        for label, start_ms, end_ms in request_windows:
            response = request_chart(symbol, start_ms, end_ms, timeout)
            raw_path = symbol_dir / f"{label}_raw.json"
            raw_path.write_bytes(response["raw"])
            item = {
                "request_params": response["request_params"], "url": response["url"],
                "http_status": response["http_status"], "response_headers": response["headers"],
                "raw_file": str(raw_path), "raw_sha256": sha256(response["raw"]),
                "raw_bytes": len(response["raw"]), "error": response["error"],
                "raw_record_count": len(response["rows"]),
            }
            normalized = []
            if response["error"] is None:
                for row in response["rows"]:
                    normalized.append(normalize_row(row, xt_symbol, start_ms, end_ms))
                ts = [r["timestamp_ms"] for r in normalized]
                if len(ts) != len(set(ts)):
                    raise ValueError(f"duplicate timestamps in {symbol} {label}")
                normalized_all.extend(normalized)
                item.update({
                    "record_count": len(normalized),
                    "in_window_count": sum(r["in_requested_window"] for r in normalized),
                    "earliest_utc": iso_utc(min(ts)) if ts else None,
                    "latest_utc": iso_utc(max(ts)) if ts else None,
                    "outside_window_count": sum(not r["in_requested_window"] for r in normalized),
                })
            window_results[label] = item
            time.sleep(sleep_sec)
        # Adjacent range calls may both return the exact boundary settlement.
        # Deduplicate by timestamp and prefer an in-window copy, but reject any
        # conflicting rate for the same symbol/timestamp.
        by_timestamp = {}
        for row in normalized_all:
            ts = row["timestamp_ms"]
            if ts in by_timestamp:
                previous = by_timestamp[ts]
                if abs(previous["funding_rate"] - row["funding_rate"]) > 1e-12:
                    raise ValueError(f"conflicting chart rate for {xt_symbol} at {row['timestamp_utc']}")
                previous["in_requested_window"] = (
                    previous["in_requested_window"] or row["in_requested_window"]
                )
            else:
                by_timestamp[ts] = dict(row)
        normalized_all = list(by_timestamp.values())
        gap_rows = sorted(
            (r for r in normalized_all if gap_start <= r["timestamp_ms"] < gap_end),
            key=lambda r: r["timestamp_ms"],
        )
        overlap_rows = sorted(
            (r for r in normalized_all if overlap_start <= r["timestamp_ms"] < overlap_end),
            key=lambda r: r["timestamp_ms"],
        )
        overlap_check = compare_overlap(overlap_rows, canonical, xt_symbol, overlap_start, overlap_end)
        gaps = detect_gaps(gap_rows)
        first_interval = gap_rows[0].get("collection_internal_seconds") if gap_rows else None
        last_interval = gap_rows[-1].get("collection_internal_seconds") if gap_rows else None
        edge_coverage_verified = bool(
            gap_rows and first_interval and last_interval
            and gap_rows[0]["timestamp_ms"] <= gap_start + first_interval * 1000
            and gap_rows[-1]["timestamp_ms"] >= gap_end - last_interval * 1000
        )
        gap_request_errors = sum(
            1 for label, item in window_results.items()
            if label.startswith("gap_") and item["error"] is not None
        )
        gap_covered = (
            bool(gap_rows) and not gaps and edge_coverage_verified
            and gap_request_errors == 0
        )
        write_csv(symbol_dir / "normalized_missing_gap.csv", gap_rows)
        write_csv(symbol_dir / "normalized_overlap.csv", overlap_rows)
        summary["symbols"][xt_symbol] = {
            "windows": window_results, "gap_record_count": len(gap_rows),
            "gap_earliest_utc": gap_rows[0]["timestamp_utc"] if gap_rows else None,
            "gap_latest_utc": gap_rows[-1]["timestamp_utc"] if gap_rows else None,
            "gap_internal_interval_gaps": gaps, "gap_has_internal_gaps": bool(gaps),
            "gap_edge_coverage_verified": edge_coverage_verified,
            "gap_request_error_count": gap_request_errors,
            "gap_chunk_count": sum(label.startswith("gap_") for label in window_results),
            "overlap_check": overlap_check, "gap_covered": gap_covered,
            "eligible_for_canonical_merge": gap_covered and overlap_check["verified"],
        }
    values = list(summary["symbols"].values())
    if values and all(r["eligible_for_canonical_merge"] for r in values):
        summary["overall_status"] = "gap_complete_and_overlap_verified"
    elif any(r["gap_record_count"] for r in values):
        summary["overall_status"] = "partial_or_unverified"
    else:
        summary["overall_status"] = "no_gap_records_returned"
    summary["eligible_symbol_count"] = sum(r["eligible_for_canonical_merge"] for r in values)
    summary["gap_record_total"] = sum(r["gap_record_count"] for r in values)
    summary["canonical_overlap_verified_symbol_count"] = sum(r["overlap_check"]["verified"] for r in values)
    summary["raw_response_hashes"] = {
        str(p.relative_to(out_dir)): sha256(p.read_bytes()) for p in sorted(out_dir.rglob("*_raw.json"))
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--canonical-dir", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--symbols", nargs="+", default=DEFAULT_SYMBOLS)
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--sleep", type=float, default=0.15)
    args = parser.parse_args()
    result = run_probe(args.symbols, args.canonical_dir, args.out_dir, args.timeout, args.sleep)
    print(json.dumps({
        "overall_status": result["overall_status"],
        "eligible_symbol_count": result["eligible_symbol_count"],
        "gap_record_total": result["gap_record_total"],
        "canonical_overlap_verified_symbol_count": result["canonical_overlap_verified_symbol_count"],
    }, indent=2))


if __name__ == "__main__":
    main()
