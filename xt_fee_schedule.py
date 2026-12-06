"""XT futures fee schedule parsing with explicit coverage diagnostics."""
import json


FEE_ENDPOINT = "/future/market/v3/public/symbol/list"
FEE_KEYS = ("takerFee", "taker_fee", "takerFeeRate", "taker_fee_rate")


def _valid_fee(value):
    try:
        fee = float(value)
    except (TypeError, ValueError):
        return None
    return fee if 0.0 < fee <= 0.02 else None


def normalize_fee_schedule(payload, fallback=0.0006, requested_symbols=None):
    """Parse XT's documented result[] symbol list and common wrappers safely."""
    fallback = _valid_fee(fallback) or 0.0006
    root = payload
    if isinstance(root, str):
        try:
            root = json.loads(root)
        except (TypeError, ValueError):
            root = None

    return_code = root.get("returnCode") if isinstance(root, dict) else None
    message = None
    if isinstance(root, dict):
        message = root.get("msgInfo") or (root.get("error") or {}).get("msg")
    records = root
    if isinstance(root, dict):
        records = None
        for key in ("result", "data", "symbols", "items"):
            if key in root:
                records = root[key]
                break
    if isinstance(records, str):
        try:
            records = json.loads(records)
        except (TypeError, ValueError):
            records = None

    fees = {}
    record_count = 0
    if isinstance(records, dict):
        record_count = len(records)
        for symbol, record in records.items():
            if isinstance(record, str):
                try:
                    record = json.loads(record)
                except (TypeError, ValueError):
                    pass
            fee = _valid_fee(record) if not isinstance(record, dict) else None
            if isinstance(record, dict):
                fee = next((_valid_fee(record.get(k)) for k in FEE_KEYS
                            if record.get(k) not in (None, "")), None)
                symbol = record.get("symbol") or record.get("s") or symbol
            if fee is not None and str(symbol).strip():
                fees[str(symbol).strip().lower()] = fee
    elif isinstance(records, (list, tuple)):
        record_count = len(records)
        for record in records:
            if isinstance(record, str):
                try:
                    record = json.loads(record)
                except (TypeError, ValueError):
                    continue
            if not isinstance(record, dict):
                continue
            symbol = record.get("symbol") or record.get("s")
            fee = next((_valid_fee(record.get(k)) for k in FEE_KEYS
                        if record.get(k) not in (None, "")), None)
            if symbol and fee is not None:
                fees[str(symbol).strip().lower()] = fee

    requested = sorted({str(s).strip().lower() for s in (requested_symbols or []) if str(s).strip()})
    missing = [s for s in requested if s not in fees]
    diagnostics = {
        "endpoint": FEE_ENDPOINT,
        "return_code": return_code,
        "message": message,
        "records_type": type(records).__name__,
        "records_received": record_count,
        "fee_symbols": len(fees),
        "requested_symbols": len(requested),
        "matched_symbols": len(requested) - len(missing),
        "missing_symbols": missing,
        "fallback_symbols": missing,
        "fallback_fee": fallback,
        "fee_source": "XT public contract metadata where present; configured conservative fallback otherwise",
    }
    return fees, diagnostics


def load_fee_schedule(exchange, requested_symbols=None):
    """Fetch the public XT v3 symbol metadata once and preserve failure diagnostics."""
    payload = exchange.http_get_json(
        f"{exchange.XT_API_BASE}{FEE_ENDPOINT}", retries=2, timeout=15
    )
    return normalize_fee_schedule(payload, exchange.TAKER_FEE, requested_symbols)


def fee_for_symbol(symbol, fees, fallback):
    """Use the larger of configured floor and contract taker fee."""
    value = _valid_fee(fees.get(str(symbol).strip().lower()))
    return max(_valid_fee(fallback) or 0.0006, value or 0.0)
