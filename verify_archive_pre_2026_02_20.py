#!/usr/bin/env python3
"""Read-only validator for XT funding archive rows preceding the Run #3 cutoff.

This utility does not fetch data and is not connected to any backtest workflow.
Expected CSV columns: symbol, timestamp, fundingRate, collectionInternal.
Timestamps may be ISO-8601 or Unix seconds/milliseconds.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

EXPECTED_SYMBOLS = (
    "BTC", "ETH", "SOL", "BNB", "XRP", "ADA", "LTC", "DOGE",
    "LINK", "AVAX", "BCH", "TRX", "DOT", "UNI", "XLM",
)
DEFAULT_START = "2025-12-13T00:00:00Z"
DEFAULT_CUTOFF = "2026-02-20T00:00:00Z"


def parse_utc(value: str) -> int:
    """Parse ISO-8601 or Unix seconds/milliseconds into epoch seconds."""
    raw = str(value).strip()
    if not raw:
        raise ValueError("empty timestamp")
    try:
        number = Decimal(raw)
    except InvalidOperation:
        number = None
    if number is not None:
        stamp = int(number / 1000) if abs(number) >= Decimal("100000000000") else int(number)
        return stamp
    normalized = raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        raise ValueError("ISO timestamp must include a timezone")
    return int(parsed.astimezone(timezone.utc).timestamp())


def normalize_symbol(value: str) -> str:
    symbol = str(value).strip().upper().replace("/", "_").replace("-", "_")
    if symbol.endswith("_USDT"):
        symbol = symbol[:-5]
    return symbol


def validate_archive_csv(
    csv_path: Path,
    start: str = DEFAULT_START,
    cutoff: str = DEFAULT_CUTOFF,
) -> dict[str, Any]:
    start_ts, cutoff_ts = parse_utc(start), parse_utc(cutoff)
    if start_ts >= cutoff_ts:
        raise ValueError("start must be earlier than cutoff")

    timestamps: dict[str, set[int]] = {symbol: set() for symbol in EXPECTED_SYMBOLS}
    ordered: dict[str, list[tuple[int, int]]] = defaultdict(list)
    errors: list[str] = []
    outside_window: list[dict[str, Any]] = []
    overlaps: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []
    total_rows = 0

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("CSV has no header row")
        fields = {name.strip().lower(): name for name in reader.fieldnames if name}
        required = {"symbol", "timestamp", "fundingrate", "collectioninternal"}
        missing_columns = sorted(required - fields.keys())
        if missing_columns:
            raise ValueError("missing required CSV columns: " + ", ".join(missing_columns))

        for line_number, row in enumerate(reader, start=2):
            total_rows += 1
            try:
                symbol = normalize_symbol(row[fields["symbol"]])
                if symbol not in timestamps:
                    errors.append(f"line {line_number}: unexpected symbol {symbol!r}")
                    continue
                ts = parse_utc(row[fields["timestamp"]])
                rate = Decimal(str(row[fields["fundingrate"]]).strip())
                interval = int(str(row[fields["collectioninternal"]]).strip())
                if not rate.is_finite():
                    raise ValueError("fundingRate is not finite")
                if interval <= 0:
                    raise ValueError("collectionInternal must be positive seconds")
            except (ValueError, TypeError, InvalidOperation, KeyError) as exc:
                errors.append(f"line {line_number}: {exc}")
                continue

            if ts < start_ts or ts >= cutoff_ts:
                item = {"line": line_number, "symbol": symbol, "timestamp": ts}
                outside_window.append(item)
                if ts >= cutoff_ts:
                    overlaps.append(item)
                continue

            if ts in timestamps[symbol]:
                duplicates.append({"line": line_number, "symbol": symbol, "timestamp": ts})
                continue
            timestamps[symbol].add(ts)
            ordered[symbol].append((ts, interval))

    per_symbol: dict[str, Any] = {}
    unexplained_gaps: list[dict[str, Any]] = []
    interval_mismatches: list[dict[str, Any]] = []
    missing_prefix: list[dict[str, Any]] = []
    missing_suffix: list[dict[str, Any]] = []
    missing_symbols = []
    for symbol in EXPECTED_SYMBOLS:
        rows = sorted(ordered[symbol])
        if not rows:
            missing_symbols.append(symbol)
            per_symbol[symbol] = {"rows": 0, "earliest_utc": None, "latest_utc": None}
            continue
        first_ts, _ = rows[0]
        last_ts, last_interval = rows[-1]
        if first_ts > start_ts:
            missing_prefix.append({
                "symbol": symbol,
                "expected_start_utc": datetime.fromtimestamp(start_ts, timezone.utc).isoformat(),
                "first_record_utc": datetime.fromtimestamp(first_ts, timezone.utc).isoformat(),
            })
        if cutoff_ts - last_ts > last_interval:
            missing_suffix.append({
                "symbol": symbol,
                "last_record_utc": datetime.fromtimestamp(last_ts, timezone.utc).isoformat(),
                "exclusive_cutoff_utc": datetime.fromtimestamp(cutoff_ts, timezone.utc).isoformat(),
                "destination_collectionInternal_seconds": last_interval,
                "uncovered_seconds": cutoff_ts - last_ts,
            })
        for (previous_ts, _), (current_ts, current_interval) in zip(rows, rows[1:]):
            delta = current_ts - previous_ts
            if delta > current_interval:
                unexplained_gaps.append({
                    "symbol": symbol,
                    "from_utc": datetime.fromtimestamp(previous_ts, timezone.utc).isoformat(),
                    "to_utc": datetime.fromtimestamp(current_ts, timezone.utc).isoformat(),
                    "delta_seconds": delta,
                    "destination_collectionInternal_seconds": current_interval,
                })
            elif delta < current_interval:
                interval_mismatches.append({
                    "symbol": symbol,
                    "from_utc": datetime.fromtimestamp(previous_ts, timezone.utc).isoformat(),
                    "to_utc": datetime.fromtimestamp(current_ts, timezone.utc).isoformat(),
                    "delta_seconds": delta,
                    "destination_collectionInternal_seconds": current_interval,
                })
        per_symbol[symbol] = {
            "rows": len(rows),
            "earliest_utc": datetime.fromtimestamp(rows[0][0], timezone.utc).isoformat(),
            "latest_utc": datetime.fromtimestamp(rows[-1][0], timezone.utc).isoformat(),
            "starts_at_requested_boundary": first_ts == start_ts,
            "ends_within_one_declared_interval_of_cutoff": cutoff_ts - last_ts <= last_interval,
        }

    valid_rows = sum(len(values) for values in timestamps.values())
    passed = not (
        errors or duplicates or missing_symbols or outside_window
        or unexplained_gaps or interval_mismatches or missing_prefix or missing_suffix
    )
    return {
        "file": str(csv_path),
        "requested_start_utc": start,
        "exclusive_cutoff_utc": cutoff,
        "total_rows_read": total_rows,
        "valid_in_window_rows": valid_rows,
        "symbols_present": len(EXPECTED_SYMBOLS) - len(missing_symbols),
        "expected_symbols": list(EXPECTED_SYMBOLS),
        "missing_symbols": missing_symbols,
        "duplicate_symbol_timestamps": duplicates,
        "outside_requested_window": outside_window,
        "overlap_at_or_after_run3_cutoff": overlaps,
        "unexplained_interval_gaps": unexplained_gaps,
        "interval_mismatches": interval_mismatches,
        "missing_prefix_coverage": missing_prefix,
        "missing_suffix_coverage": missing_suffix,
        "row_errors": errors,
        "per_symbol": per_symbol,
        "passed": passed,
        "note": (
            "A clean result validates this CSV's internal window/schema/continuity only; "
            "it does not authenticate the file as XT-originated or prove completeness "
            "before the first supplied record."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_file", type=Path, help="XT-provided archive CSV")
    parser.add_argument("--start", default=DEFAULT_START, help="inclusive UTC start")
    parser.add_argument("--cutoff", default=DEFAULT_CUTOFF, help="exclusive Run #3 cutoff")
    parser.add_argument("--json-out", type=Path, help="optional path for JSON report")
    args = parser.parse_args()

    try:
        report = validate_archive_csv(args.csv_file, args.start, args.cutoff)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    print(rendered)
    if args.json_out:
        args.json_out.write_text(rendered + "\n", encoding="utf-8")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
