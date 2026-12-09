#!/usr/bin/env python3
"""Collect checksum-verified BTCUSDT USD-M mark-price OHLC archives."""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time

from research.btc_lab.binance_mark_data import (
    fetch_mark_price_history,
    save_mark_price_csv,
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=1095)
    parser.add_argument("--data-dir", default="data/btc_usdm_mark_price_history")
    args = parser.parse_args()
    if not 1 <= args.days <= 3650:
        parser.error("--days must be between 1 and 3650")
    end_ms = int(time.time() * 1000)
    start_ms = end_ms - args.days * 24 * 60 * 60 * 1000
    intervals = ("15m", "1h", "4h")
    diagnostics = {interval: {} for interval in intervals}

    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {
            interval: pool.submit(
                fetch_mark_price_history,
                interval,
                start_time_ms=start_ms,
                end_time_ms=end_ms,
                diagnostics=diagnostics[interval],
            )
            for interval in intervals
        }
        datasets = {interval: future.result() for interval, future in futures.items()}

    root = Path(args.data_dir)
    root.mkdir(parents=True, exist_ok=True)
    manifest = {
        "symbol": "BTCUSDT",
        "source": "binance_usdm_mark_price",
        "requested_days": args.days,
        "requested_start_ms": start_ms,
        "requested_end_ms": end_ms,
        "intervals": {},
        "execution_replay_note": (
            "Never carry a replayed position across an unresolved mark-price gap. "
            "Do not fill missing mark-price bars from last-trade OHLC."
        ),
    }

    for interval in intervals:
        rows = datasets[interval]
        path = root / f"binance_btcusdt_mark_{interval}.csv"
        save_mark_price_csv(path, rows, interval, allow_gaps=True)
        interval_diagnostics = diagnostics[interval]
        interval_diagnostics["gap_windows_after_repair"] = (
            interval_diagnostics.get("remaining_gap_windows", [])
        )
        manifest["intervals"][interval] = interval_diagnostics
        print(
            f"{interval}: {len(rows)} mark candles "
            f"from {rows[0]['open_time_ms']} to {rows[-1]['close_time_ms']}; "
            f"recovered={interval_diagnostics.get('recovered_candles', 0)}; "
            f"unrepaired_gaps={len(interval_diagnostics.get('remaining_gap_windows', []))} "
            f"-> {path}"
        )

    manifest_path = root / "mark_price_collection_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Manifest: {manifest_path}")


if __name__ == "__main__":
    main()
