"""Paper-only contract constraint and funding-cost validation helpers.

Inputs must come from timestamped, verified Binance USD-M metadata/funding
records. Missing or stale inputs are unknown, never silently defaulted.
"""
from __future__ import annotations

import math


class MarketCostDataError(ValueError):
    """Raised when exchange metadata or funding inputs cannot be trusted."""


def _finite_positive(value, field):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise MarketCostDataError(f"INVALID_{field}") from exc
    if not math.isfinite(number) or number <= 0:
        raise MarketCostDataError(f"INVALID_{field}")
    return number


def validate_usdm_contract_metadata(metadata, *, as_of_ms, max_age_ms=86_400_000):
    """Validate a fresh Binance USD-M BTCUSDT perpetual metadata snapshot."""
    if not isinstance(metadata, dict) or not metadata:
        raise MarketCostDataError("CONTRACT_METADATA_REQUIRED")
    if metadata.get("source") != "binance_usdm_exchange_info":
        raise MarketCostDataError("UNVERIFIED_CONTRACT_METADATA_SOURCE")
    retrieved = metadata.get("retrieved_at_ms")
    if not isinstance(retrieved, int) or isinstance(retrieved, bool) or retrieved < 0:
        raise MarketCostDataError("INVALID_METADATA_TIMESTAMP")
    if not isinstance(as_of_ms, int) or isinstance(as_of_ms, bool) or as_of_ms < retrieved:
        raise MarketCostDataError("INVALID_METADATA_AS_OF")
    if as_of_ms - retrieved > max_age_ms:
        raise MarketCostDataError("STALE_CONTRACT_METADATA")
    if metadata.get("symbol") != "BTCUSDT":
        raise MarketCostDataError("UNEXPECTED_CONTRACT_SYMBOL")
    if metadata.get("contractType") != "PERPETUAL" or metadata.get("status") != "TRADING":
        raise MarketCostDataError("CONTRACT_NOT_ACTIVE_PERPETUAL")
    if metadata.get("quoteAsset") != "USDT" or metadata.get("marginAsset") != "USDT":
        raise MarketCostDataError("UNEXPECTED_CONTRACT_ASSET")
    filters = metadata.get("filters")
    if not isinstance(filters, list):
        raise MarketCostDataError("CONTRACT_FILTERS_REQUIRED")
    by_type = {item.get("filterType"): item for item in filters if isinstance(item, dict)}
    price = by_type.get("PRICE_FILTER")
    lot = by_type.get("LOT_SIZE")
    market_lot = by_type.get("MARKET_LOT_SIZE")
    if not isinstance(price, dict) or not isinstance(lot, dict) or not isinstance(market_lot, dict):
        raise MarketCostDataError("REQUIRED_CONTRACT_FILTER_MISSING")
    min_notional_filter = by_type.get("MIN_NOTIONAL") or by_type.get("NOTIONAL")
    if not isinstance(min_notional_filter, dict):
        raise MarketCostDataError("MIN_NOTIONAL_FILTER_REQUIRED")
    result = {
        "symbol": "BTCUSDT",
        "tick_size": _finite_positive(price.get("tickSize"), "TICK_SIZE"),
        "min_price": _finite_positive(price.get("minPrice"), "MIN_PRICE"),
        "max_price": _finite_positive(price.get("maxPrice"), "MAX_PRICE"),
        "step_size": _finite_positive(lot.get("stepSize"), "STEP_SIZE"),
        "min_qty": _finite_positive(lot.get("minQty"), "MIN_QTY"),
        "max_qty": _finite_positive(lot.get("maxQty"), "MAX_QTY"),
        "market_step_size": _finite_positive(market_lot.get("stepSize"), "MARKET_STEP_SIZE"),
        "market_min_qty": _finite_positive(market_lot.get("minQty"), "MARKET_MIN_QTY"),
        "market_max_qty": _finite_positive(market_lot.get("maxQty"), "MARKET_MAX_QTY"),
        "min_notional": _finite_positive(min_notional_filter.get("notional", min_notional_filter.get("minNotional")), "MIN_NOTIONAL"),
        "metadata_retrieved_at_ms": retrieved,
        "metadata_age_ms": as_of_ms - retrieved,
        "order_submitted": False,
    }
    if result["min_price"] > result["max_price"] or result["min_qty"] > result["max_qty"]:
        raise MarketCostDataError("INCONSISTENT_CONTRACT_FILTER_RANGE")
    if result["market_min_qty"] > result["market_max_qty"]:
        raise MarketCostDataError("INCONSISTENT_MARKET_LOT_RANGE")
    return result



