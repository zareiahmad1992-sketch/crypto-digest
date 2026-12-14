import pandas as pd, numpy as np, math, json, os
P=os.environ.get('OHLCV_PATH','/mnt/data/fourind/htma_raw_ohlcv.csv.gz')
OUT_DIR=os.environ.get('OUTPUT_DIR','/mnt/data/fourind')
os.makedirs(OUT_DIR,exist_ok=True)
df=pd.read_csv(P); df['dt']=pd.to_datetime(df.time_ms,unit='ms',utc=True)
def rma(s,n): return s.ewm(alpha=1/n,adjust=False,min_periods=n).mean()
def ema(s,n): return s.ewm(span=n,adjust=False,min_periods=n).mean()
def wma(s,n):
    w=np.arange(1,n+1,dtype=float)
    return s.rolling(n).apply(lambda x: np.dot(x,w)/w.sum(),raw=True)
def tr(d):
    pc=d.close.shift(1)
    return pd.concat([d.high-d.low,(d.high-pc).abs(),(d.low-pc).abs()],axis=1).max(axis=1)
def rsi(s,n=14):
    d=s.diff(); up=d.clip(lower=0); dn=-d.clip(upper=0)
    rs=rma(up,n)/rma(dn,n).replace(0,np.nan)
    return 100-100/(1+rs)
def htma(d):
    x=((d.high+d.low)/2).to_numpy(); N=len(d)
    per=np.zeros(N); i2=np.zeros(N); q2=np.zeros(N); re=np.zeros(N); im=np.zeros(N); ph=np.zeros(N); ma=np.full(N,np.nan); fa=np.full(N,np.nan)
    sm=np.zeros(N); dt=np.zeros(N); q1=np.zeros(N); i1=np.zeros(N); ji=np.zeros(N); jq=np.zeros(N)
    for i in range(N):
        cf=.075*(per[i-1] if i else 0)+.54
        sm[i]=(4*x[i]+3*(x[i-1] if i>=1 else 0)+2*(x[i-2] if i>=2 else 0)+(x[i-3] if i>=3 else 0))/10
        dt[i]=(.0962*sm[i]+.5769*(sm[i-2] if i>=2 else 0)-.5769*(sm[i-4] if i>=4 else 0)-.0962*(sm[i-6] if i>=6 else 0))*cf
        q1[i]=(.0962*dt[i]+.5769*(dt[i-2] if i>=2 else 0)-.5769*(dt[i-4] if i>=4 else 0)-.0962*(dt[i-6] if i>=6 else 0))*cf
        i1[i]=dt[i-3] if i>=3 else 0
        ji[i]=(.0962*i1[i]+.5769*(i1[i-2] if i>=2 else 0)-.5769*(i1[i-4] if i>=4 else 0)-.0962*(i1[i-6] if i>=6 else 0))*cf
        jq[i]=(.0962*q1[i]+.5769*(q1[i-2] if i>=2 else 0)-.5769*(q1[i-4] if i>=4 else 0)-.0962*(q1[i-6] if i>=6 else 0))*cf
        i2[i]=.2*(i1[i]-jq[i])+.8*(i2[i-1] if i else 0); q2[i]=.2*(q1[i]+ji[i])+.8*(q2[i-1] if i else 0)
        re0=i2[i]*(i2[i-1] if i else 0)+q2[i]*(q2[i-1] if i else 0)
        im0=i2[i]*(q2[i-1] if i else 0)-q2[i]*(i2[i-1] if i else 0)
        re[i]=.2*re0+.8*(re[i-1] if i else 0); im[i]=.2*im0+.8*(im[i-1] if i else 0)
        p1=per[i-1] if i else 0
        raw=360/math.degrees(math.atan(im[i]/re[i])) if im[i]!=0 and re[i]!=0 else p1
        cl=max(min(raw,1.5*p1),.67*p1) if p1 else 0
        per[i]=.2*max(min(cl,50),6)+.8*p1
        ph[i]=math.degrees(math.atan(q1[i]/i1[i])) if i1[i]!=0 else (ph[i-1] if i else 0)
        al=max(.5/max((ph[i-1] if i else 0)-ph[i],1),.05)
        ma[i]=al*x[i]+(1-al)*(ma[i-1] if i else x[i]); fa[i]=.5*al*ma[i]+(1-.5*al)*(fa[i-1] if i else x[i])
    return pd.Series(np.where(ma>fa,1,np.where(ma<fa,-1,0)),index=d.index)
