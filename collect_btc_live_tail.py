"""Append today's fully closed Binance USD-M REST candles to archive data.

Historical archives remain checksum-verified; only the current-day tail comes
from public REST endpoints. Last Price and Mark Price remain separate datasets.
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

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


def collect_live_tail(last_price_dir, mark_price_dir, *, now_ms=None, require_after_ms=None):
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    last_root, mark_root = Path(last_price_dir), Path(mark_price_dir)
    diagnostics = {"last_price": {}, "mark_price": {}, "latest_closed": {}}
    for interval in ("15m", "1h", "4h"):
        last_path = last_root / f"binance_btcusdt_{interval}.csv"
        mark_path = mark_root / f"binance_btcusdt_mark_{interval}.csv"
        last_existing = load_candles_csv(last_path, interval)
        mark_existing = load_mark_price_csv(mark_path, interval, allow_gaps=True)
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
        save_candles_csv(last_path, last_combined, interval)
        save_mark_price_csv(mark_path, mark_combined, interval, allow_gaps=True)
        diagnostics["last_price"][interval] = len(last_tail)
        diagnostics["mark_price"][interval] = len(mark_tail)
        diagnostics["latest_closed"][interval] = {
            "last_price_ms": int(last_combined[-1]["close_time_ms"]),
            "mark_price_ms": int(mark_combined[-1]["close_time_ms"]),
        }

    if require_after_ms is not None:
        boundary = int(require_after_ms)
        for source in ("last_price_ms", "mark_price_ms"):
            latest = diagnostics["latest_closed"]["15m"][source]
            if latest <= boundary:
                raise RuntimeError(
                    f"{source} has no fully closed 15m candle after frozen boundary {boundary}"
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
    print(result)


if __name__ == "__main__":
    main()
