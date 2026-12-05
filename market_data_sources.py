"""Market-data adapters and quality metadata.

Only documented/public endpoints are used here. Website scraping is intentionally
not treated as a stable API; integrations must be enabled explicitly and monitored.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from typing import Any
import time
import os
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


def coinglass_futures_snapshot(symbols: list[str] | None = None) -> dict:
    """Fetch aggregated CoinGlass futures metrics (requires a subscribed API key).

    Endpoint fields are returned as received to avoid silently changing units.
    Caller must validate each field, timestamp and exchange coverage before scoring.
    """
    api_key = os.getenv("COINGLASS_API_KEY", "").strip()
    if not api_key:
        return {"available": False, "reason": "COINGLASS_API_KEY is not configured"}
    params = {"per_page": 100, "page": 1}
    if symbols:
        params["symbol_list"] = ",".join(sorted({str(x).upper() for x in symbols}))
    try:
        response = requests.get(
            "https://open-api-v4.coinglass.com/api/futures/coins-markets",
            headers={"CG-API-KEY": api_key, "accept": "application/json"},
            params=params, timeout=12,
        )
        response.raise_for_status()
        body = response.json()
        if isinstance(body, dict) and str(body.get("code")) == "0" and isinstance(body.get("data"), list):
            return {
                "available": True,
                "source": "CoinGlass API V4 coin markets",
                "fetched_at": datetime.now(timezone.utc).isoformat(),
                "data": body["data"],
            }

        # Coin markets requires Standard+. Pair markets is available on all plans.
        # Limit fallback calls to a small, liquid watchlist to respect API quotas.
        fallback_symbols = list(dict.fromkeys(str(x).upper() for x in (symbols or ["BTC", "ETH", "SOL", "BNB", "XRP", "DOGE", "ADA", "AVAX"])[:8]))
        fallback_rows = []
        for coin in fallback_symbols:
            pair_response = requests.get(
                "https://open-api-v4.coinglass.com/api/futures/pairs-markets",
                headers={"CG-API-KEY": api_key, "accept": "application/json"},
                params={"symbol": coin}, timeout=12,
            )
            pair_response.raise_for_status()
            pair_body = pair_response.json()
            if isinstance(pair_body, dict) and str(pair_body.get("code")) == "0" and isinstance(pair_body.get("data"), list):
                fallback_rows.extend(pair_body["data"])
        if fallback_rows:
            return {
                "available": True,
                "source": "CoinGlass API V4 pair markets (multi-exchange)",
                "fetched_at": datetime.now(timezone.utc).isoformat(),
                "data": fallback_rows,
            }
        reason = body.get("msg", "CoinGlass returned an unsuccessful or malformed payload") if isinstance(body, dict) else "Malformed response"
        return {"available": False, "reason": str(reason)[:200]}
    except requests.RequestException as exc:
        return {"available": False, "reason": f"CoinGlass request failed: {type(exc).__name__}"}
    except (ValueError, TypeError):
        return {"available": False, "reason": "CoinGlass returned invalid JSON"}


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
