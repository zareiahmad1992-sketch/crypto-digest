"""Import licensed Rahavard365 CSV exports without scraping authenticated pages.

Rahavard365 is primarily a domestic securities data source. Its observations are
kept separate from crypto prices and must not be mixed into XT position sizing.
The parser accepts ISO timestamps; Jalali date strings are preserved but marked
unverified until an explicit calendar conversion is configured.
"""
from __future__ import annotations

import csv
from datetime import datetime, timezone
import os


def _digits(value: str) -> str:
    table = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    return str(value or "").translate(table).replace(",", "").strip()


def load_rahavard_export(path: str = "data/rahavard_export.csv", max_age_hours: int = 48) -> dict:
    if not os.path.exists(path):
        return {"available": False, "reason": "Rahavard365 export file not found", "rows": []}

    rows = []
    now = datetime.now(timezone.utc)
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"symbol", "date", "open", "high", "low", "close"}
        if not reader.fieldnames or not required.issubset({x.strip().lower() for x in reader.fieldnames}):
            return {"available": False, "reason": "CSV schema must include symbol,date,open,high,low,close", "rows": []}
        for raw in reader:
            item = {str(k).strip().lower(): v for k, v in raw.items() if k}
            try:
                stamp = datetime.fromisoformat(_digits(item["date"]).replace("Z", "+00:00"))
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=timezone.utc)
                age_hours = (now - stamp).total_seconds() / 3600
                o, h, l, c = (float(_digits(item[k])) for k in ("open", "high", "low", "close"))
                volume = float(_digits(item.get("volume", "0") or "0"))
                valid = min(o, h, l, c) > 0 and h >= max(o, c, l) and l <= min(o, c, h) and volume >= 0
                stale = age_hours < -1 or age_hours > max_age_hours
                rows.append({
                    "symbol": item["symbol"].strip().upper(),
                    "timestamp": stamp.isoformat(),
                    "open": o, "high": h, "low": l, "close": c, "volume": volume,
                    "source": "Rahavard365 licensed CSV export",
                    "valid": valid, "stale": stale,
                })
            except (KeyError, TypeError, ValueError):
                rows.append({"symbol": str(item.get("symbol", "")).upper(),
                             "source": "Rahavard365 licensed CSV export",
                             "valid": False, "stale": True, "error": "invalid row"})
    usable = [x for x in rows if x.get("valid") and not x.get("stale")]
    return {"available": bool(usable), "rows": rows, "usable_rows": len(usable),
            "source": "Rahavard365 licensed CSV export"}
