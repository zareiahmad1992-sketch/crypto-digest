"""Read-only XT historical Index Price probe aligned to immutable 1m trades.

Index Price is a diagnostic proxy only; it is not XT historical Mark Price.
No interpolation or synthetic price rows are created.
"""
from __future__ import annotations

import argparse
import bisect
import csv
import hashlib
import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ENDPOINT = "https://fapi.xt.com/future/market/v1/public/q/index-price/list"
LIMIT = 500
MIN_CHUNK_MS = 15 * 60_000
MAX_REQUESTS_PER_SETUP = 64
MATCH_TOLERANCE_MS = 30_000


def timestamp_ms(value):
    n = int(value)
    if n >= 1_000_000_000_000:
        return n
    if n >= 1_000_000_000:
        return n * 1000
    raise ValueError(f"unrecognized index timestamp {value!r}")


def parse_index_payload(payload, symbol):
    if not isinstance(payload, dict):
        raise ValueError("XT Index Price response must be an object")
    if str(payload.get("returnCode")) != "0":
        raise ValueError(f"XT returnCode={payload.get('returnCode')}: {payload.get('msgInfo')}")
    rows = payload.get("result")
    if not isinstance(rows, list):
        raise ValueError("XT Index Price result must be a list")
    parsed = []
    for item in rows:
        if not isinstance(item, dict) or not all(k in item for k in ("p", "s", "t")):
            raise ValueError("IndexPriceDTO must contain p, s, and t")
        row_symbol = str(item["s"]).lower()
        if row_symbol != symbol.lower():
            raise ValueError(f"Index Price symbol mismatch: {row_symbol} != {symbol}")
        price = float(item["p"])
        if not math.isfinite(price) or price <= 0:
            raise ValueError("Index Price must be finite and positive")
        parsed.append({"timestamp_ms": timestamp_ms(item["t"]),
                       "symbol": row_symbol, "index_price": price})
    return parsed


def nearest_sample(samples, target_ms, tolerance_ms=MATCH_TOLERANCE_MS):
    if not samples:
        return None
    times = [x["timestamp_ms"] for x in samples]
    i = bisect.bisect_left(times, target_ms)
    candidates = []
    if i < len(samples):
        candidates.append(samples[i])
    if i:
        candidates.append(samples[i-1])
    best = min(candidates, key=lambda x: abs(x["timestamp_ms"]-target_ms))
    if abs(best["timestamp_ms"]-target_ms) > tolerance_ms:
        return None
    return best


