#!/usr/bin/env python3
"""Backward-compatible entry point for the unified futures engine.

The old standalone radar referenced removed APIs and bypassed the news guard.
All scans now delegate to futures_alerts.main(), which owns risk, state,
idempotency, and fail-closed news checks.
"""
import os
import futures_alerts


def main() -> int:
    token = os.getenv("BOT_TOKEN", "").strip()
    channel = os.getenv("CHANNEL_ID", "").strip()
    if not token or not channel:
        print("[ERROR] BOT_TOKEN and CHANNEL_ID must be configured; no scan or send performed.")
        return 2
    futures_alerts.BOT_TOKEN = token
    futures_alerts.CHANNEL_ID = channel
    futures_alerts.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
