#!/usr/bin/env node
/**
 * Isolated futures backtest for %R Trend Exhaustion [upslidedown] v2.3.
 *
 * Implements the author's default "Standard (2 Period)" oscillator and the default
 * "3 Reversal Trade @ Triangle" signal logic using closed OHLCV candles only.
 * Research harness rules (not indicator-author trade rules): next-bar-open entry,
 * 1 ATR(17) stop, 1.5R target, 24h max hold, stop-first same-candle resolution.
 *
 * Public XT market data only. No exchange credentials, orders, or Telegram sends.
 */
import fs from "node:fs";

const API = "https://fapi.xt.com";
const DAYS = Number(process.env.BACKTEST_DAYS || 90);
const ATR_PERIOD = 17;
const STOP_ATR = 1.0;
const TARGET_R = 1.5;
const MAX_HOLD_HOURS = 24;
const FEE_PER_SIDE = 0.0005;       // assumed 0.05% per side, not account-specific
const SLIPPAGE_PER_SIDE = 0.0002;  // assumed 0.02% per side
const COST_MULTIPLIERS = [1, 1.5, 2];
const CONCURRENCY = 4;
const MIN_REQUEST_INTERVAL_MS = 120;

const SYMBOLS = [
  "btc_usdt","eth_usdt","bnb_usdt","xrp_usdt","sol_usdt","ada_usdt","doge_usdt",
  "trx_usdt","link_usdt","avax_usdt","ltc_usdt","bch_usdt","dot_usdt","uni_usdt",
  "aave_usdt","etc_usdt","xlm_usdt","hbar_usdt","atom_usdt","near_usdt","apt_usdt",
  "arb_usdt","op_usdt","inj_usdt","sui_usdt","fil_usdt","icp_usdt","render_usdt","stx_usdt"
];

const TIMEFRAMES = [
  { name:"5m", xt:"5m", minutes:5, chart:"5" },
  { name:"15m", xt:"15m", minutes:15, chart:"15" },
  { name:"30m", xt:"30m", minutes:30, chart:"30" },
  { name:"1h", xt:"1h", minutes:60, chart:"60" },
  { name:"4h", xt:"4h", minutes:240, chart:"240" }
];

const CONFIG = {
  fastLength: 21,
  fastSmoothingLength: 7,
  slowLength: 112,
  slowSmoothingLength: 3,
  smoothing: "EMA",
  threshold: 20,
  formula: "Standard (2 Period)",
  strategy: "3 Reversal Trade @ Triangle"
};

let lastRequestAt = 0;
let requestQueue = Promise.resolve();

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
async function rateLimit() {
  const pending = requestQueue.then(async () => {
    const wait = MIN_REQUEST_INTERVAL_MS - (Date.now() - lastRequestAt);
    if (wait > 0) await sleep(wait);
    lastRequestAt = Date.now();
  });
  requestQueue = pending.catch(() => {});
  return pending;
}

function validCandle(c) {
  return [c.open,c.high,c.low,c.close].every(Number.isFinite) &&
    c.open > 0 && c.low > 0 && c.high >= c.low &&
    c.low <= Math.min(c.open,c.close) &&
    c.high >= Math.max(c.open,c.close);
}

async function fetchPage(symbol, interval, start, end) {
  const params = new URLSearchParams({
    symbol, interval, startTime:String(start), endTime:String(end), limit:"1500"
  });
  const url = API + "/future/market/v1/public/q/kline?" + params.toString();
  let lastError;
  for (let attempt=0; attempt<5; attempt++) {
    await rateLimit();
    try {
      const response = await fetch(url, {headers:{"User-Agent":"CryptoDigest-Research/1.0"}});
      if (response.status===429 || response.status>=500) {
        await sleep(500*(attempt+1));
        continue;
      }
      if (!response.ok) throw new Error("HTTP "+response.status);
      const body = await response.json();
      if (!body || body.returnCode!==0 || !Array.isArray(body.result)) {
        throw new Error("XT payload rejected: "+JSON.stringify(body).slice(0,180));
      }
      return body.result;
    } catch (error) {
      lastError=error;
      if (attempt<4) await sleep(400*(attempt+1));
    }
  }
  throw lastError || new Error("unknown fetch error");
}

