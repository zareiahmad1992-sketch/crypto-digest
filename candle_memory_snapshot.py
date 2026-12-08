from __future__ import annotations

"""Read-only candle snapshots from the live backtest process memory.

This module deliberately performs no network access. The caller must pass the
existing downloaded/available dictionaries and the strategy's own resample_1h
function. In this repository both dictionaries contain 15m rows; 1H rows must
therefore be derived from those rows, never relabelled as 1H.
"""

import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

INTERVAL_15M_MS = 15 * 60 * 1000
INTERVAL_1H_MS = 60 * 60 * 1000
H1_MARGIN_CANDLES = 120
BACKTEST_COMMIT_RUN58 = "87bcfb5b7c097547a2b84f91b65295ace26cacf9"


def _utc(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def _symbol_key(mapping: dict[str, Any], symbol: str) -> str | None:
    wanted = symbol.replace("/", "").replace("_", "").lower()
    for key in mapping:
        if str(key).replace("/", "").replace("_", "").lower() == wanted:
            return str(key)
    return None


def inspect_memory(name: str, value: Any) -> dict[str, Any]:
    result: dict[str, Any] = {
        "name": name,
        "python_type": type(value).__name__,
        "is_none": value is None,
    }
    if isinstance(value, dict):
        result["key_count"] = len(value)
        result["keys_sample"] = list(value.keys())[:30]
    elif isinstance(value, (list, tuple)):
        result["length"] = len(value)
        result["first_item_type"] = type(value[0]).__name__ if value else None
    return result


def _validated_rows(rows: Any, *, source_name: str) -> list[dict[str, Any]]:
    if not isinstance(rows, (list, tuple)):
        raise TypeError(
            f"{source_name} must be a list/tuple of candle dictionaries; "
            f"got {type(rows).__name__}"
        )
    normalized: dict[int, dict[str, Any]] = {}
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise TypeError(f"{source_name}[{index}] is not a dict")
        if "time" not in row:
            raise ValueError(f"{source_name}[{index}] has no 'time' key")
        ts = int(row["time"])
        if ts <= 0:
            raise ValueError(f"{source_name}[{index}] has invalid time={ts}")
        required = ("open", "high", "low", "close", "volume")
        missing = [key for key in required if key not in row]
        if missing:
            raise ValueError(f"{source_name}[{index}] missing fields: {missing}")
        normalized[ts] = {
            "time": ts,
            "open": row["open"],
            "high": row["high"],
            "low": row["low"],
            "close": row["close"],
            "volume": row["volume"],
        }
    return [normalized[ts] for ts in sorted(normalized)]


def last_completed_hour_open_ms(trade_end_ms: int) -> int:
    """Return the latest 1H open timestamp whose close is <= trade_end_ms."""
    return (int(trade_end_ms) // INTERVAL_1H_MS) * INTERVAL_1H_MS - INTERVAL_1H_MS


def _snapshot_rows(
    rows: list[dict[str, Any]],
    *,
    symbol: str,
    timeframe: str,
    step_ms: int,
    start_ms: int,
    end_ms: int,
) -> tuple[list[dict[str, Any]], list[str]]:
    by_ts = {
        int(row["time"]): row
        for row in rows
        if start_ms <= int(row["time"]) <= end_ms
    }
    present: list[dict[str, Any]] = []
    missing: list[str] = []
    ts = start_ms
    while ts <= end_ms:
        row = by_ts.get(ts)
        if row is None:
            missing.append(_utc(ts))
        else:
            present.append(
                {
                    "symbol": symbol,
                    "timeframe": timeframe,
                    "open_ts_utc": _utc(ts),
                    "close_ts_utc": _utc(ts + step_ms),
                    "open": row["open"],
                    "high": row["high"],
                    "low": row["low"],
                    "close": row["close"],
                    "volume": row["volume"],
                }
            )
        ts += step_ms
    return present, missing


def _write_csv(path: Path, records: list[dict[str, Any]]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "symbol", "timeframe", "open_ts_utc", "close_ts_utc",
        "open", "high", "low", "close", "volume",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_trade_snapshot(
    *,
    downloaded: dict[str, Any],
    available: dict[str, Any],
    symbol: str,
    ob_time_1h_ms: int,
    trade_end_ms: int,
    out_dir: str | Path,
    resample_1h_fn: Callable[[list[dict[str, Any]]], list[dict[str, Any]]],
    run_id: str,
    backtest_commit: str,
    snapshot_commit: str | None = None,
    setup_id: str | None = None,
) -> dict[str, Any]:
    """Write 15m and 1H CSVs for one trade using only caller-owned memory.

    The 120-candle margin is 120 complete 1H intervals before OB time.
    The end candle is the interval containing trade_end_ms. No XT calls occur.
    """
    if trade_end_ms < ob_time_1h_ms:
        raise ValueError("trade_end_ms must be >= ob_time_1h_ms")
    if not callable(resample_1h_fn):
        raise TypeError("resample_1h_fn must be the strategy's resample_1h function")

    available_key = _symbol_key(available, symbol)
    downloaded_key = _symbol_key(downloaded, symbol)
    if available_key is not None:
        raw_15m = available[available_key]
        source = "available"
    elif downloaded_key is not None:
        raw_15m = downloaded[downloaded_key]
        source = "downloaded_fallback"
    else:
        raise KeyError(f"{symbol} is absent from both downloaded and available")

    rows_15m = _validated_rows(raw_15m, source_name=f"{source}[{symbol}]")
    rows_1h = _validated_rows(
        resample_1h_fn(rows_15m), source_name=f"resample_1h({symbol})"
    )

    start_ms = ((ob_time_1h_ms - H1_MARGIN_CANDLES * INTERVAL_1H_MS)
                // INTERVAL_1H_MS) * INTERVAL_1H_MS
    # Include only fully closed 1H candles at or before the trade's close time.
    # A trade can close intrabar; the current hour must not be synthesized using
    # 15m candles that occur after that close.
    end_1h_ms = last_completed_hour_open_ms(trade_end_ms)
    end_15m_ms = (trade_end_ms // INTERVAL_15M_MS) * INTERVAL_15M_MS

    records_1h, missing_1h = _snapshot_rows(
        rows_1h, symbol=symbol, timeframe="1H", step_ms=INTERVAL_1H_MS,
        start_ms=start_ms, end_ms=end_1h_ms,
    )
    records_15m, missing_15m = _snapshot_rows(
        rows_15m, symbol=symbol, timeframe="15m", step_ms=INTERVAL_15M_MS,
        start_ms=start_ms, end_ms=end_15m_ms,
    )

    root = Path(out_dir)
    safe_symbol = symbol.replace("/", "_").lower()
    # Include both OB and trade-end timestamps so multiple trades for one symbol
    # cannot overwrite one another in the same run.
    setup_slug = "".join(
        char if char.isalnum() or char in "-_" else "_"
        for char in str(setup_id or "setup")
    )[:80]
    snapshot_id = f"{safe_symbol}_{int(ob_time_1h_ms)}_{int(trade_end_ms)}_{setup_slug}"
    csv_paths = {
        "1H": root / f"{snapshot_id}_1h_snapshot.csv",
        "15m": root / f"{snapshot_id}_15m_snapshot.csv",
    }
    hashes = {
        "1H": _write_csv(csv_paths["1H"], records_1h),
        "15m": _write_csv(csv_paths["15m"], records_15m),
    }

    manifest = {
        "run_id": run_id,
        "backtest_commit": backtest_commit,
        "snapshot_commit": snapshot_commit or "pending",
        "symbol": symbol,
        "snapshot_id": snapshot_id,
        "setup_id": setup_id,
        "source_memory": source,
        "window_start_utc": _utc(start_ms),
        "ob_time_1h_utc": _utc(ob_time_1h_ms),
        "trade_end_utc": _utc(trade_end_ms),
        "h1_margin_candles": H1_MARGIN_CANDLES,
        "network_requests_made": 0,
        "timeframes": {
            "1H": {
                "present_count": len(records_1h),
                "missing_count": len(missing_1h),
                "missing_open_ts_utc": missing_1h,
                "csv_file": str(csv_paths["1H"]),
                "sha256": hashes["1H"],
                "derivation": "strategy resample_1h() from in-memory 15m candles",
            },
            "15m": {
                "present_count": len(records_15m),
                "missing_count": len(missing_15m),
                "missing_open_ts_utc": missing_15m,
                "csv_file": str(csv_paths["15m"]),
                "sha256": hashes["15m"],
                "derivation": "in-memory downloaded/available 15m candles",
            },
        },
        "memory_inspection": {
            "downloaded": inspect_memory("downloaded", downloaded),
            "available": inspect_memory("available", available),
        },
        "notes": [
            "Read-only extraction from the current backtest process memory; no network access.",
            "Run #58 original artifact did not contain its initial in-memory candle snapshot.",
            "Previously re-fetched audit candles are not a substitute for the original Run #58 snapshot.",
        ] if run_id == "Run #58" else [
            "Read-only extraction from the current backtest process memory; no network access."
        ],
    }
    root.mkdir(parents=True, exist_ok=True)
    manifest_path = root / f"{snapshot_id}_snapshot_manifest.json"
    manifest["manifest_file"] = str(manifest_path)
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return manifest
