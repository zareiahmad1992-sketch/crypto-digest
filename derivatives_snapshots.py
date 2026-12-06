#!/usr/bin/env python3
"""Timestamped XT public derivatives snapshots for future research; never places orders."""
import json
import os
import time
from datetime import datetime, timezone

import futures_alerts as fa

OUT = os.getenv("DERIVATIVES_SNAPSHOT_FILE", "data/derivatives_snapshots.jsonl")


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def fetch_snapshot(symbol, fetched_ms=None):
    fetched_ms = int(fetched_ms or fa.now_ms())
    funding = fa.http_get_json(
        f"{fa.XT_API_BASE}/future/market/v1/public/q/funding-rate-record",
        {"symbol": symbol, "limit": 10}, retries=1, timeout=12,
    )
    depth = fa.http_get_json(
        f"{fa.XT_API_BASE}/future/market/v1/public/q/depth",
        {"symbol": symbol, "level": 20}, retries=1, timeout=12,
    )
    funding_result = funding.get("result", {}) if isinstance(funding, dict) else {}
    funding_rows = funding_result.get("items", []) if isinstance(funding_result, dict) else []
    depth_result = depth.get("result", {}) if isinstance(depth, dict) else {}
    bids = depth_result.get("a", []) if isinstance(depth_result, dict) else []
    asks = depth_result.get("b", []) if isinstance(depth_result, dict) else []
    def levels(items):
        out = []
        for item in items or []:
            try:
                price = number(item[0] if isinstance(item, (list, tuple)) else item.get("p"))
                qty = number(item[1] if isinstance(item, (list, tuple)) else item.get("v"))
                if price and qty is not None:
                    out.append((price, qty))
            except (TypeError, ValueError, IndexError):
                continue
        return out
    bid_levels, ask_levels = levels(bids), levels(asks)
    best_bid = max((x[0] for x in bid_levels), default=None)
    best_ask = min((x[0] for x in ask_levels), default=None)
    mid = (best_bid + best_ask) / 2 if best_bid and best_ask and best_ask >= best_bid else None
    bid_depth = sum(p * q for p, q in bid_levels)
    ask_depth = sum(p * q for p, q in ask_levels)
    spread_bps = ((best_ask - best_bid) / mid * 10000) if mid else None
    imbalance = ((bid_depth - ask_depth) / (bid_depth + ask_depth)) if bid_depth + ask_depth else None
    records = []
    for row in funding_rows:
        if not isinstance(row, dict):
            continue
        records.append({
            "source_timestamp": row.get("createdTime"),
            "funding_rate": number(row.get("fundingRate")),
            "collection_interval_sec": row.get("collectionInternal"),
            "record_id": row.get("id"),
        })
    return {
        "schema_version": 1, "symbol": symbol, "fetched_at_ms": fetched_ms,
        "fetched_at_utc": datetime.fromtimestamp(fetched_ms / 1000, timezone.utc).isoformat(),
        "funding_history": records,
        "orderbook": {
            "source_timestamp": depth_result.get("t") if isinstance(depth_result, dict) else None,
            "best_bid": best_bid, "best_ask": best_ask, "mid": mid,
            "spread_bps": spread_bps, "bid_depth_quote": bid_depth,
            "ask_depth_quote": ask_depth, "depth_imbalance": imbalance,
            "levels_requested": 20, "levels_received": min(len(bid_levels), len(ask_levels)),
        },
        "open_interest": {
            "available": False,
            "reason": "XT open-interest endpoint documentation requires signed validation headers; no private credentials used",
        },
        "validity": {
            "funding_available": bool(records),
            "depth_available": bool(best_bid and best_ask and mid),
            "depth_stale": bool(depth_result.get("t") and abs(fetched_ms - int(depth_result["t"])) > 120000),
        },
    }


def append_unique(rows, path=OUT):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    seen = set()
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    old = json.loads(line)
                    seen.add((old.get("symbol"), old.get("fetched_at_ms")))
                except json.JSONDecodeError:
                    continue
    count = 0
    with open(path, "a", encoding="utf-8") as f:
        for row in rows:
            key = (row["symbol"], row["fetched_at_ms"])
            if key in seen:
                continue
            f.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
            seen.add(key)
            count += 1
    return count


def main():
    symbols = fa.get_liquid_symbols(max(12, min(50, int(os.getenv("MAX_SCAN_SYMBOLS", "50")))))
    rows = []
    for symbol in symbols:
        try:
            rows.append(fetch_snapshot(symbol))
        except Exception as exc:
            rows.append({
                "schema_version": 1, "symbol": symbol, "fetched_at_ms": fa.now_ms(),
                "error": type(exc).__name__, "validity": {"funding_available": False, "depth_available": False},
                "open_interest": {"available": False, "reason": "not queried; signed credentials required"},
            })
        time.sleep(0.12)
    written = append_unique(rows)
    print(json.dumps({
        "symbols": len(symbols), "snapshots_written": written,
        "funding_available": sum(x.get("validity", {}).get("funding_available", False) for x in rows),
        "depth_available": sum(x.get("validity", {}).get("depth_available", False) for x in rows),
        "open_interest_available": 0,
        "output": OUT,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