async function fetchCandles(symbol, tf, startMs, endMs) {
  const step=tf.minutes*60_000;
  const pageSpan=1499*step;
  const found=new Map();
  let cursor=startMs;
  while (cursor<endMs) {
    const pageEnd=Math.min(endMs,cursor+pageSpan);
    const rows=await fetchPage(symbol,tf.xt,cursor,pageEnd);
    for (const row of rows) {
      let time=Number(row.t);
      if (time<1e11) time*=1000;
      const candle={
        time,
        open:Number(row.o), high:Number(row.h), low:Number(row.l), close:Number(row.c)
      };
      if (time>=startMs && time<endMs && time%step===0 &&
          time+step<=endMs && validCandle(candle)) {
        found.set(time,candle);
      }
    }
    cursor=pageEnd;
  }
  return [...found.values()].sort((a,b)=>a.time-b.time);
}

function splitSegments(bars, stepMs) {
  const segments=[];
  let current=[];
  for (const bar of bars) {
    if (current.length && bar.time-current[current.length-1].time!==stepMs) {
      segments.push(current);
      current=[];
    }
    current.push(bar);
  }
  if (current.length) segments.push(current);
  return segments;
}

/** TradingView Williams %R: 100 * (source - highest(high,n)) / (highest(high,n)-lowest(low,n)). */
function williamsR(bars, length) {
  const out=new Array(bars.length).fill(null);
  let maxDeque=[], minDeque=[], maxHead=0, minHead=0;
  for (let i=0;i<bars.length;i++) {
    const expire=i-length;
    while (maxHead<maxDeque.length && maxDeque[maxHead]<=expire) maxHead++;
    while (minHead<minDeque.length && minDeque[minHead]<=expire) minHead++;
    while (maxDeque.length>maxHead && bars[maxDeque[maxDeque.length-1]].high<=bars[i].high) maxDeque.pop();
    while (minDeque.length>minHead && bars[minDeque[minDeque.length-1]].low>=bars[i].low) minDeque.pop();
    maxDeque.push(i);
    minDeque.push(i);
    if (i>=length-1) {
      const highest=bars[maxDeque[maxHead]].high;
      const lowest=bars[minDeque[minHead]].low;
      const range=highest-lowest;
      if (range>0) out[i]=100*(bars[i].close-highest)/range;
    }
    if (maxHead>1024 && maxHead*2>maxDeque.length) { maxDeque=maxDeque.slice(maxHead); maxHead=0; }
    if (minHead>1024 && minHead*2>minDeque.length) { minDeque=minDeque.slice(minHead); minHead=0; }
  }
  return out;
}

/** Pine ta.ema equivalent; null observations do not seed or overwrite the running EMA. */
function emaSeries(values, period) {
  const out=new Array(values.length).fill(null);
  const alpha=2/(period+1);
  let state=null;
  for (let i=0;i<values.length;i++) {
    const value=values[i];
    if (!Number.isFinite(value)) continue;
    state=state===null ? value : alpha*value+(1-alpha)*state;
    out[i]=state;
  }
  return out;
}

function atrSeries(bars, period=ATR_PERIOD) {
  const out=new Array(bars.length).fill(null);
  if (bars.length<=period) return out;
  const tr=new Array(bars.length).fill(null);
  for (let i=1;i<bars.length;i++) {
    const b=bars[i], prev=bars[i-1].close;
    tr[i]=Math.max(b.high-b.low,Math.abs(b.high-prev),Math.abs(b.low-prev));
  }
  let seed=0;
  for (let i=1;i<=period;i++) seed+=tr[i];
  out[period]=seed/period;
  for (let i=period+1;i<bars.length;i++) {
    out[i]=(out[i-1]*(period-1)+tr[i])/period;
  }
  return out;
}

