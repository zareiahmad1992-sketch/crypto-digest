#!/usr/bin/env python3
"""Read-only XT USDT-M contract and 90-day 15m OHLCV quality probe."""
import csv, json, math, time, urllib.parse, urllib.request
from datetime import datetime, timezone

BASE = "https://fapi.xt.com"
INTERVAL = "15m"
STEP = 900_000
SYMBOLS = ["vvv_usdt", "4_usdt", "aero_usdt", "birb_usdt"]
DAYS = 90
LIMIT = 1500

def get_json(path, params=None):
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Accept":"application/json","User-Agent":"crypto-digest-readonly-probe/1"})
    last = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                body = json.loads(res.read().decode("utf-8"))
            if not isinstance(body, dict) or body.get("returnCode") not in (0, "0"):
                raise RuntimeError(f"XT API error: {str(body)[:300]}")
            return body
        except Exception as exc:
            last = exc
            if attempt == 3: raise
            time.sleep(2 ** attempt)
    raise RuntimeError(str(last))

def parse_rows(payload, symbol):
    rows = payload.get("result")
    if not isinstance(rows, list): raise ValueError("kline result is not a list")
    parsed = {}
    for x in rows:
        ts = int(x["t"])
        if ts < 10**11: ts *= 1000
        o,h,l,c = (float(x[k]) for k in ("o","h","l","c"))
        vol = float(x.get("a", 0) or 0)
        turnover = float(x.get("v", 0) or 0)
        if not all(math.isfinite(z) for z in (o,h,l,c,vol,turnover)):
            raise ValueError(f"non-finite OHLCV at {ts}")
        if min(o,h,l,c) <= 0 or vol < 0 or turnover < 0 or h < max(o,l,c) or l > min(o,h,c):
            raise ValueError(f"invalid candle geometry/volume at {ts}")
        row = {"t":ts,"o":o,"h":h,"l":l,"c":c,"volume":vol,"turnover":turnover}
        if ts in parsed and parsed[ts] != row: raise ValueError(f"conflicting duplicate candle {ts}")
        parsed[ts] = row
    return parsed

def main():
    now = int(datetime.now(timezone.utc).timestamp()*1000)
    end = (now // STEP) * STEP
    start = end - DAYS*24*60*60*1000
    listing = get_json("/future/market/v3/public/symbol/list")
    listing_rows = listing.get("result") or []
    if isinstance(listing_rows, dict):
        listing_rows = listing_rows.get("symbols") or listing_rows.get("list") or []
    listing_by_symbol = {}
    listing_names = set()
    for item in listing_rows if isinstance(listing_rows, list) else []:
        if isinstance(item, dict):
            key = str(item.get("symbol") or item.get("s") or "").lower()
            if key:
                listing_by_symbol[key] = item
                listing_names.add(key)
        elif isinstance(item, str):
            listing_names.add(item.lower())
    tickers_body = get_json("/future/market/v1/public/q/tickers")
    tickers = {str(x.get("s","")).lower():x for x in (tickers_body.get("result") or [])}
    output = {
        "schema":"xt_watchlist_ohlcv_probe_v1",
        "source":"XT public USDT-M futures API",
        "interval":INTERVAL,"days":DAYS,
        "start_ms":start,"end_ms":end,
        "generated_at":datetime.now(timezone.utc).isoformat(),
        "read_only":True,"live_trading":False,
        "listing_response_shape":type(listing.get("result")).__name__,
        "listing_sample":(listing_rows[:5] if isinstance(listing_rows,list) else str(listing_rows)[:300]),
        "symbols":{}
    }
    all_candles = []
    for symbol in SYMBOLS:
        meta = listing_by_symbol.get(symbol)
        ticker = tickers.get(symbol)
        result = {"listed_now":symbol in listing_names or bool(meta),"ticker_now":bool(ticker)}
        if meta:
            result["contract"] = {k:meta.get(k) for k in ("symbol","contractType","state","tradeSwitch","isOpenApi","onboardDate","offTime","quoteCoin","baseCoin","takerFee","makerFee")}
        if ticker:
            try:
                result["ticker_24h"] = {"last":float(ticker.get("c") or 0),"volume":float(ticker.get("a") or 0),"turnover":float(ticker.get("v") or 0),"timestamp":ticker.get("t")}
            except (TypeError,ValueError): result["ticker_24h_error"]="malformed ticker"
        found = {}
        errors = []
        cursor = start
        while cursor < end:
            window_end = min(end, cursor + LIMIT*STEP)
            try:
                payload = get_json("/future/market/v1/public/q/kline",{
                    "symbol":symbol,"interval":INTERVAL,"startTime":cursor,
                    "endTime":window_end,"limit":LIMIT})
                batch = parse_rows(payload,symbol)
                for ts,row in batch.items():
                    if cursor <= ts < window_end: found[ts]=row
            except Exception as exc:
                errors.append(f"{cursor}: {type(exc).__name__}: {str(exc)[:180]}")
            cursor = window_end
            time.sleep(0.08)
        expected = list(range(start,end,STEP))
        missing = [ts for ts in expected if ts not in found]
        rows = [found[k] for k in sorted(found)]
        all_candles.extend({"symbol":symbol, **row} for row in rows)
        result["ohlcv"] = {
            "observed":len(rows),"expected":len(expected),"missing":len(missing),
            "coverage_pct":round(100*len(rows)/len(expected),2) if expected else 0,
            "first_candle":datetime.fromtimestamp(rows[0]["t"]/1000,timezone.utc).isoformat() if rows else None,
            "last_candle":datetime.fromtimestamp(rows[-1]["t"]/1000,timezone.utc).isoformat() if rows else None,
            "gap_examples_utc":[datetime.fromtimestamp(x/1000,timezone.utc).isoformat() for x in missing[:8]],
            "zero_volume_count":sum(x["volume"]==0 for x in rows),
            "total_turnover_usdt":round(sum(x["turnover"] for x in rows),4),
            "avg_15m_turnover_usdt":round(sum(x["turnover"] for x in rows)/len(rows),4) if rows else 0,
            "min_price":min((x["l"] for x in rows),default=None),
            "max_price":max((x["h"] for x in rows),default=None),
            "fetch_errors":errors
        }
        result["data_quality_pass"] = bool(
            result["listed_now"] and result["ticker_now"] and rows and
            result["ohlcv"]["coverage_pct"] >= 98 and not errors and
            result["ohlcv"]["zero_volume_count"] / max(1,len(rows)) <= 0.05
        )
        output["symbols"][symbol]=result
    with open("xt_watchlist_ohlcv_probe.json","w",encoding="utf-8") as f:
        json.dump(output,f,ensure_ascii=False,indent=2)
    with open("xt_watchlist_ohlcv_15m.csv","w",newline="",encoding="utf-8") as f:
        writer=csv.DictWriter(f,fieldnames=("symbol","t","o","h","l","c","volume","turnover"))
        writer.writeheader()
        writer.writerows(all_candles)
    print(json.dumps({s:{"listed_now":v["listed_now"],"ticker_now":v["ticker_now"],
        "ohlcv":v["ohlcv"],"data_quality_pass":v["data_quality_pass"]}
        for s,v in output["symbols"].items()},ensure_ascii=False,indent=2))
    if not all(v["data_quality_pass"] for v in output["symbols"].values()):
        raise SystemExit("One or more watchlist contracts failed data-quality gates.")

if __name__ == "__main__": main()

