#!/usr/bin/env python3
"""Collect checksum-verified BTCUSDT USD-M mark-price OHLC archives."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time

from research.btc_lab.binance_mark_data import (
    fetch_mark_price_history, save_mark_price_csv,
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
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {
            interval: pool.submit(
                fetch_mark_price_history, interval,
                start_time_ms=start_ms, end_time_ms=end_ms,
            )
            for interval in intervals
        }
        datasets = {interval: future.result() for interval, future in futures.items()}

    root = Path(args.data_dir)
    for interval, rows in datasets.items():
        path = root / f"binance_btcusdt_mark_{interval}.csv"
        save_mark_price_csv(path, rows, interval)
        print(
            f"{interval}: {len(rows)} mark candles from "
            f"{rows[0]['open_time_ms']} to {rows[-1]['close_time_ms']} -> {path}"
        )


if __name__ == "__main__":
    main()