function buildSignals(bars) {
  const fastRaw=williamsR(bars,CONFIG.fastLength);
  const slowRaw=williamsR(bars,CONFIG.slowLength);
  const fast=emaSeries(fastRaw,CONFIG.fastSmoothingLength);
  const slow=emaSeries(slowRaw,CONFIG.slowSmoothingLength);
  const events=[];
  let wasOverbought=false;
  let wasOversold=false;
  const upper=-CONFIG.threshold;
  const lower=-100+CONFIG.threshold;

  for (let i=0;i<bars.length;i++) {
    if (!Number.isFinite(fast[i]) || !Number.isFinite(slow[i])) continue;
    const overbought=fast[i]>=upper && slow[i]>=upper;
    const oversold=fast[i]<=lower && slow[i]<=lower;

    // Default Strategy Entry = "3 Reversal Trade @ Triangle".
    // Signals/alerts are once-per-bar-close; executable entry is next candle open.
    const bearishReversal=!overbought && wasOverbought;
    const bullishReversal=!oversold && wasOversold;
    if (bearishReversal) {
      events.push({index:i,time:bars[i].time,direction:-1,signal:"overbought_exit_short"});
    } else if (bullishReversal) {
      events.push({index:i,time:bars[i].time,direction:1,signal:"oversold_exit_long"});
    }
    wasOverbought=overbought;
    wasOversold=oversold;
  }
  return events;
}

function toIso(ms) { return new Date(ms).toISOString(); }
function mean(values) { return values.length?values.reduce((a,b)=>a+b,0)/values.length:null; }
function profitFactor(values) {
  const wins=values.filter(x=>x>0).reduce((a,b)=>a+b,0);
  const losses=-values.filter(x=>x<0).reduce((a,b)=>a+b,0);
  return losses>0?wins/losses:(wins>0?null:0);
}
function maxDrawdown(values) {
  let equity=0, peak=0, drawdown=0;
  for (const value of values) {
    equity+=value;
    peak=Math.max(peak,equity);
    drawdown=Math.max(drawdown,peak-equity);
  }
  return drawdown;
}
function metrics(trades, key="netR1x") {
  const ordered=trades.slice().sort((a,b)=>a.exitTime.localeCompare(b.exitTime));
  const values=ordered.map(t=>t[key]).filter(Number.isFinite);
  return {
    trades:values.length,
    winRatePct:values.length?100*values.filter(x=>x>0).length/values.length:null,
    expectancyR:mean(values),
    profitFactor:profitFactor(values),
    totalR:values.reduce((a,b)=>a+b,0),
    maxDrawdownR:maxDrawdown(values),
    expectancyR_1_5x:mean(ordered.map(t=>t.netR1_5x)),
    expectancyR_2x:mean(ordered.map(t=>t.netR2x)),
    pf_1_5x:profitFactor(ordered.map(t=>t.netR1_5x)),
    pf_2x:profitFactor(ordered.map(t=>t.netR2x))
  };
}

