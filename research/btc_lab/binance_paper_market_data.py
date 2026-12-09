"""Read-only Binance USD-M metadata and funding snapshot collector for paper research."""
from __future__ import annotations
import time
import requests
from research.btc_lab.paper_market_costs import MarketCostDataError
BASE_URL = "https://fapi.binance.com"

class BinancePaperDataUnavailable(RuntimeError):
    """Official public endpoint data could not be collected completely."""

def _json(get, path, params=None):
    response = get(BASE_URL + path, params=params or {}, timeout=15)
    response.raise_for_status()
    return response.json()

def collect_paper_market_inputs(*, expected_funding_times_ms, as_of_ms=None, request_get=None):
    """Fetch official exchangeInfo and exact funding timestamps; never use cached guesses.

    The caller supplies the complete funding schedule for the proposed holding
    horizon. This function only returns a snapshot; it never submits orders.
    """
    get = request_get or requests.get
    now = int(time.time() * 1000) if as_of_ms is None else as_of_ms
    if not isinstance(now, int) or isinstance(now, bool) or now < 0:
        raise MarketCostDataError("INVALID_COLLECTION_TIMESTAMP")
    if not isinstance(expected_funding_times_ms, list) or not expected_funding_times_ms:
        raise MarketCostDataError("EXPECTED_FUNDING_SCHEDULE_REQUIRED")
    try:
        info = _json(get, "/fapi/v1/exchangeInfo")
        symbols = [row for row in info.get("symbols", []) if row.get("symbol") == "BTCUSDT"]
        if len(symbols) != 1:
            raise BinancePaperDataUnavailable("BTCUSDT_CONTRACT_NOT_UNIQUE")
        raw = symbols[0]
        metadata = {key: raw.get(key) for key in ("symbol", "contractType", "status", "quoteAsset", "marginAsset", "filters")}
        metadata.update({"source": "binance_usdm_exchange_info", "retrieved_at_ms": now})
        records = []
        for funding_time in expected_funding_times_ms:
            rows = _json(get, "/fapi/v1/fundingRate", {"symbol": "BTCUSDT", "startTime": funding_time, "endTime": funding_time, "limit": 10})
            matches = [row for row in rows if int(row.get("fundingTime", -1)) == funding_time]
            if len(matches) != 1:
                raise BinancePaperDataUnavailable("FUNDING_TIMESTAMP_NOT_UNIQUELY_AVAILABLE")
            row = matches[0]
            records.append({"source": "binance_usdm_funding_rate", "funding_time_ms": funding_time, "funding_rate": row.get("fundingRate"), "mark_price": row.get("markPrice")})
        return {"contract_metadata": metadata, "funding_records": records, "collected_at_ms": now, "source": "binance_usdm_public_rest", "order_submitted": False}
    except (requests.RequestException, ValueError, TypeError, KeyError) as exc:
        raise BinancePaperDataUnavailable("OFFICIAL_BINANCE_DATA_UNAVAILABLE") from exc
