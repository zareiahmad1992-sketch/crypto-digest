"""Read-only probe for XT public 1-minute futures OHLC candles.

This collector preserves raw pages and normalized rows. It does not claim
historical mark-price coverage or infer tick ordering within a 1-minute bar.
"""
from __future__ import annotations

import argparse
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

ENDPOINT = "https://fapi.xt.com/future/market/v1/public/q/kline"
INTERVAL_MS = 60_000
PAGE_LIMIT = 1_500


def timestamp_ms(value):
    """Normalize XT timestamps expressed as Unix seconds or milliseconds."""
    number = int(value)
    if number >= 1_000_000_000_000:
        return number, "milliseconds"
    if number >= 1_000_000_000:
        return number * 1000, "seconds"
    raise ValueError(f"unrecognized timestamp: {value!r}")


def parse_page(payload, symbol):
    if not isinstance(payload, dict):
        raise ValueError("XT response must be a JSON object")
    if payload.get("returnCode") not in (0, "0", None):
        raise ValueError(f"XT returnCode={payload.get('returnCode')}: {payload.get('msgInfo')}")
    error = payload.get("error") or {}
    if error.get("code"):
        raise ValueError(f"XT API error {error.get('code')}: {error.get('msg', '')}")
    result = payload.get("result")
    if not isinstance(result, list):
        raise ValueError("XT result must be a list")
    rows = []
    units = set()
    for item in result:
        if not isinstance(item, dict):
            raise ValueError("XT kline row must be an object")
        if not all(key in item for key in ("t", "o", "h", "l", "c")):
            raise ValueError("XT kline row missing timestamp or OHLC")
        ts, unit = timestamp_ms(item["t"])
        units.add(unit)
        row_symbol = str(item.get("s") or symbol).lower()
        if row_symbol != symbol.lower():
            raise ValueError(f"symbol mismatch: {row_symbol} != {symbol}")
        rows.append({
            "timestamp_ms": ts,
            "symbol": row_symbol,
            "open": str(item["o"]),
            "high": str(item["h"]),
            "low": str(item["l"]),
            "close": str(item["c"]),
            "volume": str(item.get("a", "")),
            "turnover": str(item.get("v", "")),
        })
    if len(units) > 1:
        raise ValueError("mixed timestamp units in one XT response")
    return rows, next(iter(units), None)