function simulate(events,bars,atrAt,segmentEndAt,tf,symbol,splitName,splitStart,splitEnd) {
  const stepMs=tf.minutes*60_000;
  const maxHoldBars=Math.max(1,Math.floor(MAX_HOLD_HOURS*60/tf.minutes));
  const trades=[];
  let busyUntil=-1;
  for (const event of events) {
    const entryIndex=event.index+1;
    if (entryIndex<=busyUntil || entryIndex<1) continue;
    const entryBar=bars[entryIndex];
    if (!entryBar || entryBar.time<splitStart || entryBar.time>=splitEnd) continue;
    const plannedEnd=entryIndex+maxHoldBars-1;
    if (entryBar.time+(maxHoldBars-1)*stepMs>=splitEnd) continue;
    const atr=atrAt[event.index];
    if (!(Number.isFinite(atr)&&atr>0)) continue;
    const endOfSegment=segmentEndAt[entryIndex];
    if (plannedEnd>endOfSegment || plannedEnd>=bars.length) continue;

    const direction=event.direction;
    const entryRaw=entryBar.open;
    const entryFill=entryRaw*(1+direction*SLIPPAGE_PER_SIDE);
    const riskDistance=STOP_ATR*atr;
    const stop=entryFill-direction*riskDistance;
    const target=entryFill+direction*TARGET_R*riskDistance;

    let exitRaw=null, exitIndex=null, exitReason="time_exit";
    for (let j=entryIndex;j<=plannedEnd;j++) {
      const bar=bars[j];
      const hitStop=direction===1?bar.low<=stop:bar.high>=stop;
      const hitTarget=direction===1?bar.high>=target:bar.low<=target;
      // Conservative: stop first if both levels are crossed inside one OHLC candle.
      if (hitStop) { exitRaw=stop; exitIndex=j; exitReason="stop"; break; }
      if (hitTarget) { exitRaw=target; exitIndex=j; exitReason="target"; break; }
    }
    if (exitRaw===null) {
      exitIndex=plannedEnd;
      exitRaw=bars[exitIndex].close;
    }
    const exitFill=exitRaw*(1-direction*SLIPPAGE_PER_SIDE);
    const grossR=direction*(exitRaw-entryRaw)/riskDistance;
    const netFor=(multiplier)=>{
      const entry=entryRaw*(1+direction*SLIPPAGE_PER_SIDE*multiplier);
      const exit=exitRaw*(1-direction*SLIPPAGE_PER_SIDE*multiplier);
      const feeR=FEE_PER_SIDE*multiplier*(entry+exit)/riskDistance;
      return direction*(exit-entry)/riskDistance-feeR;
    };
    trades.push({
      symbol,timeframe:tf.name,split:splitName,signal:event.signal,
      side:direction===1?"LONG":"SHORT",
      signalTime:toIso(event.time),
      entryTime:toIso(entryBar.time),
      exitTime:toIso(bars[exitIndex].time),
      entry:entryFill,stop,target,exit:exitFill,exitReason,
      holdBars:exitIndex-entryIndex+1,
      grossR,netR1x:netFor(1),netR1_5x:netFor(1.5),netR2x:netFor(2)
    });
    busyUntil=exitIndex;
  }
  return trades;
}

async function runOne(symbol,tf,startMs,endMs,splitMs) {
  const bars=await fetchCandles(symbol,tf,startMs,endMs);
  const stepMs=tf.minutes*60_000;
  if (bars.length<150) {
    return {symbol,timeframe:tf.name,status:"insufficient_history",candles:bars.length,trades:[],events:0,coverage:{gaps:0,segments:0}};
  }
  const segments=splitSegments(bars,stepMs);
  const globalIndex=new Map(bars.map((bar,i)=>[bar.time,i]));
  const atrAt=new Array(bars.length).fill(null);
  const segmentEndAt=new Array(bars.length).fill(-1);
  const events=[];
  for (const segment of segments) {
    const startIndex=globalIndex.get(segment[0].time);
    const endIndex=globalIndex.get(segment[segment.length-1].time);
    const localAtr=atrSeries(segment);
    const localSignals=buildSignals(segment);
    for (let k=0;k<segment.length;k++) {
      atrAt[startIndex+k]=localAtr[k];
      segmentEndAt[startIndex+k]=endIndex;
    }
    for (const event of localSignals) {
      events.push({...event,index:startIndex+event.index,time:event.time});
    }
  }
  events.sort((a,b)=>a.index-b.index);
  const trades=[];
  const trainEvents=events.filter(e=>bars[e.index+1]&&bars[e.index+1].time>=startMs&&bars[e.index+1].time<splitMs);
  const oosEvents=events.filter(e=>bars[e.index+1]&&bars[e.index+1].time>=splitMs&&bars[e.index+1].time<endMs);
  trades.push(...simulate(trainEvents,bars,atrAt,segmentEndAt,tf,symbol,"Train",startMs,splitMs));
  trades.push(...simulate(oosEvents,bars,atrAt,segmentEndAt,tf,symbol,"OOS",splitMs,endMs));

  return {
    symbol,timeframe:tf.name,status:"ok",candles:bars.length,
    start:toIso(bars[0].time),end:toIso(bars[bars.length-1].time),
    events:events.length,
    longSignals:events.filter(e=>e.direction===1).length,
    shortSignals:events.filter(e=>e.direction===-1).length,
    trades,
    coverage:{gaps:Math.max(0,segments.length-1),segments:segments.length}
  };
}