def validate_paper_order_constraints(contract, *, entry_price, stop_price, quantity_btc):
    """Check a proposed paper order against a previously validated contract snapshot."""
    if not isinstance(contract, dict) or contract.get("symbol") != "BTCUSDT":
        raise MarketCostDataError("VALIDATED_CONTRACT_SNAPSHOT_REQUIRED")
    entry = _finite_positive(entry_price, "ENTRY_PRICE")
    stop = _finite_positive(stop_price, "STOP_PRICE")
    quantity = _finite_positive(quantity_btc, "ORDER_QUANTITY")
    tick = _finite_positive(contract.get("tick_size"), "TICK_SIZE")
    step = _finite_positive(contract.get("market_step_size"), "MARKET_STEP_SIZE")
    min_qty = _finite_positive(contract.get("market_min_qty"), "MARKET_MIN_QTY")
    max_qty = _finite_positive(contract.get("market_max_qty"), "MARKET_MAX_QTY")
    min_price = _finite_positive(contract.get("min_price"), "MIN_PRICE")
    max_price = _finite_positive(contract.get("max_price"), "MAX_PRICE")
    for label, price in (("ENTRY", entry), ("STOP", stop)):
        units = price / tick
        if abs(units - round(units)) > 1e-8:
            raise MarketCostDataError(f"{label}_PRICE_NOT_ON_TICK")
        if price < min_price or price > max_price:
            raise MarketCostDataError(f"{label}_PRICE_OUTSIDE_FILTER")
    units = quantity / step
    if abs(units - round(units)) > 1e-8:
        raise MarketCostDataError("QUANTITY_NOT_ON_MARKET_STEP")
    if quantity < min_qty or quantity > max_qty:
        raise MarketCostDataError("QUANTITY_OUTSIDE_MARKET_LOT_FILTER")
    if entry * quantity < _finite_positive(contract.get("min_notional"), "MIN_NOTIONAL"):
        raise MarketCostDataError("ORDER_BELOW_MIN_NOTIONAL")
    return {
        "symbol": "BTCUSDT",
        "entry_price": entry,
        "stop_price": stop,
        "quantity_btc": quantity,
        "notional_usdt": entry * quantity,
        "contract_constraints_valid": True,
        "order_submitted": False,
    }


def estimate_funding_cost(*, side, quantity_btc, expected_funding_times_ms, funding_records):
    """Return signed funding cost in USDT; positive means cost, negative means credit.

    The caller must supply the complete expected funding timestamp schedule and
    one verified rate/Mark Price record for every expected timestamp.
    """
    if side not in ("LONG", "SHORT"):
        raise MarketCostDataError("INVALID_FUNDING_SIDE")
    quantity = _finite_positive(quantity_btc, "FUNDING_QUANTITY")
    if not isinstance(expected_funding_times_ms, list) or not expected_funding_times_ms:
        raise MarketCostDataError("EXPECTED_FUNDING_SCHEDULE_REQUIRED")
    if any(not isinstance(t, int) or isinstance(t, bool) or t < 0 for t in expected_funding_times_ms):
        raise MarketCostDataError("INVALID_EXPECTED_FUNDING_TIMESTAMP")
    if len(set(expected_funding_times_ms)) != len(expected_funding_times_ms):
        raise MarketCostDataError("DUPLICATE_EXPECTED_FUNDING_TIMESTAMP")
    if not isinstance(funding_records, list):
        raise MarketCostDataError("FUNDING_RECORDS_REQUIRED")
    indexed = {}
    for record in funding_records:
        if not isinstance(record, dict) or record.get("source") != "binance_usdm_funding_rate":
            raise MarketCostDataError("UNVERIFIED_FUNDING_RECORD")
        timestamp = record.get("funding_time_ms")
        if not isinstance(timestamp, int) or isinstance(timestamp, bool):
            raise MarketCostDataError("INVALID_FUNDING_RECORD_TIMESTAMP")
        if timestamp in indexed:
            raise MarketCostDataError("DUPLICATE_FUNDING_RECORD")
        try:
            rate = float(record.get("funding_rate"))
            mark = _finite_positive(record.get("mark_price"), "FUNDING_MARK_PRICE")
        except (TypeError, ValueError, OverflowError) as exc:
            raise MarketCostDataError("INVALID_FUNDING_RECORD_VALUE") from exc
        if not math.isfinite(rate):
            raise MarketCostDataError("INVALID_FUNDING_RATE")
        indexed[timestamp] = (rate, mark)
    missing = sorted(set(expected_funding_times_ms) - set(indexed))
    extra = sorted(set(indexed) - set(expected_funding_times_ms))
    if missing or extra:
        raise MarketCostDataError("FUNDING_SCHEDULE_MISMATCH")
    direction = 1.0 if side == "LONG" else -1.0
    total_cost = sum(direction * quantity * indexed[t][1] * indexed[t][0]
                     for t in expected_funding_times_ms)
    return {
        "funding_cost_usdt": total_cost,
        "funding_events": len(expected_funding_times_ms),
        "funding_source": "binance_usdm_funding_rate",
        "funding_complete": True,
        "order_submitted": False,
    }
