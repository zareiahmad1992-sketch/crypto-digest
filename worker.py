#!/usr/bin/env python3
"""Persistent polling runner for the futures radar.

Mount DATA_DIR on durable storage. This process is intentionally single-instance
per shared volume; it never submits exchange orders.
"""
from __future__ import annotations

import fcntl
import os
import signal
import sys
import time
from pathlib import Path

import futures_alerts

RUNNING = True


def _stop(_signum, _frame):
    global RUNNING
    RUNNING = False


def main() -> int:
    global RUNNING
    data_dir = Path(futures_alerts.DATA_DIR)
    data_dir.mkdir(parents=True, exist_ok=True)
    lock_path = data_dir / "futures_worker.lock"
    lock_handle = lock_path.open("w", encoding="utf-8")
    try:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("[WORKER] another worker already owns the data volume; exiting", flush=True)
        return 2

    interval = max(10, int(os.getenv("WORKER_SCAN_INTERVAL_SEC", "15")))
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    print(f"[WORKER] persistent radar started; interval={interval}s; universe={futures_alerts.MAX_SCAN_SYMBOLS}", flush=True)
    while RUNNING:
        started = time.monotonic()
        try:
            futures_alerts.main()
        except Exception as exc:
            print(f"[WORKER] scan failed: {type(exc).__name__}: {exc}", flush=True)
        elapsed = time.monotonic() - started
        wait = max(0.0, interval - elapsed)
        deadline = time.monotonic() + wait
        while RUNNING and time.monotonic() < deadline:
            time.sleep(min(1.0, max(0.0, deadline - time.monotonic())))
    print("[WORKER] graceful shutdown", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
