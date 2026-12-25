#!/usr/bin/env python3
"""Read-only HTMA signal-frequency comparison: 15m vs 1h on the same ~15.6-day window.
No Telegram, no lifecycle state, no position creation, and no exchange orders.
"""
import json, time, sys
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from htma_lifecycle import UNIVERSE
from htma_markittick import fetch_candles, closed_candles, validate_candles, calculate, INTERVAL_MS

LIMITS = {"15m": 1500, "1h": 375}
results = {}
errors = []
for tf, limit in LIMITS.items():
    rows = []
    for symbol in UNIVERSE:
        try:
            candles = closed_candles(fetch_candles(symbol, tf, limit), tf)
            ok, reason = validate_candles(candles, tf)
            if not ok:
                raise RuntimeError(f"{reason}; candles={len(candles)}")
            calc = calculate(candles)
            rows.append({"symbol": symbol, "candles": len(candles),
                         "last_closed_ms": int(candles[-1]["timestamp_ms"]) + INTERVAL_MS[tf],
                         "signals": calc.get("signals", [])})
        except Exception as exc:
            errors.append({"timeframe": tf, "symbol": symbol,
                           "error": f"{type(exc).__name__}: {str(exc)[:180]}"})
        time.sleep(0.12)
    results[tf] = rows

# Restrict both timeframes to the exact overlapping UTC interval.
ends = [r["last_closed_ms"] for tf in results for r in results[tf]]
common_end = min(ends) if ends else 0
window_ms = 15 * 24 * 60 * 60 * 1000
common_start = common_end - window_ms
summary = {}
per_symbol = {}
for tf, rows in results.items():
    counts = {"LONG": 0, "SHORT": 0}
    active_symbols = {"LONG": [], "SHORT": []}
    for row in rows:
        hits = [s for s in row["signals"]
                if common_start <= int(s["timestamp_ms"]) + INTERVAL_MS[tf] <= common_end]
        by_dir = {d: [s for s in hits if s["direction"] == d] for d in counts}
        per_symbol.setdefault(row["symbol"], {})[tf] = {
            "candles": row["candles"],
            "long_signals": len(by_dir["LONG"]),
            "short_signals": len(by_dir["SHORT"]),
            "latest_signal_utc": (datetime.fromtimestamp(max(int(s["timestamp_ms"]) + INTERVAL_MS[tf] for s in hits)/1000, timezone.utc).isoformat()
                                  if hits else None)
        }
        for d in counts:
            counts[d] += len(by_dir[d])
            if by_dir[d]:
                active_symbols[d].append(row["symbol"])
    summary[tf] = {
        "symbols_processed": len(rows),
        "signals_long": counts["LONG"], "signals_short": counts["SHORT"],
        "symbols_with_long": active_symbols["LONG"],
        "symbols_with_short": active_symbols["SHORT"],
        "median_candles": sorted([r["candles"] for r in rows])[len(rows)//2] if rows else 0
    }
report = {
    "mode": "READ_ONLY_FREQUENCY_DIAGNOSTIC_NOT_PROFITABILITY_BACKTEST",
    "window_start_utc": datetime.fromtimestamp(common_start/1000, timezone.utc).isoformat() if common_end else None,
    "window_end_utc": datetime.fromtimestamp(common_end/1000, timezone.utc).isoformat() if common_end else None,
    "window_days": 15,
    "symbols_requested": len(UNIVERSE),
    "summary": summary,
    "per_symbol": per_symbol,
    "errors": errors,
    "safety": {"telegram_called": False, "state_file_read_or_written": False,
               "positions_created": False, "exchange_orders": False,
               "production_workflow_or_settings_changed": False}
}
Path("htma_timeframe_frequency_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(report, ensure_ascii=False, indent=2))
