#!/usr/bin/env node
/**
 * Isolated historical futures backtest for LuxAlgo Support and Resistance Signals MTF.
 * Research-only: public XT market data, no account credentials, no orders, no Telegram.
 *
 * Signal semantics are taken from the third-party port of the published TradingView script.
 * Entry/exit and risk rules below are our explicit mechanical test harness, not rules supplied
 * by the indicator author.
 */
import fs from "node:fs";
import { calculateSupportResistanceSignalsMtf } from "lightweight-charts-indicators";

const API = "https://fapi.xt.com";
const DAYS = Number(process.env.BACKTEST_DAYS || 90);
const FEE = 0.0005;       // assumed 0.05% per side; not a claim about the user's XT tier
const SLIPPAGE = 0.0002;  // assumed 0.02% per side
const STOP_ATR = 1.0;
const TARGET_R = 1.5;
const MAX_HOLD_HOURS = 24;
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
  { name: "5m", xt: "5m", minutes: 5 },
  { name: "15m", xt: "15m", minutes: 15 },
  { name: "30m", xt: "30m", minutes: 30 },
  { name: "1h", xt: "1h", minutes: 60 },
  { name: "4h", xt: "4h", minutes: 240 }
];
const CATEGORIES = ["breakout","retest","test","rejection","all"];
const CATEGORY_PRIORITY = { breakout: 1, retest: 2, test: 3, rejection: 4 };
const TF_CHART = { "5m":"5", "15m":"15", "30m":"30", "1h":"60", "4h":"240" };
let lastRequestAt = 0;
let requestQueue = Promise.resolve();

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
async function rateLimit() {
  const run = requestQueue.then(async () => {
    const wait = MIN_REQUEST_INTERVAL_MS - (Date.now() - lastRequestAt);
    if (wait > 0) await sleep(wait);
    lastRequestAt = Date.now();
  });
  requestQueue = run.catch(() => {});
  return run;
}
function validCandle(c) {
  return [c.open,c.high,c.low,c.close,c.volume].every(Number.isFinite) &&
    c.open > 0 && c.low > 0 && c.high >= c.low &&
    c.low <= Math.min(c.open,c.close) && c.high >= Math.max(c.open,c.close);
}
async function fetchPage(symbol, interval, start, end) {
  const params = new URLSearchParams({
    symbol, interval, startTime: String(start), endTime: String(end), limit: "1500"
  });
  const url = API + "/future/market/v1/public/q/kline?" + params.toString();
  let lastError;
  for (let attempt=0; attempt<5; attempt++) {
    await rateLimit();
    try {
      const response = await fetch(url, { headers: { "User-Agent": "CryptoDigest-Research/1.0" } });
      if (response.status === 429 || response.status >= 500) {
        await sleep(500 * (attempt + 1));
        continue;
      }
      if (!response.ok) throw new Error("HTTP " + response.status);
      const body = await response.json();
      if (!body || body.returnCode !== 0 || !Array.isArray(body.result)) {
        throw new Error("XT payload rejected: " + JSON.stringify(body).slice(0,180));
      }
      return body.result;
    } catch (error) {
      lastError = error;
      if (attempt < 4) await sleep(400 * (attempt + 1));
    }
  }
  throw lastError || new Error("unknown fetch error");
}
async function fetchCandles(symbol, tf, startMs, endMs) {
  const step = tf.minutes * 60_000;
  const pageSpan = 1499 * step;
  const found = new Map();
  let cursor = startMs;
  while (cursor < endMs) {
    const pageEnd = Math.min(endMs, cursor + pageSpan);
    const rows = await fetchPage(symbol, tf.xt, cursor, pageEnd);
    for (const row of rows) {
      let t = Number(row.t);
      if (t < 1e11) t *= 1000;
      const c = {
        time: t,
        open: Number(row.o), high: Number(row.h), low: Number(row.l), close: Number(row.c),
        // XT futures API field "a" is base volume; "v" is turnover.
        volume: Number(row.a ?? row.amount ?? 0)
      };
      if (t >= startMs && t < endMs && t % step === 0 && validCandle(c) && t + step <= endMs) {
        found.set(t,c);
      }
    }
    cursor = pageEnd;
  }
  return [...found.values()].sort((a,b) => a.time-b.time);
}
function splitSegments(bars, stepMs) {
  const segments = [];
  let current = [];
  for (const bar of bars) {
    if (current.length && bar.time - current[current.length-1].time !== stepMs) {
      segments.push(current);
      current = [];
    }
    current.push(bar);
  }
  if (current.length) segments.push(current);
  return segments;
}
function atrSeries(bars, period=17) {
  const out = new Array(bars.length).fill(null);
  if (bars.length <= period) return out;
  const trs = new Array(bars.length).fill(null);
  for (let i=1; i<bars.length; i++) {
    const b=bars[i], prev=bars[i-1].close;
    trs[i] = Math.max(b.high-b.low,Math.abs(b.high-prev),Math.abs(b.low-prev));
  }
  let seed=0;
  for (let i=1; i<=period; i++) seed += trs[i];
  out[period] = seed/period;
  for (let i=period+1; i<bars.length; i++) {
    out[i] = (out[i-1]*(period-1)+trs[i])/period;
  }
  return out;
}
function classifyAlert(message) {
  if (message.includes("Bullish breakout detected")) return {category:"breakout",direction:1};
  if (message.includes("Bearish breakout detected")) return {category:"breakout",direction:-1};
  if (message.includes("Re-test of support zone detected")) return {category:"retest",direction:1};
  if (message.includes("Re-test of resistance zone detected")) return {category:"retest",direction:-1};
  if (message.includes("Test of support zone detected")) return {category:"test",direction:1};
  if (message.includes("Test of resistance zone detected")) return {category:"test",direction:-1};
  if (message.includes("Rejection of lower prices detected")) return {category:"rejection",direction:1};
  if (message.includes("Rejection of higher prices detected")) return {category:"rejection",direction:-1};
  return null;
}
function toIso(ms) { return new Date(ms).toISOString(); }
function mean(values) { return values.length ? values.reduce((a,b)=>a+b,0)/values.length : null; }
function profitFactor(values) {
  const wins=values.filter(x=>x>0).reduce((a,b)=>a+b,0);
  const losses=-values.filter(x=>x<0).reduce((a,b)=>a+b,0);
  return losses>0 ? wins/losses : wins>0 ? null : 0;
}
function maxDrawdown(values) {
  let equity=0, peak=0, dd=0;
  for (const v of values) { equity+=v; peak=Math.max(peak,equity); dd=Math.max(dd,peak-equity); }
  return dd;
}
function metrics(trades, key="netR1x") {
  const ordered=trades.slice().sort((a,b)=>a.exitTime.localeCompare(b.exitTime));
  const vals=ordered.map(t=>t[key]).filter(Number.isFinite);
  return {
    trades: vals.length,
    winRatePct: vals.length ? 100*vals.filter(x=>x>0).length/vals.length : null,
    expectancyR: mean(vals),
    profitFactor: profitFactor(vals),
    totalR: vals.length ? vals.reduce((a,b)=>a+b,0) : 0,
    maxDrawdownR: maxDrawdown(vals),
    netR1_5x: trades.length ? mean(trades.map(t=>t.netR1_5x)) : null,
    netR2x: trades.length ? mean(trades.map(t=>t.netR2x)) : null
  };
}
function simulateGroup(events, bars, atrAt, segmentEndAt, tf, groupCategory, splitName, splitStart, splitEnd) {
  const stepMs=tf.minutes*60_000;
  const maxHoldBars=Math.max(1,Math.floor(MAX_HOLD_HOURS*60/tf.minutes));
  const trades=[];
  let busyUntil=-1;
  const selected=events.slice().sort((a,b)=>a.index-b.index || CATEGORY_PRIORITY[a.category]-CATEGORY_PRIORITY[b.category]);
  for (const event of selected) {
    const closeSignal = event.freq === "once_per_bar_close";
    const entryIndex = event.index + (closeSignal ? 1 : 0);
    const atrIndex = closeSignal ? event.index : event.index-1;
    if (entryIndex < 1 || atrIndex < 0 || entryIndex <= busyUntil) continue;
    const entryBar=bars[entryIndex];
    if (!entryBar || entryBar.time < splitStart || entryBar.time >= splitEnd) continue;
    if (entryBar.time + (maxHoldBars-1)*stepMs >= splitEnd) continue;
    const atr=atrAt[atrIndex];
    if (!(Number.isFinite(atr) && atr>0)) continue;
    const segEnd=segmentEndAt[entryIndex];
    const plannedEnd=entryIndex+maxHoldBars-1;
    if (plannedEnd>segEnd || plannedEnd>=bars.length) continue;
    const direction=event.direction;
    const entryRaw=entryBar.open;
    const entryFill=entryRaw*(1+direction*SLIPPAGE);
    const riskDistance=STOP_ATR*atr;
    const stop=entryFill-direction*riskDistance;
    const target=entryFill+direction*TARGET_R*riskDistance;
    let exitRaw=null, exitIndex=null, exitReason="time_exit";
    for (let j=entryIndex; j<=plannedEnd; j++) {
      const b=bars[j];
      const hitStop=direction===1 ? b.low<=stop : b.high>=stop;
      const hitTarget=direction===1 ? b.high>=target : b.low<=target;
      // Conservative bar ordering: assume stop first if TP and SL touch in the same candle.
      if (hitStop) { exitRaw=stop; exitIndex=j; exitReason="stop"; break; }
      if (hitTarget) { exitRaw=target; exitIndex=j; exitReason="target"; break; }
    }
    if (exitRaw===null) {
      exitIndex=plannedEnd;
      exitRaw=bars[exitIndex].close;
    }
    const exitFill=exitRaw*(1-direction*SLIPPAGE);
    const grossR=direction*(exitRaw-entryRaw)/riskDistance;
    const netFor=(multiplier)=>{
      const entry=entryRaw*(1+direction*SLIPPAGE*multiplier);
      const exit=exitRaw*(1-direction*SLIPPAGE*multiplier);
      const feeR=FEE*multiplier*(entry+exit)/riskDistance;
      return direction*(exit-entry)/riskDistance-feeR;
    };
    trades.push({
      symbol:event.symbol, timeframe:tf.name, category:groupCategory, signalType:event.category, split:splitName,
      side:direction===1?"LONG":"SHORT", signalTime:toIso(event.time),
      entryTime:toIso(entryBar.time), exitTime:toIso(bars[exitIndex].time),
      signalFreq:event.freq, entry:entryFill, stop, target, exit:exitFill, exitReason,
      holdBars:exitIndex-entryIndex+1, grossR,
      netR1x:netFor(1), netR1_5x:netFor(1.5), netR2x:netFor(2)
    });
    busyUntil=exitIndex;
  }
  return trades;
}
function csvEscape(v) {
  if (v===null || v===undefined) return "";
  const s=String(v);
  return /[",\n]/.test(s) ? '"' + s.replace(/"/g,'""') + '"' : s;
}
function rowsToCsv(rows, columns) {
  return [columns.join(","), ...rows.map(r=>columns.map(k=>csvEscape(r[k])).join(","))].join("\n")+"\n";
}

async function runOne(symbol, tf, startMs, endMs, splitMs) {
  const bars=await fetchCandles(symbol,tf,startMs,endMs);
  const stepMs=tf.minutes*60_000;
  if (bars.length<100) {
    return {symbol, timeframe:tf.name, status:"insufficient_history", candles:bars.length, events:[], trades:[],coverage:{gaps:0,segments:0}};
  }
  const segments=splitSegments(bars,stepMs);
  const atrAt=new Array(bars.length).fill(null);
  const segmentEndAt=new Array(bars.length).fill(-1);
  const globalIndex=new Map(bars.map((b,i)=>[b.time,i]));
  const events=[];
  const inputs={
    srTF:"Chart",srLN:15,srMR:2,srHST:true,mnSH:true,mnMR:1.3,srFBO:true,
    srBS:"Tiny",srTS:"Tiny",srRS:"Tiny",srPS:"Tiny",swSH:"None"
  };
  let segmentId=0;
  for (const seg of segments) {
    const startIndex=globalIndex.get(seg[0].time);
    const endIndex=globalIndex.get(seg[seg.length-1].time);
    const atrs=atrSeries(seg,17);
    for (let k=0;k<seg.length;k++) {
      const idx=startIndex+k;
      atrAt[idx]=atrs[k];
      segmentEndAt[idx]=endIndex;
    }
    if (seg.length>=80) {
      const chart={timeframe:TF_CHART[tf.name],timezone:"UTC",tickerid:"XT:"+symbol,mintick:0.00000001,lastBarConfirmed:true};
      const result=calculateSupportResistanceSignalsMtf(seg,inputs,chart);
      for (const alert of (result.alertCalls||[])) {
        const parsed=classifyAlert(alert.message||"");
        if (!parsed) continue;
        const idx=globalIndex.get(Number(alert.time));
        if (idx===undefined) continue;
        events.push({
          symbol,timeframe:tf.name,category:parsed.category,direction:parsed.direction,
          time:Number(alert.time),index:idx,freq:alert.freq||"once_per_bar"
        });
      }
    }
    segmentId++;
  }
  const unique=new Map();
  for (const e of events) {
    const key=[e.time,e.category,e.direction].join("|");
    if (!unique.has(key)) unique.set(key,e);
  }
  const cleanEvents=[...unique.values()].sort((a,b)=>a.index-b.index);
  const combinedByTime=new Map();
  for (const e of cleanEvents) {
    const prev=combinedByTime.get(e.time);
    if (!prev || CATEGORY_PRIORITY[e.category]<CATEGORY_PRIORITY[prev.category]) combinedByTime.set(e.time,e);
  }
  const allEvents=[...combinedByTime.values()].sort((a,b)=>a.index-b.index);
  const outputTrades=[];
  for (const split of [
    {name:"Train",start:startMs,end:splitMs},
    {name:"OOS",start:splitMs,end:endMs}
  ]) {
    for (const category of CATEGORIES) {
      const categoryEvents=(category==="all"?allEvents:cleanEvents.filter(e=>e.category===category));
      const chosen=categoryEvents.filter(e=>{
        const intendedEntry=e.index+(e.freq==="once_per_bar_close"?1:0);
        return intendedEntry>=0 && bars[intendedEntry] && bars[intendedEntry].time>=split.start && bars[intendedEntry].time<split.end;
      });
      const trades=simulateGroup(chosen,bars,atrAt,segmentEndAt,tf,category,split.name,split.start,split.end);
      outputTrades.push(...trades);
    }
  }
  return {
    symbol,timeframe:tf.name,status:"ok",candles:bars.length,
    start:toIso(bars[0].time),end:toIso(bars[bars.length-1].time),
    rawEvents:cleanEvents.length,
    eventsByType:Object.fromEntries(["breakout","retest","test","rejection"].map(c=>[c,cleanEvents.filter(e=>e.category===c).length])),
    trades:outputTrades,
    coverage:{gaps:Math.max(0,segments.length-1),segments:segments.length}
  };
}
async function poolMap(items, concurrency, fn) {
  const results=new Array(items.length);
  let next=0;
  const workers=Array.from({length:concurrency},async()=>{
    while (true) {
      const i=next++;
      if (i>=items.length) return;
      try { results[i]=await fn(items[i],i); }
      catch (error) {
        results[i]={...items[i],status:"fetch_or_calculation_error",error:String(error).slice(0,500),trades:[],events:[]};
      }
      const r=results[i];
      console.log("[DONE] "+r.symbol+" "+r.timeframe+" "+r.status+" bars="+(r.candles||0)+" trades="+(r.trades||[]).length);
    }
  });
  await Promise.all(workers);
  return results;
}
function buildAggregates(allTrades, resultRows) {
  const summary=[];
  const symbolSummary=[];
  for (const tf of TIMEFRAMES) {
    for (const category of CATEGORIES) {
      for (const split of ["Train","OOS"]) {
        const group=allTrades.filter(t=>t.timeframe===tf.name&&t.category===category&&t.split===split);
        const m=metrics(group);
        summary.push({
          timeframe:tf.name,category,split,...m,
          expectancyR_1_5x:mean(group.map(t=>t.netR1_5x)),
          expectancyR_2x:mean(group.map(t=>t.netR2x)),
          pf_1_5x:profitFactor(group.map(t=>t.netR1_5x)),
          pf_2x:profitFactor(group.map(t=>t.netR2x))
        });
        for (const symbol of SYMBOLS) {
          const sg=group.filter(t=>t.symbol===symbol);
          symbolSummary.push({
            symbol,timeframe:tf.name,category,split,...metrics(sg),
            expectancyR_1_5x:mean(sg.map(t=>t.netR1_5x)),
            expectancyR_2x:mean(sg.map(t=>t.netR2x))
          });
        }
      }
    }
  }
  return {summary,symbolSummary};
}

async function main() {
  const endMs=Date.now();
  const startMs=endMs-DAYS*24*60*60*1000;
  const splitMs=startMs+(endMs-startMs)*0.6;
  const tasks=SYMBOLS.flatMap(symbol=>TIMEFRAMES.map(timeframe=>({symbol,...timeframe})));
  console.log("[START] "+tasks.length+" symbol-timeframe tests, "+DAYS+" days, 60/40 chronological split.");
  const results=await poolMap(tasks,CONCURRENCY,(task)=>runOne(task.symbol,task,startMs,endMs,splitMs));
  const trades=results.flatMap(r=>r.trades||[]);
  const aggregate=buildAggregates(trades,results);
  const coverage=results.map(r=>({
    symbol:r.symbol,timeframe:r.timeframe,status:r.status,candles:r.candles||0,
    start:r.start||null,end:r.end||null,rawEvents:r.rawEvents||0,
    eventsByType:r.eventsByType||{},tradeRows:(r.trades||[]).length,
    error:r.error||null,gaps:r.coverage?.gaps??null,segments:r.coverage?.segments??null
  }));
  const report={
    generatedAt:new Date().toISOString(),exchange:"XT USDT-M perpetual futures public OHLCV",
    lookbackDays:DAYS,symbolCount:SYMBOLS.length,timeframes:TIMEFRAMES.map(x=>x.name),
    split:{train:"first 60% by time",oos:"last 40% by time",boundary:toIso(splitMs)},
    indicator:{
      name:"Support and Resistance Signals MTF [LuxAlgo]",
      implementation:"Third-party TypeScript port of the published TradingView script; not an official LuxAlgo library.",
      inputs:{srTF:"Chart",srLN:15,srMR:2,srHST:true,mnSH:true,mnMR:1.3,srFBO:true},
      signalGroups:["breakout","retest","test","rejection","all"],
      combinedPriority:"breakout > retest > test > rejection; one signal per candle in combined group"
    },
    execution:{
      entry:"next executable candle open after signal is knowable; intrabar/once-per-bar alerts enter on that bar open, close-confirmed test alerts enter next bar open",
      stop:"1.0 x ATR(17) from entry",
      target:"1.5R",
      maxHold:"24 hours; trades without a full continuous holding window before split/data boundary are skipped",
      ambiguousCandle:"stop loss is assumed first if stop and target are both inside the same OHLC candle",
      feeAssumptionPerSidePct:0.05,
      slippageAssumptionPerSidePct:0.02,
      costsStressMultipliers:COST_MULTIPLIERS,
      funding:"historical funding payments excluded from this first pass",
      leverage:"no leverage applied to R-normalized results",
      note:"Fee/slippage are fixed research assumptions, not verified account-specific XT fees."
    },
    coverage:coverage,
    summary:aggregate.summary,
    perSymbol:aggregate.symbolSummary,
    totals:{
      symbolTimeframePairs:results.length,
      successfulPairs:results.filter(r=>r.status==="ok").length,
      failedPairs:results.filter(r=>r.status!=="ok").length,
      trades:trades.length,
      oosAllTrades:trades.filter(t=>t.split==="OOS"&&t.category==="all").length
    }
  };
  fs.writeFileSync("luxalgo_sr_futures_summary.json",JSON.stringify(report,null,2));
  const md=[];
  md.push("# LuxAlgo Support & Resistance Signals MTF — Futures Backtest");
  md.push("");
  md.push("- Generated: "+report.generatedAt);
  md.push("- Window: "+DAYS+" days; "+SYMBOLS.length+" symbols; "+TIMEFRAMES.map(x=>x.name).join(", "));
  md.push("- Coverage: "+report.totals.successfulPairs+"/"+report.totals.symbolTimeframePairs+" symbol-timeframe pairs successful");
  md.push("- Train/OOS boundary: "+report.split.boundary+" (UTC)");
  md.push("- Model: stop 1 ATR(17), target 1.5R, 24h max hold, stop-first same-candle resolution");
  md.push("- Costs: 0.05% fee per side + 0.02% slippage per side; 1.5x and 2x stress; funding excluded");
  md.push("");
  md.push("| TF | Signal group | Split | Trades | WR | Net Exp (R) | PF | Total (R) | Max DD (R) | Exp 1.5x | Exp 2x |");
  md.push("|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|");
  for (const r of aggregate.summary) {
    md.push("| "+r.timeframe+" | "+r.category+" | "+r.split+" | "+r.trades+" | "+
      (r.winRatePct===null?"—":r.winRatePct.toFixed(1)+"%")+" | "+
      (r.expectancyR===null?"—":r.expectancyR.toFixed(3))+" | "+
      (r.profitFactor===null?"—":r.profitFactor.toFixed(3))+" | "+r.totalR.toFixed(2)+" | "+
      r.maxDrawdownR.toFixed(2)+" | "+
      (r.expectancyR_1_5x===null?"—":r.expectancyR_1_5x.toFixed(3))+" | "+
      (r.expectancyR_2x===null?"—":r.expectancyR_2x.toFixed(3))+" |");
  }
  md.push("");
  md.push("## OOS per-timeframe comparison (combined signal group)");
  md.push("");
  md.push("| TF | Trades | WR | Expectancy (R) | PF | Total R | Positive symbols | Symbols with >=30 trades |");
  md.push("|---|---:|---:|---:|---:|---:|---:|---:|");
  for (const tf of TIMEFRAMES) {
    const r=aggregate.summary.find(x=>x.timeframe===tf.name&&x.category==="all"&&x.split==="OOS");
    const symbols=aggregate.symbolSummary.filter(x=>x.timeframe===tf.name&&x.category==="all"&&x.split==="OOS");
    md.push("| "+tf.name+" | "+r.trades+" | "+(r.winRatePct===null?"—":r.winRatePct.toFixed(1)+"%")+" | "+
      (r.expectancyR===null?"—":r.expectancyR.toFixed(3))+" | "+(r.profitFactor===null?"—":r.profitFactor.toFixed(3))+" | "+
      r.totalR.toFixed(2)+" | "+symbols.filter(x=>x.trades>0&&x.expectancyR>0).length+"/29 | "+
      symbols.filter(x=>x.trades>=30).length+"/29 |");
  }
  md.push("");
  md.push("## Methodology limitations");
  md.push("");
  md.push("- This is a mechanical strategy layer built around indicator alerts; the indicator itself does not define entries, stops or targets.");
  md.push("- The implementation is a third-party port, not the official TradingView Pine runtime; parity against TradingView has not yet been independently proven.");
  md.push("- Signals are separated into Breakout, Retest, Test and Rejection. The combined bucket chooses one signal per candle using a fixed priority to limit duplicate entries.");
  md.push("- Funding payments and liquidation/margin mechanics are not modeled. Results are R-normalized, not leveraged account returns.");
  md.push("- OHLC does not reveal the true intrabar path. Same-candle stop/target ambiguity is resolved conservatively in favor of the stop.");
  md.push("- OOS results with fewer than 30 trades are preliminary only; a positive OOS result alone is not evidence of durable performance.");
  md.push("");
  md.push("## Data coverage issues");
  md.push("");
  for (const r of coverage.filter(x=>x.status!=="ok")) md.push("- "+r.symbol+" "+r.timeframe+": "+r.status+"; candles="+r.candles+(r.error?"; "+r.error:""));
  fs.writeFileSync("luxalgo_sr_futures_summary.md",md.join("\n")+"\n");
  const summaryColumns=["timeframe","category","split","trades","winRatePct","expectancyR","profitFactor","totalR","maxDrawdownR","expectancyR_1_5x","expectancyR_2x","pf_1_5x","pf_2x"];
  fs.writeFileSync("luxalgo_sr_futures_metrics.csv",rowsToCsv(aggregate.summary,summaryColumns));
  const symbolColumns=["symbol","timeframe","category","split","trades","winRatePct","expectancyR","profitFactor","totalR","maxDrawdownR","expectancyR_1_5x","expectancyR_2x"];
  fs.writeFileSync("luxalgo_sr_futures_symbol_metrics.csv",rowsToCsv(aggregate.symbolSummary,symbolColumns));
  const tradeColumns=["symbol","timeframe","category","signalType","split","side","signalTime","entryTime","exitTime","signalFreq","entry","stop","target","exit","exitReason","holdBars","grossR","netR1x","netR1_5x","netR2x"];
  fs.writeFileSync("luxalgo_sr_futures_trades.csv",rowsToCsv(trades,tradeColumns));
  console.log("[SUMMARY] "+JSON.stringify(report.totals));
  for (const tf of TIMEFRAMES) {
    const r=aggregate.summary.find(x=>x.timeframe===tf.name&&x.category==="all"&&x.split==="OOS");
    console.log("[OOS] "+tf.name+" n="+r.trades+" expR="+r.expectancyR+" PF="+r.profitFactor+" totalR="+r.totalR);
  }
  if (report.totals.successfulPairs<100) process.exitCode=1;
}
main().catch((error)=>{console.error("[FATAL]",error);process.exitCode=1;});
