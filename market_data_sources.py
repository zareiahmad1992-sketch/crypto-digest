"""Market-data adapters and quality metadata.

Only documented/public endpoints are used here. Website scraping is intentionally
not treated as a stable API; integrations must be enabled explicitly and monitored.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from typing import Any
import time
import requests


@dataclass
class Observation:
    source: str
    symbol: str
    value: float | None
    fetched_at: str
    source_timestamp: str | None = None
    valid: bool = False
    stale: bool = True
    error: str | None = None

    def to_dict(self):
        return asdict(self)


def observation(source: str, symbol: str, value: Any, max_age_seconds: int = 120,
                source_timestamp: str | None = None, error: str | None = None) -> Observation:
    now = datetime.now(timezone.utc)
    try:
        number = float(value)
        valid = number > 0 and number < float("inf")
    except (TypeError, ValueError):
        number, valid = None, False
    fetched = now.isoformat()
    stale = not valid
    if source_timestamp:
        try:
            stamp = datetime.fromisoformat(source_timestamp.replace("Z", "+00:00"))
            stale = (now - stamp).total_seconds() > max_age_seconds
        except ValueError:
            stale = True
    else:
        stale = not valid
    return Observation(source, symbol, number, fetched, source_timestamp, valid, stale, error)


def fetch_json(url: str, params: dict | None = None, timeout: int = 8):
    response = requests.get(url, params=params, timeout=timeout, headers={"User-Agent": "CryptoDigest/1.0"})
    response.raise_for_status()
    return response.json()


def binance_futures_sentiment(symbol: str = "BTCUSDT") -> dict:
    """Public funding/open-interest snapshot; no account credentials required."""
    base = "https://fapi.binance.com/fapi/v1"
    premium = fetch_json(f"{base}/premiumIndex", {"symbol": symbol})
    oi = fetch_json(f"{base}/openInterest", {"symbol": symbol})
    return {
        "symbol": symbol,
        "mark_price": float(premium["markPrice"]),
        "last_funding_rate": float(premium["lastFundingRate"]),
        "next_funding_time": int(premium["nextFundingTime"]),
        "open_interest_contracts": float(oi["openInterest"]),
        "observed_at": datetime.now(timezone.utc).isoformat(),
    }


def source_health(observations: list[Observation]) -> dict:
    valid = [x for x in observations if x.valid and not x.stale]
    values = [x.value for x in valid if x.value is not None]
    disagreement_pct = None
    if len(values) >= 2 and min(values) > 0:
        disagreement_pct = (max(values) - min(values)) / min(values) * 100
    return {
        "sources_total": len(observations),
        "sources_usable": len(valid),
        "disagreement_pct": disagreement_pct,
        "observations": [x.to_dict() for x in observations],
        "safe_to_trade": bool(valid) and (disagreement_pct is None or disagreement_pct <= 1.0),
    }
