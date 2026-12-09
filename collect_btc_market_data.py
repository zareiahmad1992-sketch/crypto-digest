#!/usr/bin/env python3
"""Collect verified BTCUSDT USD-M candles and separate BTC DVOL context."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time

from btc_binance_data import fetch_binance_archive_history, save_candles_csv
from btc_dvol_data import fetch_deribit_dvol_history, save_dvol_csv


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=1095)
    parser.add_argument("--data-dir", default="data/btc_usdm_history")
    parser.add_argument("--skip-dvol", action="store_true",
                        help="collect Binance candles only; omit Deribit DVOL")
    args = parser.parse_args()
    if not 1 <= args.days <= 3650:
        parser.error("--days must be between 1 and 3650")

    end_ms = int(time.time() * 1000)
    start_ms = end_ms - args.days * 24 * 60 * 60 * 1000
    intervals = ("15m", "1h", "4h")
    with ThreadPoolExecutor(max_workers=4 if not args.skip_dvol else 3) as pool:
        futures = {
            interval: pool.submit(
                fetch_binance_archive_history,
                interval,
                start_time_ms=start_ms,
                end_time_ms=end_ms,
            )
            for interval in intervals
        }
        dvol_future = None if args.skip_dvol else pool.submit(
            fetch_deribit_dvol_history,
            start_time_ms=start_ms,
            end_time_ms=end_ms,
            resolution="3600",
        )
        data = {interval: future.result() for interval, future in futures.items()}
        dvol = dvol_future.result() if dvol_future else None

    root = Path(args.data_dir)
    for interval in intervals:
        candles = data[interval]
        path = root / f"binance_btcusdt_{interval}.csv"
        save_candles_csv(path, candles, interval)
        print(
            f"{interval}: {len(candles)} closed Binance USD-M candles "
            f"from {candles[0]['open_time_ms']} to {candles[-1]['close_time_ms']} "
            f"-> {path}"
        )

    if dvol is not None:
        path = root / "deribit_btc_dvol_1h.csv"
        save_dvol_csv(path, dvol, "3600")
        print(
            f"DVOL 1h: {len(dvol)} closed Deribit candles "
            f"from {dvol[0]['open_time_ms']} to {dvol[-1]['close_time_ms']} "
            f"(latest close {dvol[-1]['close_iv_pct']:.2f}% annualized) -> {path}"
        )
    else:
        print("DVOL collection skipped by request.")


if __name__ == "__main__":
    main()
