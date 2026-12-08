from __future__ import annotations
import argparse, json, re, time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE_URL="https://fapi.xt.com"
ENDPOINT="/future/market/v1/public/q/funding-rate-record"
SAFE_HEADERS={"content-type","content-length","date","server","via","cf-ray","cf-cache-status","x-cache","x-ratelimit-limit","x-ratelimit-remaining","x-ratelimit-reset"}
SENSITIVE={"authorization","cookie","set-cookie","x-api-key","api-key","x-auth-token","proxy-authorization"}

def parse_utc_ms(value:str)->int:
    dt=datetime.fromisoformat(value.replace("Z","+00:00"))
    if dt.tzinfo is None: dt=dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp()*1000)

def iso_utc(ms):
    return datetime.fromtimestamp(ms/1000,timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if ms is not None else None

def norm_ms(value):
    if isinstance(value,bool) or value is None: return None
    try: n=int(value)
    except (TypeError,ValueError,OverflowError): return None
    if n<=0: return None
    return n*1000 if n<100_000_000_000 else n

def as_bool(value):
    if isinstance(value,bool): return value
    if isinstance(value,(int,float)) and value in (0,1): return bool(value)
    if isinstance(value,str):
        v=value.strip().lower()
        if v in {"true","1","yes","y"}: return True
        if v in {"false","0","no","n"}: return False
    return None

def safe_headers(headers):
    out={}
    for key,value in dict(headers or {}).items():
        k=str(key).lower()
        if k in SENSITIVE: out[k]="[REDACTED]"
        elif k in SAFE_HEADERS: out[k]=str(value)
    return out

def http_get_raw(base_url,params,timeout):
    url=f"{base_url.rstrip('/')}{ENDPOINT}?{urlencode({k:v for k,v in params.items() if v is not None})}"
    req=Request(url,headers={"Accept":"application/json","User-Agent":"xt-funding-read-only-probe/1.3"},method="GET")
    try:
        with urlopen(req,timeout=timeout) as resp:
            status=resp.getcode(); headers=safe_headers(resp.headers.items()); raw=resp.read().decode("utf-8",errors="replace")
        try: parsed=json.loads(raw)
        except json.JSONDecodeError as exc: return status,headers,raw,None,f"JSONDecodeError: {exc}"
        if status<200 or status>=300: return status,headers,raw,parsed,f"HTTPStatusError: {status}"
        return status,headers,raw,parsed,None
    except HTTPError as exc:
        try: raw=exc.read().decode("utf-8",errors="replace")
        except Exception: raw=None
        return exc.code,safe_headers(exc.headers.items() if exc.headers else {}),raw,None,f"HTTPError: {exc.code} {exc.reason}"
    except URLError as exc: return None,{},None,None,f"URLError: {exc.reason}"
    except Exception as exc: return None,{},None,None,f"UnexpectedError: {type(exc).__name__}: {exc}"

def parse_xt_page(payload:Any):
    if not isinstance(payload,dict): return [],0,None,None,None,"non-object response"
    code=payload.get("returnCode")
    # Exact production behavior: only absent, numeric 0, or string '0' is success.
    if code not in (None,0,"0"): return [],0,None,None,code,f"returnCode={code}; error={payload.get('error') or {}}"
    result=payload.get("result")
    if not isinstance(result,dict): return [],0,None,None,code,"missing result object"
    raw_items=result.get("items")
    if not isinstance(raw_items,list): return [],0,as_bool(result.get("hasPrev")),as_bool(result.get("hasNext")),code,"result.items is not a list"
    valid=[]
    for item in raw_items:
        if not isinstance(item,dict): continue
        ts=norm_ms(item.get("createdTime"))
        try: rate=float(item.get("fundingRate")); rid=int(item.get("id"))
        except (TypeError,ValueError,OverflowError): continue
        if ts is None or not -0.05<=rate<=0.05: continue
        valid.append({"id":rid,"time_ms":ts,"symbol":str(item.get("symbol") or "").strip().lower(),"funding_rate":rate,"collection_interval_seconds":item.get("collectionInternal")})
    return valid,len(raw_items),as_bool(result.get("hasPrev")),as_bool(result.get("hasNext")),code,None

def write_raw(raw_dir:Path,symbol:str,page:int,raw:str|None):
    if raw is None: return None
    slug=re.sub(r"[^a-zA-Z0-9_-]+","_",symbol).strip("_").lower()
    folder=raw_dir/slug; folder.mkdir(parents=True,exist_ok=True)
    path=folder/f"page_{page:03d}.json"; path.write_text(raw,encoding="utf-8")
    return str(path)

def probe_symbol(symbol,start_ms,end_ms,*,base_url=BASE_URL,page_limit=100,max_pages=100,raw_dir=Path("probe_artifacts/raw_pages"),sleep_sec=.15,timeout_sec=15):
    xt_symbol=symbol.strip().lower().replace("/","_").replace("-","_")
    pages=[]; errors=[]; by_id={}; status_counts={}; page_no=0
    def request(params,direction):
        nonlocal page_no
        page_no+=1
        status,headers,raw,payload,transport=http_get_raw(base_url,params,timeout_sec)
        raw_path=write_raw(raw_dir,symbol,page_no,raw)
        key=str(status) if status is not None else "network_error"; status_counts[key]=status_counts.get(key,0)+1
        if transport: items,raw_count,prev,nxt,code,err=[],0,None,None,None,transport
        else: items,raw_count,prev,nxt,code,err=parse_xt_page(payload)
        pages.append({"page_index":page_no,"direction":direction,"request_params":params,"http_status":status,"response_headers":headers,"raw_response_file":raw_path,"return_code":code,"raw_record_count":raw_count,"valid_record_count":len(items),"first_record_id":items[0]["id"] if items else None,"last_record_id":items[-1]["id"] if items else None,"has_prev":prev,"has_next":nxt,"min_utc":iso_utc(min((x["time_ms"] for x in items),default=None)),"max_utc":iso_utc(max((x["time_ms"] for x in items),default=None)),"error":err})
        if err: errors.append({"page_index":page_no,"direction":direction,"error":err,"raw_response_file":raw_path})
        for item in items: by_id[item["id"]]=item
        return items,prev,nxt,err
    initial,prev,nxt,err=request({"symbol":xt_symbol,"limit":page_limit},"INITIAL")
    def reached():
        if not by_id: return False
        ts=[r["time_ms"] for r in by_id.values()]
        intervals=[]
        for r in by_id.values():
            try:
                v=int(r.get("collection_interval_seconds") or 0)*1000
                if 0<v<=86_400_000: intervals.append(v)
            except (TypeError,ValueError): pass
        tol=max(intervals,default=28_800_000)
        return min(ts)<=start_ms+tol and max(ts)>=end_ms-tol
    states={}
    def walk(direction,active):
        if err or active is None:
            states[direction]={"pages":0,"has_more":active,"stalled":False,"error":"initial error or missing pagination flag"}; return
        edge=(initial[0] if direction=="PREV" else initial[-1]) if initial else None
        cursor=edge["id"] if edge else None; seen={cursor} if cursor is not None else set()
        count=0; stalled=False; more=active
        while more and count<max_pages:
            if reached(): more=False; break
            if cursor is None: stalled=True; break
            page,pflag,nflag,page_err=request({"symbol":xt_symbol,"direction":direction,"id":cursor,"limit":page_limit},direction)
            count+=1
            if page_err: break
            if not page: stalled=True; break
            next_edge=page[0] if direction=="PREV" else page[-1]
            new_cursor=next_edge["id"]
            if new_cursor==cursor or new_cursor in seen: stalled=True; break
            seen.add(new_cursor); cursor=new_cursor
            flag=pflag if direction=="PREV" else nflag
            if flag is None: stalled=True; break
            more=flag
            if sleep_sec>0: time.sleep(sleep_sec)
        states[direction]={"pages":count,"has_more":bool(more),"stalled":stalled,"last_cursor":cursor,"reached_requested_window":reached(),"max_pages_reached":bool(more and count>=max_pages)}
    # Mirrors production traversal: PREV first, then NEXT only if coverage is still incomplete.
    walk("PREV",prev)
    if not reached() and not errors: walk("NEXT",nxt)
    ordered=sorted(by_id.values(),key=lambda x:(x["time_ms"],x["id"]))
    in_window=[r for r in ordered if start_ms<=r["time_ms"]<=end_ms]
    earliest=ordered[0]["time_ms"] if ordered else None; latest=ordered[-1]["time_ms"] if ordered else None
    intervals=[]
    for row in ordered:
        try:
            value=int(row.get("collection_interval_seconds") or 0)*1000
            if 0<value<=86_400_000: intervals.append(value)
        except (TypeError,ValueError): pass
    coverage_tolerance=max(intervals,default=28_800_000)
    complete=bool(ordered and earliest<=start_ms+coverage_tolerance and latest>=end_ms-coverage_tolerance and not errors and all(not s.get("stalled") and not s.get("max_pages_reached") and not s.get("has_more") for s in states.values()))
    return {"symbol":symbol,"xt_symbol":xt_symbol,"raw_record_count":sum(p["raw_record_count"] for p in pages),"valid_record_count":len(ordered),"in_requested_window_count":len(in_window),"pages_fetched":len(pages),"error_count":len(errors),"errors":errors,"earliest_record_utc":iso_utc(earliest),"latest_record_utc":iso_utc(latest),"earliest_in_window_utc":iso_utc(in_window[0]["time_ms"] if in_window else None),"latest_in_window_utc":iso_utc(in_window[-1]["time_ms"] if in_window else None),"coverage_tolerance_ms":coverage_tolerance,"covers_requested_start":bool(earliest is not None and earliest<=start_ms+coverage_tolerance),"covers_requested_end":bool(latest is not None and latest>=end_ms-coverage_tolerance),"coverage_complete":complete,"direction_state":states,"http_status_counts":status_counts,"stop_reason":"error" if errors else "requested_window_covered" if complete else "max_pages_or_stalled" if any(s.get("stalled") or s.get("max_pages_reached") for s in states.values()) else "history_boundary_or_incomplete_coverage","pages":pages}

def main():
    p=argparse.ArgumentParser(description="Read-only XT funding history probe; no strategy/backtest execution.")
    p.add_argument("--base-url",default=BASE_URL); p.add_argument("--symbols",nargs="+",default=["BTC/USDT","XRP/USDT","LINK/USDT"])
    p.add_argument("--page-limit",type=int,default=100); p.add_argument("--max-pages",type=int,default=100)
    p.add_argument("--start-utc",default="2025-12-13T00:00:00Z"); p.add_argument("--end-utc",default="2026-12-08T08:00:00Z")
    p.add_argument("--sleep-sec",type=float,default=.15); p.add_argument("--timeout-sec",type=float,default=15)
    p.add_argument("--source-commit",default="acd7651d4262d34230889fa0f12b04b933877ec9")
    p.add_argument("--raw-dir",default="probe_artifacts/raw_pages"); p.add_argument("--output",default="probe_artifacts/xt_funding_probe.json")
    a=p.parse_args(); start=parse_utc_ms(a.start_utc); end=parse_utc_ms(a.end_utc)
    if start>=end or a.page_limit<=0 or a.max_pages<=0: p.error("invalid time window or non-positive page limits")
    raw_dir=Path(a.raw_dir); out=Path(a.output); out.parent.mkdir(parents=True,exist_ok=True)
    report={"probe_meta":{"probe_version":"1.3","read_only":True,"generated_at_utc":datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),"source_commit":a.source_commit,"endpoint":ENDPOINT,"requested_window":{"start_utc":a.start_utc,"end_utc":a.end_utc},"page_limit":a.page_limit,"max_pages_per_direction":a.max_pages,"raw_pages_dir":str(raw_dir)},"symbols":[probe_symbol(s,start,end,base_url=a.base_url,page_limit=a.page_limit,max_pages=a.max_pages,raw_dir=raw_dir,sleep_sec=a.sleep_sec,timeout_sec=a.timeout_sec) for s in a.symbols]}
    out.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf-8"); print(f"Wrote read-only funding probe report: {out}")

if __name__=="__main__": main()