def _request_json(url, timeout=30, opener=urllib.request.urlopen):
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "crypto-digest-readonly-audit/1"})
    last_error = None
    for attempt in range(4):
        try:
            with opener(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise
        except (TimeoutError, urllib.error.URLError) as exc:
            last_error = exc
            if attempt == 3:
                raise
        time.sleep(2 ** attempt)
    raise RuntimeError(f"XT request failed: {last_error}")


def fetch_window(symbol, start_ms, end_ms, opener=urllib.request.urlopen, max_pages=200):
    """Fetch [start_ms, end_ms), paging backward from endTime.

    XT returns Kline pages newest-first and may return the latest 1,500 rows
    even when startTime is supplied. Therefore each full page advances the
    endTime cursor to one millisecond before that page's oldest candle.
    """
    if start_ms < 0 or end_ms <= start_ms:
        raise ValueError("invalid candle window")
    start_ms = (start_ms // INTERVAL_MS) * INTERVAL_MS
    end_ms = int(math.ceil(end_ms / INTERVAL_MS) * INTERVAL_MS)
    page_end_ms = end_ms
    all_rows = {}
    raw_pages = []
    timestamp_units = set()
    for page_number in range(1, max_pages + 1):
        query = urllib.parse.urlencode({
            "symbol": symbol,
            "interval": "1m",
            "startTime": start_ms,
            "endTime": page_end_ms,
            "limit": PAGE_LIMIT,
        })
        payload = _request_json(f"{ENDPOINT}?{query}", opener=opener)
        raw_pages.append(payload)
        page_rows, unit = parse_page(payload, symbol)
        if unit:
            timestamp_units.add(unit)
        if not page_rows:
            break
        page_times = [row["timestamp_ms"] for row in page_rows]
        page_min = min(page_times)
        for row in page_rows:
            ts = row["timestamp_ms"]
            if start_ms <= ts < end_ms:
                prior = all_rows.get(ts)
                if prior is not None and prior != row:
                    raise ValueError(f"conflicting duplicate candle at {ts}")
                all_rows[ts] = row
        if page_min <= start_ms or len(page_rows) < PAGE_LIMIT:
            break
        next_end_ms = page_min - 1
        if next_end_ms >= page_end_ms or next_end_ms < start_ms:
            raise ValueError("XT backward pagination did not advance")
        page_end_ms = next_end_ms
    else:
        raise ValueError(f"XT pagination exceeded {max_pages} pages")

    rows = [all_rows[t] for t in sorted(all_rows)]
    expected = list(range((start_ms // INTERVAL_MS) * INTERVAL_MS, end_ms, INTERVAL_MS))
    observed = set(all_rows)
    missing = [t for t in expected if t not in observed]
    return {
        "rows": rows,
        "raw_pages": raw_pages,
        "timestamp_units": sorted(timestamp_units),
        "expected_minute_count": len(expected),
        "observed_minute_count": len(rows),
        "missing_minute_count": len(missing),
        "missing_timestamps_ms": missing,
        "coverage_ratio": (len(rows) / len(expected)) if expected else 1.0,
        "start_ms": start_ms,
        "end_ms": end_ms,
    }


def extract_oos_trades(artifact_path):
    with zipfile.ZipFile(artifact_path) as archive:
        reports = [n for n in archive.namelist() if n.endswith(".json") and
                   (n.endswith("htf1h_smc15m_research.json") or "/ablation/" in n)]
        csvs = [n for n in archive.namelist() if n.endswith(".csv") and
                ("trades" in n or "/ablation/" in n)]
        if len(reports) != 1 or len(csvs) != 1:
            raise ValueError("expected exactly one report JSON and one trades CSV")
        report = json.loads(archive.read(reports[0]))
        if report.get("split", {}).get("holdout_accessed") is not False:
            raise ValueError("source report does not explicitly confirm Holdout untouched")
        selected = {
            (str(x["symbol"]).lower(), str(x["side"]).upper(), int(x["entry_ms"]))
            for x in report.get("oos_trade_forensics_1x", [])
        }
        if not selected:
            raise ValueError("source report has no OOS forensic trades")
        import io
        trade_rows = list(csv.DictReader(io.StringIO(archive.read(csvs[0]).decode("utf-8-sig"))))
        trades = []
        for row in trade_rows:
            key = (row["symbol"].lower(), row["side"].upper(), int(row["entry_ms"]))
            if (row.get("entry_model") == "A_next_open" and
                    row.get("cost_scenario") == "1.0x" and key in selected):
                trades.append({
                    "setup_id": row["setup_id"],
                    "symbol": row["symbol"].lower(),
                    "side": row["side"].upper(),
                    "entry_ms": int(row["entry_ms"]),
                    "close_ms": int(row["close_ms"]),
                    "exit_reason": str(row["exit_reason"]),
                })
        if len(trades) != len(selected):
            raise ValueError(f"OOS A_next_open trade mismatch: {len(trades)} vs {len(selected)}")
        return trades


def trade_window(trade):
    """Return the 1m interval needed to cover the complete observed trade.

    TIME_EXIT close_ms is the closing boundary of the last included 15m bar.
    For SL/TP exits, close_ms identifies the open time of the 15m exit bar,
    so the entire 15m bar must be fetched.
    """
    start_ms = (int(trade["entry_ms"]) // INTERVAL_MS) * INTERVAL_MS
    close_ms = int(trade["close_ms"])
    if str(trade["exit_reason"]).upper() == "TIME_EXIT":
        end_ms = close_ms
    else:
        end_ms = close_ms + 15 * INTERVAL_MS
    end_ms = int(math.ceil(end_ms / INTERVAL_MS) * INTERVAL_MS)
    if end_ms <= start_ms:
        raise ValueError(f"invalid trade window for {trade.get('setup_id')}")
    return start_ms, end_ms


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_probe(artifact_path, output_dir, opener=urllib.request.urlopen):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    trades = extract_oos_trades(artifact_path)
    results = []
    for trade in trades:
        start_ms, end_ms = trade_window(trade)
        fetched = fetch_window(trade["symbol"], start_ms, end_ms, opener=opener)
        stem = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in trade["setup_id"])
        csv_path = output_dir / f"{stem}_1m.csv"
        with csv_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=(
                "timestamp_ms", "symbol", "open", "high", "low", "close", "volume", "turnover"
            ))
            writer.writeheader()
            writer.writerows(fetched["rows"])
        raw_dir = output_dir / f"{stem}_raw"
        raw_dir.mkdir(exist_ok=True)
        for index, page in enumerate(fetched["raw_pages"], 1):
            (raw_dir / f"page_{index:03d}.json").write_text(
                json.dumps(page, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
        results.append({
            **trade,
            "requested_start_ms": fetched["start_ms"],
            "requested_end_ms": fetched["end_ms"],
            "timestamp_units": fetched["timestamp_units"],
            "expected_minute_count": fetched["expected_minute_count"],
            "observed_minute_count": fetched["observed_minute_count"],
            "missing_minute_count": fetched["missing_minute_count"],
            "missing_timestamps_ms": fetched["missing_timestamps_ms"],
            "coverage_ratio": fetched["coverage_ratio"],
            "page_count": len(fetched["raw_pages"]),
            "normalized_csv": csv_path.name,
            "normalized_csv_sha256": sha256_file(csv_path),
        })
    manifest = {
        "schema_version": "xt_1m_kline_probe_v1",
        "endpoint": ENDPOINT,
        "interval": "1m",
        "source_artifact": Path(artifact_path).name,
        "source_artifact_sha256": sha256_file(artifact_path),
        "holdout_accessed": False,
        "live_trading_enabled": False,
        "price_basis": "XT public Kline OHLC; not documented as historical mark price",
        "trade_count": len(results),
        "trades": results,
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-artifact", required=True)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args()
    result = run_probe(args.run_artifact, args.out_dir)
    print(json.dumps({
        "trade_count": result["trade_count"],
        "coverage": [
            {"setup_id": x["setup_id"], "observed": x["observed_minute_count"],
             "expected": x["expected_minute_count"], "missing": x["missing_minute_count"],
             "pages": x["page_count"]}
            for x in result["trades"]
        ],
    }, indent=2))


if __name__ == "__main__":
    main()
