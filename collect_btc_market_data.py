#!/usr/bin/env python3
"""Collect isolated, closed BTCUSDT USD-M candles for reproducible research."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time

from btc_binance_data import fetch_binance_history, save_candles_csv


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=370)
    parser.add_argument("--data-dir", default="data/btc_usdm_history")
    parser.add_argument("--limit", type=int, default=1000)
    args = parser.parse_args()
    if not 1 <= args.days <= 3650:
        parser.error("--days must be between 1 and 3650")

    end_ms = int(time.time() * 1000)
    start_ms = end_ms - args.days * 24 * 60 * 60 * 1000
    intervals = ("15m", "1h", "4h")
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {
            interval: pool.submit(
                fetch_binance_history,
                interval,
                start_time_ms=start_ms,
                end_time_ms=end_ms,
                limit=args.limit,
            )
            for interval in intervals
        }
        data = {interval: future.result() for interval, future in futures.items()}

    root = Path(args.data_dir)
    for interval in intervals:
        candles = data[interval]
        if not candles:
            raise RuntimeError(f"No closed Binance BTCUSDT {interval} candles returned")
        path = root / f"binance_btcusdt_{interval}.csv"
        save_candles_csv(path, candles, interval)
        print(
            f"{interval}: {len(candles)} closed candles "
            f"from {candles[0]['open_time_ms']} to {candles[-1]['close_time_ms']} "
            f"-> {path}"
        )


if __name__ == "__main__":
    main()
