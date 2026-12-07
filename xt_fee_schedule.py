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
    """Parse XT symbol metadata across documented and nested response shapes."""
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

    # XT documents result as a list, but production responses may wrap that
    # list in an object. Walk nested containers and collect only records that
    # actually expose a symbol plus a taker-fee field.
    fees = {}
    seen = set()
    stack = [root]
    record_count = 0
    while stack:
        node = stack.pop()
        if id(node) in seen:
            continue
        if isinstance(node, (dict, list, tuple)):
            seen.add(id(node))
        if isinstance(node, str):
            try:
                decoded = json.loads(node)
            except (TypeError, ValueError):
                continue
            if isinstance(decoded, (dict, list, tuple)):
                stack.append(decoded)
            continue
        if isinstance(node, (list, tuple)):
            for item in node:
                stack.append(item)
            continue
        if not isinstance(node, dict):
            continue

        symbol = node.get("symbol") or node.get("s")
        fee = next((_valid_fee(node.get(k)) for k in FEE_KEYS
                    if node.get(k) not in (None, "")), None)
        if symbol and fee is not None:
            fees[str(symbol).strip().lower()] = fee
            record_count += 1
            continue

        # Also support { "btc_usdt": {"takerFee": ...} } maps.
        for key, value in node.items():
            if isinstance(value, dict):
                mapped_fee = next((_valid_fee(value.get(k)) for k in FEE_KEYS
                                   if value.get(k) not in (None, "")), None)
                mapped_symbol = value.get("symbol") or value.get("s") or key
                if mapped_fee is not None and mapped_symbol:
                    fees[str(mapped_symbol).strip().lower()] = mapped_fee
                    record_count += 1
                else:
                    stack.append(value)
            elif isinstance(value, (str, int, float)):
                # Preserve the supported symbol -> numeric fee map form.
                mapped_fee = _valid_fee(value)
                if mapped_fee is not None and "_" in str(key):
                    fees[str(key).strip().lower()] = mapped_fee
                    record_count += 1
                elif isinstance(value, str):
                    stack.append(value)
            elif isinstance(value, (list, tuple)):
                stack.append(value)

    requested = sorted({str(s).strip().lower() for s in (requested_symbols or []) if str(s).strip()})
    missing = [s for s in requested if s not in fees]
    diagnostics = {
        "endpoint": FEE_ENDPOINT,
        "return_code": return_code,
        "message": message,
        "records_type": type(root.get("result")).__name__ if isinstance(root, dict) and "result" in root else type(root).__name__,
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
