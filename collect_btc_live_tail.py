"""Append today's fully closed Binance USD-M REST candles to archive data.

Historical archives remain checksum-verified. Public REST is used only for the
current-day tail; Last Price and Mark Price are kept separate. HTTP 451 is
recorded as a source-access restriction, never bypassed through proxies.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import requests

from btc_binance_data import (
    INTERVAL_MS as LAST_INTERVAL_MS,
    fetch_binance_history,
    load_candles_csv,
    save_candles_csv,
    validate_candle_sequence,
)
from research.btc_lab.binance_mark_data import (
    INTERVAL_MS as MARK_INTERVAL_MS,
    fetch_mark_price_rest_history,
    load_mark_price_csv,
    save_mark_price_csv,
    validate_mark_price_sequence,
)


def _merge_tail(existing, tail, interval, interval_ms, validator):
    if not tail:
        return existing
    if int(tail[0]["open_time_ms"]) != int(existing[-1]["open_time_ms"]) + interval_ms:
        raise ValueError(f"{interval} REST tail does not continue archive without a gap")
    combined = existing + tail
    validator(combined, interval)
    return combined


def _http_status(exc):
    return getattr(getattr(exc, "response", None), "status_code", None)


def _write_status(mark_root, diagnostics):
    mark_root.mkdir(parents=True, exist_ok=True)
    path = mark_root / "forward_live_tail_status.json"
    path.write_text(json.dumps(diagnostics, indent=2), encoding="utf-8")
    return path


def collect_live_tail(last_price_dir, mark_price_dir, *, now_ms=None, require_after_ms=None):
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    last_root, mark_root = Path(last_price_dir), Path(mark_price_dir)
    intervals = ("15m", "1h", "4h")
    diagnostics = {
        "status": "STARTED",
        "rest_source": "binance_usdm_public_market_data",
        "last_price": {},
        "mark_price": {},
        "latest_closed": {},
        "required_after_boundary_ms": require_after_ms,
        "rest_restriction": None,
    }
    existing_by_interval = {}
    tails_by_interval = {}

    # Read all archive snapshots before requesting anything. No file is changed
    # unless both public REST sources return a valid contiguous tail for all TFs.
    for interval in intervals:
        last_path = last_root / f"binance_btcusdt_{interval}.csv"
        mark_path = mark_root / f"binance_btcusdt_mark_{interval}.csv"
        last_existing = load_candles_csv(last_path, interval)
        mark_existing = load_mark_price_csv(mark_path, interval, allow_gaps=True)
        existing_by_interval[interval] = (last_path, mark_path, last_existing, mark_existing)
        diagnostics["latest_closed"][interval] = {
            "last_price_ms": int(last_existing[-1]["close_time_ms"]),
            "mark_price_ms": int(mark_existing[-1]["close_time_ms"]),
        }

    try:
        for interval in intervals:
            _, _, last_existing, mark_existing = existing_by_interval[interval]
            last_start = int(last_existing[-1]["open_time_ms"]) + LAST_INTERVAL_MS[interval]
            mark_start = int(mark_existing[-1]["open_time_ms"]) + MARK_INTERVAL_MS[interval]
            last_tail = (
                fetch_binance_history(
                    interval, start_time_ms=last_start, end_time_ms=now_ms, now_ms=now_ms
                )
                if last_start <= now_ms else []
            )
            mark_tail = fetch_mark_price_rest_history(
                interval, start_time_ms=mark_start, end_time_ms=now_ms, now_ms=now_ms
            )
            last_combined = _merge_tail(
                last_existing, last_tail, interval, LAST_INTERVAL_MS[interval],
                validate_candle_sequence,
            )
            mark_combined = _merge_tail(
                mark_existing, mark_tail, interval, MARK_INTERVAL_MS[interval],
                lambda rows, tf: validate_mark_price_sequence(rows, tf, allow_gaps=True),
            )
            tails_by_interval[interval] = (last_tail, mark_tail, last_combined, mark_combined)
    except requests.RequestException as exc:
        status = _http_status(exc)
        if status == 451:
            diagnostics["status"] = "BLOCKED_HTTP_451"
            diagnostics["rest_restriction"] = {
                "http_status": 451,
                "meaning": "Public REST access unavailable from this runner location.",
                "bypass_attempted": False,
            }
        elif isinstance(exc, (requests.ConnectionError, requests.Timeout)):
            diagnostics["status"] = "REST_UNAVAILABLE_NETWORK"
            diagnostics["rest_restriction"] = {
                "http_status": None,
                "meaning": "Public REST connection was unavailable from the runner.",
                "error_type": type(exc).__name__,
                "bypass_attempted": False,
            }
        else:
            raise
        boundary = int(require_after_ms) if require_after_ms is not None else None
        diagnostics["required_after_boundary_met"] = (
            all(
                diagnostics["latest_closed"]["15m"][key] > boundary
                for key in ("last_price_ms", "mark_price_ms")
            ) if boundary is not None else None
        )
        _write_status(mark_root, diagnostics)
        return diagnostics

    # Commit all intervals only after both sources passed validation.
    for interval in intervals:
        last_path, mark_path, _, _ = existing_by_interval[interval]
        last_tail, mark_tail, last_combined, mark_combined = tails_by_interval[interval]
        save_candles_csv(last_path, last_combined, interval)
        save_mark_price_csv(mark_path, mark_combined, interval, allow_gaps=True)
        diagnostics["last_price"][interval] = len(last_tail)
        diagnostics["mark_price"][interval] = len(mark_tail)
        diagnostics["latest_closed"][interval] = {
            "last_price_ms": int(last_combined[-1]["close_time_ms"]),
            "mark_price_ms": int(mark_combined[-1]["close_time_ms"]),
        }

    diagnostics["status"] = "REST_TAIL_COLLECTED"
    boundary = int(require_after_ms) if require_after_ms is not None else None
    diagnostics["required_after_boundary_met"] = (
        all(
            diagnostics["latest_closed"]["15m"][key] > boundary
            for key in ("last_price_ms", "mark_price_ms")
        ) if boundary is not None else None
    )
    _write_status(mark_root, diagnostics)
    if boundary is not None and not diagnostics["required_after_boundary_met"]:
        raise RuntimeError(
            f"no fully closed 15m candle after frozen boundary {boundary}"
        )
    return diagnostics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--last-price-dir", default="data/btc_usdm_history")
    parser.add_argument("--mark-price-dir", default="data/btc_usdm_mark_price_history")
    parser.add_argument("--require-after-ms", type=int)
    args = parser.parse_args()
    result = collect_live_tail(
        args.last_price_dir, args.mark_price_dir, require_after_ms=args.require_after_ms
    )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
