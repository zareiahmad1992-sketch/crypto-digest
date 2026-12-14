"""Historical, no-send replay of BOSWaves signal detection on XT futures candles.

This measures candle-close to the next scheduled 5-minute scan slot. It does NOT
call Telegram, alter live deduplication state, or place orders.
"""
from __future__ import annotations

import argparse
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path

from supertrend_extensions import (
    KLINE, _get_json, _timestamp_ms, parse_candles, calculate,
    select_top_performers, INTERVAL_MS,
)

SCAN_INTERVAL_MS = 300_000


def fetch_candles_range(symbol: str, interval: str, start_ms: int, end_ms: int,
                        fetch_json=_get_json, sleep=time.sleep) -> list[dict]:
    """Fetch a complete historical range backwards using XT startTime/endTime/limit."""
    if interval not in INTERVAL_MS:
        raise ValueError(f"Unsupported interval: {interval}")
    if start_ms >= end_ms:
        raise ValueError("start_ms must be earlier than end_ms")
    step = INTERVAL_MS[interval]
    cursor = end_ms
    collected: dict[int, dict] = {}
    pages = 0
    while cursor > start_ms:
        payload = fetch_json(KLINE, {
            "symbol": symbol, "interval": interval,
            "startTime": start_ms, "endTime": cursor, "limit": 1500,
        })
        rows = parse_candles(payload, symbol)
        pages += 1
        if not rows:
            break
        fresh = [c for c in rows if start_ms <= c["timestamp_ms"] < cursor]
        for candle in fresh:
            collected[candle["timestamp_ms"]] = candle
        oldest = min(c["timestamp_ms"] for c in fresh) if fresh else None
        if oldest is None or oldest >= cursor:
            break
        # A short page means the requested range has been exhausted.
        if len(rows) < 1500:
            break
        cursor = oldest
        sleep(0.05)
        if pages > 100:
            raise RuntimeError(f"Historical pagination safety limit reached for {symbol}")
    candles = [collected[k] for k in sorted(collected)]
    if not candles:
        raise RuntimeError(f"No historical candles returned for {symbol}")
    return candles


def next_scan_slot(candle_close_ms: int, scan_interval_ms: int = SCAN_INTERVAL_MS) -> int:
    """Conservative cron model: if a close coincides with a tick, use the following tick."""
    return (candle_close_ms // scan_interval_ms + 1) * scan_interval_ms


def replay_symbol(symbol: str, candles: list[dict], interval: str = "15m",
                  start_ms: int | None = None, end_ms: int | None = None) -> list[dict]:
    """Reconstruct flips from chronological closed candles; no future candle is consulted."""
    step = INTERVAL_MS[interval]
    closed = [c for c in sorted(candles, key=lambda x: x["timestamp_ms"])
              if c["timestamp_ms"] + step <= (end_ms or 2**63 - 1)]
    if len(closed) < 102:
        raise ValueError(f"{symbol}: only {len(closed)} closed candles; 102 required")
    calc = calculate(closed)
    events = []
    for flip in calc["flips"]:
        close_ms = int(flip["timestamp_ms"]) + step
        if start_ms is not None and close_ms < start_ms:
            continue
        if end_ms is not None and close_ms > end_ms:
            continue
        detect_ms = next_scan_slot(close_ms)
        direction = "LONG" if flip["direction"] == "bullish" else "SHORT"
        events.append({
            "symbol": symbol, "direction": direction,
            "candle_open_ms": int(flip["timestamp_ms"]),
            "candle_close_ms": close_ms,
            "simulated_detection_ms": detect_ms,
            "schedule_delay_seconds": (detect_ms - close_ms) / 1000,
            "signal_price": float(flip["flip_price"]),
            "stop": flip.get("stop_line"),
            "targets": [{"index": int(t["index"]), "price": float(t["price"])}
                        for t in flip.get("targets", [])],
            "trade_id": f"{symbol}:{flip['timestamp_ms']}",
            "delivery_mode": "simulated_only_no_telegram",
        })
    return events


def summarize(events: list[dict], symbols: list[str], start_ms: int, end_ms: int) -> dict:
    delays = [e["schedule_delay_seconds"] for e in events]
    counts = {s: sum(1 for e in events if e["symbol"] == s) for s in symbols}
    return {
        "mode": "historical_delivery_replay_no_telegram_no_orders",
        "timeframe": "15m", "scan_schedule": "every 5 minutes; conservative next strictly later slot",
        "start_utc": datetime.fromtimestamp(start_ms / 1000, timezone.utc).isoformat(),
        "end_utc": datetime.fromtimestamp(end_ms / 1000, timezone.utc).isoformat(),
        "symbols_requested": len(symbols), "symbols_with_signals": sum(v > 0 for v in counts.values()),
        "symbols_without_signals": sum(v == 0 for v in counts.values()),
        "signals_reconstructed": len(events),
        "simulated_messages": len(events),
        "telegram_api_calls": 0,
        "duplicate_trade_ids": len(events) - len({e["trade_id"] for e in events}),
        "schedule_delay_seconds": {
            "min": min(delays) if delays else None,
            "median": sorted(delays)[len(delays)//2] if delays else None,
            "max": max(delays) if delays else None,
            "note": "Schedule-only estimate; GitHub Actions queue/startup/network/API latency is not represented.",
        },
        "per_symbol": counts,
        "limitations": [
            "Universe is the current top-40 selection replayed backward, not point-in-time historical membership.",
            "A 5-minute cron slot is modeled conservatively as the next strictly later slot.",
            "Actual GitHub Actions startup, network, Telegram API acceptance, and device receipt are not measurable historically.",
            "No historical messages are sent; this run never reads or writes live Telegram deduplication state.",
        ],
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--days", type=int, default=30)
    p.add_argument("--limit", type=int, default=40)
    p.add_argument("--timeframe", choices=["15m"], default="15m")
    p.add_argument("--symbols", default="", help="Optional comma-separated XT symbols")
    p.add_argument("--output", default="artifacts/boswaves_historical_delivery_backtest.json")
    args = p.parse_args()
    if args.days < 2 or args.days > 180:
        p.error("--days must be between 2 and 180")
    end_ms = int(time.time() * 1000)
    start_ms = end_ms - args.days * 24 * 60 * 60 * 1000
    symbols = [x.strip().lower() for x in args.symbols.split(",") if x.strip()]
    if not symbols:
        symbols = [x["symbol"] for x in select_top_performers(limit=args.limit)]
    all_events, errors = [], []
    for i, symbol in enumerate(symbols, 1):
        try:
            candles = fetch_candles_range(symbol, args.timeframe, start_ms - 110 * INTERVAL_MS[args.timeframe], end_ms)
            all_events.extend(replay_symbol(symbol, candles, args.timeframe, start_ms, end_ms))
            print(f"[{i}/{len(symbols)}] {symbol}: {len(candles)} candles")
        except Exception as exc:
            errors.append({"symbol": symbol, "error": f"{type(exc).__name__}: {str(exc)[:240]}"})
            print(f"[{i}/{len(symbols)}] {symbol}: ERROR {exc}")
    report = summarize(all_events, symbols, start_ms, end_ms)
    report["errors"] = errors
    report["symbols_successfully_scanned"] = len(symbols) - len(errors)
    report["events"] = all_events
    report["generated_at_utc"] = datetime.now(timezone.utc).isoformat()
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "events"}, ensure_ascii=False, indent=2))
    if errors:
        raise SystemExit(f"{len(errors)} symbol(s) failed; inspect report artifact")


if __name__ == "__main__":
    main()