def supertrend(d,n=11,m=6.5):
    a=rma(tr(d),n); mid=(d.high+d.low)/2; bu=mid+m*a; bl=mid-m*a
    c=d.close.to_numpy(); U=bu.to_numpy(); L=bl.to_numpy(); fU=np.full(len(d),np.nan); fL=np.full(len(d),np.nan); dr=np.zeros(len(d),int)
    for i in range(len(d)):
        if i==0 or not np.isfinite(fU[i-1]):
            fU[i]=U[i]; fL[i]=L[i]; dr[i]=1 if c[i]>=mid.iloc[i] else -1; continue
        fU[i]=U[i] if (U[i]<fU[i-1] or c[i-1]>fU[i-1]) else fU[i-1]
        fL[i]=L[i] if (L[i]>fL[i-1] or c[i-1]<fL[i-1]) else fL[i-1]
        dr[i]=1 if c[i]>fU[i] else (-1 if c[i]<fL[i] else dr[i-1])
    return pd.Series(dr,index=d.index),pd.Series(np.where(dr==1,fL,fU),index=d.index),a
def ai_nav(d):
    val=((d.high+d.low)/2).rolling(5).mean(); target=rma(d.close,5); va=val.to_numpy(); ta=target.to_numpy(); kn=np.full(len(d),np.nan)
    for i in range(len(d)):
        ix=np.arange(max(0,i-30),i); ix=ix[np.isfinite(va[ix])&np.isfinite(ta[ix])]
        if len(ix)>=3 and np.isfinite(ta[i]):
            ds=np.abs(ta[i]-va[ix]); kn[i]=np.nanmean(ta[ix[np.argsort(ds)[:3]]])
    kn=pd.Series(kn,index=d.index); price=(kn+d.close)/2; c=rma(kn.shift(1),50).to_numpy(); o=rma(kn,50).to_numpy(); pa=price.to_numpy(); pred=np.full(len(d),np.nan)
    for i in range(len(d)):
        ix=np.arange(max(0,i-10),i); ix=ix[np.isfinite(pa[ix])&np.isfinite(c[ix])&np.isfinite(o[ix])]
        if np.isfinite(pa[i]) and len(ix):
            j=ix[np.argmin(np.abs(pa[i]-pa[ix]))]; pred[i]=1 if c[j]>o[j] else -1
    p=pd.Series(pred,index=d.index).rolling(3).mean()
    return pd.Series(np.where(p>0,1,np.where(p<0,-1,0)),index=d.index)
frames={}
for sym,g in df.groupby('symbol'):
    h=g[g.timeframe=='1h'].sort_values('time_ms').reset_index(drop=True).copy()
    q=g[g.timeframe=='4h'].sort_values('time_ms').reset_index(drop=True).copy()
    if len(h)<250 or len(q)<100: continue
    h=h.set_index('dt'); q=q.set_index('dt')
    qx=q[['close']].copy(); qx.index=qx.index+pd.Timedelta(hours=4)
    qx['e50']=ema(qx.close,50); qx['e200']=ema(qx.close,200); qx['rsi']=rsi(qx.close); qx['rm']=qx.rsi.rolling(14).mean()
    h['e50']=ema(h.close,50); h['e200']=ema(h.close,200); h['rsi']=rsi(h.close); h['rm']=h.rsi.rolling(14).mean()
    h=h.join(qx[['e50','e200','rsi','rm']].add_suffix('_4h').reindex(h.index,method='ffill'))
    bull=(h.e50>h.e200)&(h.e50_4h>h.e200_4h)&(h.rsi>50)&(h.rsi>h.rm)&(h.rsi_4h>50)&(h.rsi_4h>h.rm_4h)
    bear=(h.e50<h.e200)&(h.e50_4h<h.e200_4h)&(h.rsi<50)&(h.rsi<h.rm)&(h.rsi_4h<50)&(h.rsi_4h<h.rm_4h)
    h['d_ma']=np.where(bull,1,np.where(bear,-1,0)); h['d_htma']=htma(h).values
    h['d_st'],h['st_stop'],h['atr']=supertrend(h,11,6.5); h['d_ai']=ai_nav(h).values
    sig=h[['d_ma','d_htma','d_st','d_ai']]
    h['consensus']=np.where(sig.eq(1).all(axis=1),1,np.where(sig.eq(-1).all(axis=1),-1,0))
    h['symbol']=sym; frames[sym]=h.reset_index()
times=pd.concat([x[['dt']] for x in frames.values()]); end=times.dt.max()
wd=int(os.environ.get('WINDOW_DAYS','0')); start=end-pd.Timedelta(days=wd) if wd else times.dt.min()
events=[]
for sym,h in frames.items():
    c=h.consensus.fillna(0).astype(int)
    for i in range(1,len(h)-1):
        side=int(c.iloc[i]); t=h.dt.iloc[i]
        if t>=start and side and side!=int(c.iloc[i-1]): events.append((t,sym,i,side))