def _request(url, timeout=20):
    req = urllib.request.Request(url, headers={
        "Accept": "application/json",
        "User-Agent": "crypto-digest-xt-index-price-audit/1",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read()
            headers = {k.lower(): str(v) for k, v in response.headers.items()
                       if k.lower() in {"date", "content-type", "content-length", "server"}}
            return response.getcode(), headers, raw, None
    except urllib.error.HTTPError as exc:
        return exc.code, {}, exc.read(), f"HTTPError:{exc.code}"
    except (urllib.error.URLError, TimeoutError) as exc:
        return None, {}, b"", f"{type(exc).__name__}:{exc}"


def _collect_window(symbol, start_ms, end_ms, out_dir, state, timeout=20, time_scale=1):
    if state["request_count"] >= MAX_REQUESTS_PER_SETUP:
        state["truncated_windows"].append({"start_ms": start_ms, "end_ms": end_ms,
                                           "reason": "request_budget_exhausted"})
        return
    query = urllib.parse.urlencode({"symbol": symbol, "startTime": start_ms // time_scale,
                                    "endTime": end_ms // time_scale, "limit": LIMIT})
    url = f"{ENDPOINT}?{query}"
    status, headers, raw, error = _request(url, timeout)
    state["request_count"] += 1
    label = f"{time_scale}_{start_ms}_{end_ms}"
    raw_path = out_dir / "raw" / f"{label}.json"
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path.write_bytes(raw)
    time.sleep(0.1)
    item = {
        "start_ms": start_ms, "end_ms": end_ms, "query_time_unit": "milliseconds" if time_scale == 1 else "seconds", "url": url,
        "http_status": status, "headers": headers, "raw_file": str(raw_path),
        "raw_sha256": hashlib.sha256(raw).hexdigest(), "raw_bytes": len(raw),
        "error": error,
    }
    if error:
        state["request_errors"].append(item)
        return
    try:
        payload = json.loads(raw.decode("utf-8"))
        rows = parse_index_payload(payload, symbol)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError) as exc:
        item["error"] = f"{type(exc).__name__}:{exc}"
        state["request_errors"].append(item)
        return
    item["record_count"] = len(rows)
    state["requests"].append(item)
    if len(rows) >= LIMIT:
        if end_ms - start_ms <= MIN_CHUNK_MS:
            state["truncated_windows"].append({
                "start_ms": start_ms, "end_ms": end_ms,
                "reason": "limit_reached_at_minimum_chunk", "record_count": len(rows),
            })
            state["samples"].extend(rows)
            return
        midpoint = ((start_ms + end_ms) // 2)
        if midpoint <= start_ms or midpoint >= end_ms:
            state["truncated_windows"].append({
                "start_ms": start_ms, "end_ms": end_ms, "reason": "cannot_split",
                "record_count": len(rows),
            })
            state["samples"].extend(rows)
            return
        _collect_window(symbol, start_ms, midpoint, out_dir, state, timeout, time_scale)
        _collect_window(symbol, midpoint, end_ms, out_dir, state, timeout, time_scale)
        return
    state["samples"].extend(rows)


def _write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = ["timestamp_ms", "trade_close_timestamp_ms", "traded_close",
              "index_timestamp_ms", "index_price", "index_time_delta_ms", "basis_bps"]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def probe(probe_zip, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    from xt_1m_trade_path_audit import load_probe
    with zipfile.ZipFile(probe_zip) as archive:
        windows = load_probe(archive)

    summaries, all_matches = {}, []
    for setup_id, item in sorted(windows.items()):
        manifest = item["manifest"]
        symbol = str(manifest["symbol"]).lower()
        start_ms = int(manifest["requested_start_ms"])
        end_ms = int(manifest["requested_end_ms"])
        symbol_dir = out_dir / symbol / setup_id.replace(":", "_")
        state = {"request_count": 0, "requests": [], "request_errors": [],
                 "truncated_windows": [], "samples": []}
        _collect_window(symbol, start_ms, end_ms, symbol_dir, state, time_scale=1)
        states = [state]
        # The OpenAPI schema declares int64 but omits units. If millisecond
        # parameters return no history, retry the exact same interval in seconds.
        if not state["samples"]:
            seconds_state = {"request_count": 0, "requests": [], "request_errors": [],
                             "truncated_windows": [], "samples": []}
            _collect_window(symbol, start_ms, end_ms, symbol_dir / "seconds_fallback",
                            seconds_state, time_scale=1000)
            states.append(seconds_state)
        all_samples = [row for current in states for row in current["samples"]]
        by_time = {}
        for row in all_samples:
            ts = row["timestamp_ms"]
            prior = by_time.get(ts)
            if prior and abs(prior["index_price"]-row["index_price"]) > 1e-12:
                raise ValueError(f"conflicting Index Price at {symbol} {ts}")
            by_time[ts] = row
        samples = sorted(by_time.values(), key=lambda x: x["timestamp_ms"])
        candles = item["candles"]
        matches = []
        for candle in candles:
            close_ts = int(candle["time"]) + 60_000
            sample = nearest_sample(samples, close_ts)
            if sample is None:
                continue
            delta = int(sample["timestamp_ms"]) - close_ts
            basis = (float(candle["close"])-sample["index_price"]) / sample["index_price"] * 10_000
            matches.append({
                "timestamp_ms": int(candle["time"]),
                "trade_close_timestamp_ms": close_ts,
                "traded_close": float(candle["close"]),
                "index_timestamp_ms": sample["timestamp_ms"],
                "index_price": sample["index_price"],
                "index_time_delta_ms": delta,
                "basis_bps": basis,
            })
        csv_path = symbol_dir / "traded_vs_index_1m.csv"
        _write_csv(csv_path, matches)
        abs_basis = sorted(abs(x["basis_bps"]) for x in matches)
        median_abs = abs_basis[len(abs_basis)//2] if abs_basis else None
        summaries[setup_id] = {
            "symbol": symbol, "requested_start_ms": start_ms, "requested_end_ms": end_ms,
            "traded_1m_candles": len(candles), "index_records": len(samples),
            "matched_1m_closes": len(matches),
            "match_coverage": len(matches)/len(candles) if candles else 0.0,
            "median_abs_basis_bps": median_abs,
            "max_abs_basis_bps": max(abs_basis) if abs_basis else None,
            "request_count": sum(x["request_count"] for x in states),
            "requests": [q for x in states for q in (x["requests"] + x["request_errors"])],
            "request_errors": [q for x in states for q in x["request_errors"]],
            "truncated_windows": [q for x in states for q in x["truncated_windows"]],
            "csv_file": str(csv_path),
            "missing_traded_minutes": manifest.get("missing_timestamps_ms", []),
        }
        all_matches.extend(matches)

    result = {
        "schema_version": "xt_index_price_1m_basis_probe_v1",
        "endpoint": ENDPOINT,
        "endpoint_contract": "XT published XtApis/xt-api biz-quotation.yml: IndexPriceDTO {p,s,t}",
        "price_basis": "XT public historical Index Price; not XT historical Mark Price",
        "basis_definition": "(XT traded 1m close - nearest XT Index Price sample) / Index Price * 10000",
        "match_tolerance_ms": MATCH_TOLERANCE_MS,
        "interpolation_used": False,
        "holdout_accessed": False,
        "live_trading_enabled": False,
        "mark_price_proven": False,
        "setup_count": len(summaries),
        "request_count": sum(x["request_count"] for x in summaries.values()),
        "matched_1m_closes": len(all_matches),
        "summaries": summaries,
        "limitations": [
            "Index Price is not XT Mark Price and cannot certify liquidation/equity marks.",
            "Only actual Index Price samples within the matching tolerance are used; no interpolation.",
            "The endpoint caps each request at 500 records; truncated windows are explicitly reported.",
            "Missing traded-price minutes are preserved and not imputed.",
            "One-minute OHLC does not prove tick ordering.",
        ],
    }
    (out_dir / "summary.json").write_text(
        json.dumps(result, indent=2, sort_keys=True)+"\n", encoding="utf-8"
    )
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--probe-artifact", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args()
    result = probe(a.probe_artifact, a.out)
    print(json.dumps({
        "setup_count": result["setup_count"],
        "request_count": result["request_count"],
        "matched_1m_closes": result["matched_1m_closes"],
        "mark_price_proven": result["mark_price_proven"],
        "coverage": {k: v["match_coverage"] for k, v in result["summaries"].items()},
    }, indent=2))


if __name__ == "__main__":
    main()