async function poolMap(items,concurrency,fn) {
  const results=new Array(items.length);
  let next=0;
  const workers=Array.from({length:concurrency},async()=>{
    while (true) {
      const i=next++;
      if (i>=items.length) return;
      try { results[i]=await fn(items[i]); }
      catch(error) {
        results[i]={...items[i],timeframe:items[i].timeframe.name,status:"fetch_or_calculation_error",error:String(error).slice(0,500),trades:[],events:0};
      }
      const r=results[i];
      console.log("[DONE] "+r.symbol+" "+(typeof r.timeframe==="string"?r.timeframe:r.timeframe.name)+" "+r.status+
        " candles="+(r.candles||0)+" signals="+(r.events||0)+" trades="+(r.trades||[]).length);
    }
  });
  await Promise.all(workers);
  return results;
}

function csv(rows,columns) {
  const esc=(value)=>{
    if (value===null||value===undefined) return "";
    const s=String(value);
    return /[",\n]/.test(s)?'"'+s.replace(/"/g,'""')+'"':s;
  };
  return [columns.join(","),...rows.map(row=>columns.map(k=>esc(row[k])).join(","))].join("\n")+"\n";
}

function mainSummary(results) {
  const trades=results.flatMap(r=>r.trades||[]);
  const aggregate=[];
  const perSymbol=[];
  for (const tf of TIMEFRAMES) {
    for (const split of ["Train","OOS"]) {
      const group=trades.filter(t=>t.timeframe===tf.name&&t.split===split);
      aggregate.push({timeframe:tf.name,split,...metrics(group)});
      for (const symbol of SYMBOLS) {
        const symbolTrades=group.filter(t=>t.symbol===symbol);
        perSymbol.push({symbol,timeframe:tf.name,split,...metrics(symbolTrades)});
      }
    }
  }
  return {trades,aggregate,perSymbol};
}

async function main() {
  const endMs=Date.now();
  const startMs=endMs-DAYS*24*60*60*1000;
  const splitMs=startMs+(endMs-startMs)*0.6;
  const tasks=SYMBOLS.flatMap(symbol=>TIMEFRAMES.map(timeframe=>({symbol,timeframe})));
  console.log("[START] Williams %R Trend Exhaustion: "+tasks.length+
    " symbol-timeframe pairs; "+DAYS+" days; 60/40 chronological split.");
  const results=await poolMap(tasks,CONCURRENCY,task=>
    runOne(task.symbol,task.timeframe,startMs,endMs,splitMs)
  );
  const {trades,aggregate,perSymbol}=mainSummary(results);
  const coverage=results.map(r=>({
    symbol:r.symbol,timeframe:r.timeframe,status:r.status,candles:r.candles||0,
    start:r.start||null,end:r.end||null,signals:r.events||0,longSignals:r.longSignals||0,
    shortSignals:r.shortSignals||0,trades:(r.trades||[]).length,
    gaps:r.coverage?.gaps??null,segments:r.coverage?.segments??null,error:r.error||null
  }));
  const report={
    generatedAt:new Date().toISOString(),
    exchange:"XT USDT-M perpetual futures public OHLCV",
    lookbackDays:DAYS,symbolCount:SYMBOLS.length,timeframes:TIMEFRAMES.map(x=>x.name),
    split:{train:"first 60% by time",oos:"last 40% by time",boundary:toIso(splitMs)},
    indicator:{
      name:"%R Trend Exhaustion [upslidedown]",
      publishedVersion:"v2.3",
      publishedSource:"Pine Script v6; source by upslidedown, mirrored in theonetrade/pynecore-strategies repository",
      implementation:"Core default Williams %R and reversal logic reimplemented for closed OHLC bars; not executed by TradingView's Pine runtime.",
      settings:CONFIG,
      signalSemantics:"Default strategy 3, Reversal Trade @ Triangle: exit overbought -> SHORT; exit oversold -> LONG; signal on candle close."
    },
    execution:{
      entry:"next candle open after signal candle closes",
      stop:"1.0 x ATR(17)",
      target:"1.5R",
      maxHold:"24 hours",
      sameCandleAmbiguity:"assume stop first if both stop and target are touched in one candle",
      assumedFeePerSidePct:0.05,
      assumedSlippagePerSidePct:0.02,
      costsStressMultipliers:COST_MULTIPLIERS,
      historicalFunding:"not included in this first pass",
      leverage:"R-normalized; no leverage multiplier applied",
      note:"Fee and slippage are fixed research assumptions, not confirmed user-specific XT fee settings."
    },
    coverage,
    totals:{
      symbolTimeframePairs:results.length,
      successfulPairs:results.filter(r=>r.status==="ok").length,
      failedPairs:results.filter(r=>r.status!=="ok").length,
      signals:results.reduce((n,r)=>n+(r.events||0),0),
      trades:trades.length,
      oosTrades:trades.filter(t=>t.split==="OOS").length
    },
    aggregate,perSymbol,trades
  };
  fs.writeFileSync("williams_r_exhaustion_summary.json",JSON.stringify(report,null,2));
  const md=[];
  md.push("# %R Trend Exhaustion [upslidedown] — Futures Backtest");
  md.push("");
  md.push("- Generated: "+report.generatedAt);
  md.push("- Lookback: "+DAYS+" days; symbols: "+SYMBOLS.length+"; timeframes: "+TIMEFRAMES.map(x=>x.name).join(", "));
  md.push("- Coverage: "+report.totals.successfulPairs+"/"+report.totals.symbolTimeframePairs+" symbol-timeframe pairs successful");
  md.push("- Train/OOS split boundary: "+report.split.boundary+" UTC");
  md.push("- Defaults: Williams %R 21/112, EMA smoothing 7/3, threshold 20, Standard (2 Period), triangle reversal signals");
  md.push("- Trade model: next-bar-open entry, 1 ATR(17) stop, 1.5R target, 24h time exit, stop-first ambiguous bars");
  md.push("- Costs: 0.05% fee/side + 0.02% slippage/side; 1.5x/2x stress; funding excluded");
  md.push("");
  md.push("| TF | Split | Trades | WR | Expectancy R | PF | Total R | Max DD R | Exp @1.5x | Exp @2x |");
  md.push("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|");
  for (const r of aggregate) {
    md.push("| "+r.timeframe+" | "+r.split+" | "+r.trades+" | "+
      (r.winRatePct===null?"—":r.winRatePct.toFixed(1)+"%")+" | "+
      (r.expectancyR===null?"—":r.expectancyR.toFixed(3))+" | "+
      (r.profitFactor===null?"—":r.profitFactor.toFixed(3))+" | "+
      r.totalR.toFixed(2)+" | "+r.maxDrawdownR.toFixed(2)+" | "+
      (r.expectancyR_1_5x===null?"—":r.expectancyR_1_5x.toFixed(3))+" | "+
      (r.expectancyR_2x===null?"—":r.expectancyR_2x.toFixed(3))+" |");
  }
  md.push("");
  md.push("## OOS per-timeframe details");
  md.push("");
  md.push("| TF | Trades | WR | Expectancy R | PF | Positive symbols | Symbols with >=30 trades |");
  md.push("|---|---:|---:|---:|---:|---:|---:|");
  for (const tf of TIMEFRAMES) {
    const r=aggregate.find(x=>x.timeframe===tf.name&&x.split==="OOS");
    const syms=perSymbol.filter(x=>x.timeframe===tf.name&&x.split==="OOS");
    md.push("| "+tf.name+" | "+r.trades+" | "+(r.winRatePct===null?"—":r.winRatePct.toFixed(1)+"%")+" | "+
      (r.expectancyR===null?"—":r.expectancyR.toFixed(3))+" | "+
      (r.profitFactor===null?"—":r.profitFactor.toFixed(3))+" | "+
      syms.filter(x=>x.trades>0&&x.expectancyR>0).length+"/29 | "+
      syms.filter(x=>x.trades>=30).length+"/29 |");
  }
  md.push("");
  md.push("## Methodology notes");
  md.push("");
  md.push("- The author's default triangle reversal strategy is tested; alternative square/crossover modes are not mixed into this result.");
  md.push("- Williams %R uses the current and preceding bars only. EMA smoothing uses current/past values. Signals are evaluated only at candle close; entry is on the next candle open.");
  md.push("- The mirror labels the live-bar indicator as repainting; this test deliberately excludes live/intrabar signals.");
  md.push("- This is a core-logic reimplementation from the public Pine source, not a TradingView Pine runtime execution. No independent Pine-vs-engine parity test has been run.");
  md.push("- Funding, liquidation mechanics, and account leverage are not modeled.");
  md.push("- Per-symbol results with fewer than 30 OOS trades are exploratory, not conclusive.");
  md.push("");
  md.push("## Coverage issues");
  md.push("");
  for (const r of coverage.filter(x=>x.status!=="ok")) {
    md.push("- "+r.symbol+" "+r.timeframe+": "+r.status+"; candles="+r.candles+(r.error?"; "+r.error:""));
  }
  fs.writeFileSync("williams_r_exhaustion_summary.md",md.join("\n")+"\n");

  const aggregateColumns=["timeframe","split","trades","winRatePct","expectancyR","profitFactor","totalR","maxDrawdownR","expectancyR_1_5x","expectancyR_2x","pf_1_5x","pf_2x"];
  fs.writeFileSync("williams_r_exhaustion_metrics.csv",csv(aggregate,aggregateColumns));
  const symbolColumns=["symbol","timeframe","split","trades","winRatePct","expectancyR","profitFactor","totalR","maxDrawdownR","expectancyR_1_5x","expectancyR_2x"];
  fs.writeFileSync("williams_r_exhaustion_symbol_metrics.csv",csv(perSymbol,symbolColumns));
  const tradeColumns=["symbol","timeframe","split","signal","side","signalTime","entryTime","exitTime","entry","stop","target","exit","exitReason","holdBars","grossR","netR1x","netR1_5x","netR2x"];
  fs.writeFileSync("williams_r_exhaustion_trades.csv",csv(trades,tradeColumns));

  console.log("[SUMMARY] "+JSON.stringify(report.totals));
  for (const tf of TIMEFRAMES) {
    const r=aggregate.find(x=>x.timeframe===tf.name&&x.split==="OOS");
    console.log("[OOS] "+tf.name+" n="+r.trades+" WR="+r.winRatePct+" ExpR="+r.expectancyR+" PF="+r.profitFactor+" totalR="+r.totalR);
  }
  if (report.totals.successfulPairs<100) process.exitCode=1;
}
main().catch(error=>{console.error("[FATAL]",error);process.exitCode=1;});
