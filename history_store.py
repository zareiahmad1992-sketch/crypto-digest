# -*- coding: utf-8 -*-
import os,sys,json,requests
try:
 import trend_alerts as t
except ImportError:
 t=None
DATA_DIR=os.path.join(os.path.dirname(__file__),"data")
os.makedirs(DATA_DIR,exist_ok=True)
DEFAULT_API="https://api.kraken.com/0/public/OHLC"
SESSION=requests.Session()
SESSION.headers.update({"User-Agent":"CryptoDigest-HistoryStore/2.0"})

def fetch_closed(interval=60,pair="XBTUSD"):
 api_url=getattr(t,"API",DEFAULT_API) if t else DEFAULT_API
 session=getattr(t,"SESSION",SESSION) if t else SESSION
 try:
  res=session.get(api_url,params={"pair":pair,"interval":interval},timeout=15)
  if res.status_code==200:
   data=res.json().get("result",{})
   for k in data:
    if k!="last":
     return data[k]
 except Exception as e:
  print(f"[!] fetch_closed error: {e}")
 return []

def update(interval=60):
 candles=fetch_closed(interval)
 out_file=os.path.join(DATA_DIR,f"history_{interval}m.json")
 existing=[]
 if os.path.exists(out_file):
  try:
   existing=json.load(open(out_file,encoding="utf-8"))
  except Exception:
   existing=[]
 if candles:
  seen={c[0] for c in existing if isinstance(c,list) and len(c)>0}
  added=0
  for c in candles:
   if isinstance(c,list) and len(c)>0 and c[0] not in seen:
    existing.append(c);seen.add(c[0]);added+=1
  json.dump(existing[-500:],open(out_file,"w",encoding="utf-8"),indent=2)
  return added,len(existing)
 return 0,len(existing)

def main():
 print("[*] Updating history stores...")
 for iv in [15,60,240]:
  a,tot=update(iv)
  print(f" -> Interval {iv}m: added={a}, total={tot}")
 print("[+] History update completed.")
 return 0
if __name__=="__main__":
 sys.exit(main())