events.sort(key=lambda z:(z[0],z[1]))
fee=.0005; slip=.0002; funding8=.0001
trades=[]; active=[]; equity=200.; peak=200.; maxdd=0.
def realize(cut=None,force=False):
    global equity,peak,maxdd,active
    ready=sorted([a for a in active if force or a['exit_time']<=cut],key=lambda a:a['exit_time'])
    for a in ready:
        equity+=a['net']; peak=max(peak,equity); maxdd=max(maxdd,(peak-equity)/peak if peak else 0)
        trades[a['idx']]['equity_after']=round(equity,4); active.remove(a)
for t,sym,i,side in events:
    if len(trades)>=40: break
    h=frames[sym]; er=h.iloc[i+1]; et=er['dt']; realize(et)
    if len(active)>=8 or any(a['symbol']==sym for a in active): continue
    entry=float(er.open); stp=float(entry-side*1.5*float(h.atr.iloc[i]))
    if not np.isfinite(stp) or (side==1 and stp>=entry) or (side==-1 and stp<=entry): continue
    rd=abs(entry-stp)
    if rd/entry>.08: continue
    before=equity; risk=before*.01; qty=risk/rd; notional=qty*entry
    if notional>before*5: qty=before*5/entry; notional=qty*entry
    target=entry+side*2*rd; xi=None; xp=None; reason=None
    for j in range(i+1,min(i+73,len(h))):
        b=h.iloc[j]; sl=(float(b.low)<=stp) if side==1 else (float(b.high)>=stp); tp=(float(b.high)>=target) if side==1 else (float(b.low)<=target)
        if sl: xi=j; xp=stp; reason='SL'; break
        if tp: xi=j; xp=target; reason='TP 2R'; break
    if xi is None: xi=min(i+72,len(h)-1); xp=float(h.close.iloc[xi]); reason='Time exit 72h'
    xt=h.dt.iloc[xi]; hours=max(1,(xt-et).total_seconds()/3600)
    gross=qty*(xp*(1-slip*side)-entry*(1+slip*side))*side
    fees=qty*(entry+xp)*fee; slipcost=qty*(entry+xp)*slip; fund=notional*funding8*hours/8; net=gross-fees-fund
    idx=len(trades); trades.append(dict(trade=idx+1,symbol=sym,side='LONG' if side==1 else 'SHORT',signal_time=t.isoformat(),entry_time=et.isoformat(),exit_time=xt.isoformat(),entry=entry,stop=stp,target=target,exit=xp,exit_reason=reason,held_hours=hours,risk_cash=risk,notional=notional,gross_pnl=gross,fees=fees,slippage_cost=slipcost,funding_estimate=fund,net_pnl=net,net_R=net/risk,equity_before=before,equity_after=None))
    active.append(dict(symbol=sym,exit_time=xt,net=net,idx=idx))
realize(force=True)
out=pd.DataFrame(trades); out.to_csv(os.path.join(OUT_DIR,'four_indicator_40_trades.csv'),index=False)
if len(out):
    wins=out[out.net_pnl>0]; losses=out[out.net_pnl<0]
    summary=dict(symbols=len(frames),timeframes_in_dataset=['5m','15m','1h','4h'],strategy_signal_timeframe='1h',higher_timeframe_confirmation='4h',test_start=start.isoformat(),test_end=end.isoformat(),qualifying_consensus_events=len(events),trades_executed=len(out),initial_equity=200.,final_equity=round(equity,4),net_pnl=round(equity-200,4),return_pct=round((equity/200-1)*100,3),win_rate_pct=round(len(wins)/len(out)*100,2),profit_factor=round(wins.net_pnl.sum()/abs(losses.net_pnl.sum()),4) if len(losses) else None,avg_net_R=round(out.net_R.mean(),4),max_drawdown_pct=round(maxdd*100,3),drawdown_basis='realized closed-trade equity; open positions not marked to market',fees_total=round(out.fees.sum(),4),slippage_cost_total=round(out.slippage_cost.sum(),4),funding_estimate_total=round(out.funding_estimate.sum(),4),exit_reasons=out.exit_reason.value_counts().to_dict(),note='Research proxy. MTF MA/RSI and HTMA implemented from supplied source; Supertrend and AI Navigator reconstructed from available settings/summary, not exact source parity. 1h signals + 4h MTF confirmation; next-bar entry; 1.5 ATR stop; 2R target; 72h time exit; 1% risk; 5x notional cap; max 8 concurrent; fees 0.05% per side; slippage 0.02% per side; funding proxy 0.01% per 8h.')
else: summary=dict(trades_executed=0,qualifying_consensus_events=len(events),symbols=len(frames))
open(os.path.join(OUT_DIR,'four_indicator_summary.json'),'w').write(json.dumps(summary,indent=2))
print(json.dumps(summary,indent=2))
