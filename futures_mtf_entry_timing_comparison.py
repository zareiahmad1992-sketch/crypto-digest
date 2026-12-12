#!/usr/bin/env python3
"""Research-only comparison of breakout entry timing models; never used by live execution."""
import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import support_resistance_backtest as market_data
from futures_mtf_pnl_validation import (
    INPUT, LOOKBACK_DAYS, fetch_funding_history, _aggregate, _timestamp_ms,
)

OUTPUT_JSON = "futures_mtf_entry_timing_comparison.json"
OUTPUT_MD = "futures_mtf_entry_timing_comparison.md"
FEE_BPS = 2.0
SLIPPAGE_BPS = 1.0
HORIZON = 4
PULLBACK_WAIT = 6


def _trade(event, rows, funding, entry_index, entry_price, entry_time,
           outcome_start_index, limit_entry=False):
    """Simulate a filled entry; outcomes start only on fully subsequent bars."""
    side = event["side"]
    atr = float(event["atr_at_confirmation"])
    if atr <= 0 or outcome_start_index + HORIZON > len(rows):
        return None
    window = rows[outcome_start_index:outcome_start_index + HORIZON]
    if len(window) != HORIZON:
        return None
    if any(int(window[i]["time"]) - int(window[i-1]["time"]) != 900_000
           for i in range(1, len(window))):
        return None
    if outcome_start_index > 0 and int(window[0]["time"]) - int(rows[outcome_start_index-1]["time"]) != 900_000:
        return None

    slip = SLIPPAGE_BPS / 10_000
    fee = FEE_BPS / 10_000
    # A limit entry is conservatively charged the same adverse slippage as a market entry.
    entry = float(entry_price) * (1 + slip if side == "LONG" else 1 - slip)
    target = entry + 0.5 * atr if side == "LONG" else entry - 0.5 * atr
    stop = entry - 0.5 * atr if side == "LONG" else entry + 0.5 * atr
    exit_price, outcome, exit_bar = None, "TIME_EXIT", None
    for bar in window:
        high, low = float(bar["high"]), float(bar["low"])
        target_hit = high >= target if side == "LONG" else low <= target
        stop_hit = low <= stop if side == "LONG" else high >= stop
        if target_hit and stop_hit:
            outcome, exit_price, exit_bar = "AMBIGUOUS", stop, bar
            break
        if target_hit or stop_hit:
            outcome = "TARGET" if target_hit else "STOP"
            exit_price, exit_bar = (target if target_hit else stop), bar
            break
    if exit_price is None:
        exit_bar = window[-1]
        exit_price = float(exit_bar["close"])
    exit_time = int(exit_bar["time"]) + 900_000
    exit_fill = exit_price * (1 - slip if side == "LONG" else 1 + slip)
    direction = 1.0 if side == "LONG" else -1.0
    gross = direction * (exit_fill - entry)
    fees = (abs(entry) + abs(exit_fill)) * fee
    funding_map = {int(x["time"]): float(x["rate"]) for x in funding}
    close_map = {int(x["time"]) + 900_000: float(x["close"]) for x in rows}
    funding_cost, funding_events, funding_complete = 0.0, 0, True
    interval = 8 * 60 * 60 * 1000
    settlement = (int(entry_time) // interval + 1) * interval
    while settlement < exit_time:
        rate, mark = funding_map.get(settlement), close_map.get(settlement)
        if rate is None or mark is None:
            funding_complete = False
        else:
            funding_cost += mark * rate * direction
            funding_events += 1
        settlement += interval
    risk = 0.5 * atr
    return {
        "symbol": event["symbol"], "side": side, "period": event.get("period"),
        "outcome": outcome, "entry_time": int(entry_time), "exit_time": exit_time,
        "gross_r": gross / risk, "net_r": (gross - fees - funding_cost) / risk,
        "gross_pnl_per_unit": gross, "fees_per_unit": fees,
        "funding_cost_per_unit": funding_cost, "risk_per_unit": risk,
        "funding_complete": funding_complete, "funding_events": funding_events,
    }


def _summary(trades):
    result = _aggregate([
        {**t, "risk_per_unit": t["risk_per_unit"],
         "gross_pnl_per_unit": t["gross_pnl_per_unit"],
         "fees_per_unit": t["fees_per_unit"],
         "funding_cost_per_unit": t["funding_cost_per_unit"],
         "net_pnl_per_unit": t["net_r"] * t["risk_per_unit"],
         "funding_complete": t["funding_complete"]}
        for t in trades
    ]) if trades else _aggregate([])
    result["filled_trades"] = len(trades)
    result["positive_net_trades_pct"] = round(
        100 * sum(t["net_r"] > 0 for t in trades) / len(trades), 2
    ) if trades else None
    return result


def main():
    with open(INPUT, encoding="utf-8") as f:
        source = json.load(f)
    events = source.get("events", [])
    generated = datetime.fromisoformat(source["generated_at"].replace("Z", "+00:00"))
    end_ms = int(generated.timestamp() * 1000)
    start_ms = end_ms - LOOKBACK_DAYS * 86_400_000
    symbols = sorted({e["symbol"] for e in events})
    data, funding_by_symbol, errors = {}, {}, []

    def load(symbol):
        candles = market_data.fetch_15m(symbol, start_ms, end_ms)
        rates, complete, diag = fetch_funding_history(symbol, start_ms, end_ms)
        return symbol, candles, rates, complete

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(load, s): s for s in symbols}
        for future in as_completed(futures):
            symbol = futures[future]
            try:
                _, candles, rates, complete = future.result()
                data[symbol] = candles
                funding_by_symbol[symbol] = (rates, complete)
            except Exception as exc:
                errors.append({"symbol": symbol, "error": type(exc).__name__})

    variants = {
        "immediate_next_open": {"filled": [], "eligible": 0, "eligible_by_period": defaultdict(int), "no_fill": 0, "skipped_overlap": 0},
        "one_bar_delayed_open": {"filled": [], "eligible": 0, "eligible_by_period": defaultdict(int), "no_fill": 0, "skipped_overlap": 0},
        "six_bar_retest_limit": {"filled": [], "eligible": 0, "eligible_by_period": defaultdict(int), "no_fill": 0, "skipped_overlap": 0},
    }
    for name, state in variants.items():
        last_exit = {}
        for event in sorted(events, key=lambda e: (e.get("period", ""), e["symbol"], int(e["confirmation_time"]))):
            symbol = event["symbol"]
            rows = data.get(symbol)
            if not rows or symbol not in funding_by_symbol:
                continue
            idx_by_close = {int(r["time"]) + 900_000: i for i, r in enumerate(rows)}
            idx = idx_by_close.get(int(event["confirmation_time"]))
            if idx is None:
                continue
            rates, _ = funding_by_symbol[symbol]
            state["eligible"] += 1
            state["eligible_by_period"][event.get("period")] += 1
            trade = None
            if name == "immediate_next_open":
                entry_idx = idx + 1
                if entry_idx < len(rows):
                    trade = _trade(event, rows, rates, entry_idx, rows[entry_idx]["open"],
                                   rows[entry_idx]["time"], entry_idx)
            elif name == "one_bar_delayed_open":
                entry_idx = idx + 2
                if entry_idx < len(rows):
                    trade = _trade(event, rows, rates, entry_idx, rows[entry_idx]["open"],
                                   rows[entry_idx]["time"], entry_idx)
            else:
                # Limit at the frozen broken zone edge; the confirming candle is excluded.
                limit_price = float(event["zone_high"] if event["side"] == "LONG" else event["zone_low"])
                fill_idx = None
                for k in range(idx + 1, min(idx + 1 + PULLBACK_WAIT, len(rows))):
                    if float(rows[k]["low"]) <= limit_price <= float(rows[k]["high"]):
                        fill_idx = k
                        break
                if fill_idx is not None and fill_idx + 1 < len(rows):
                    # Exclude the fill candle because OHLC cannot establish whether
                    # the fill preceded target/stop touches within that candle.
                    trade = _trade(event, rows, rates, fill_idx, limit_price,
                                   rows[fill_idx]["time"], fill_idx + 1, limit_entry=True)
            if trade is None:
                state["no_fill"] += 1
                continue
            overlap_key = (event.get("period"), symbol)
            if trade["entry_time"] <= last_exit.get(overlap_key, -1):
                state["skipped_overlap"] += 1
                continue
            last_exit[overlap_key] = trade["exit_time"]
            state["filled"].append(trade)

    output = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_events": len(events), "symbols_with_candles": len(data),
        "data_errors": errors,
        "assumptions": {
            "fee_bps_per_side": FEE_BPS, "adverse_slippage_bps_per_side": SLIPPAGE_BPS,
            "target_stop": "symmetric 0.5 ATR from each actual slipped entry",
            "horizon": "four complete 15m candles after entry; pullback fill candle excluded",
            "ambiguous": "same-candle target and stop assumed stop",
            "immediate": "open of candle immediately after second confirmation close",
            "delayed": "open of second candle after confirmation close (one full 15m candle wait)",
            "pullback": "limit at frozen broken zone edge, searched over next six 15m candles; touched limit assumed filled; adverse slippage charged; fill candle excluded from outcome because OHLC intrabar order is unknown",
            "overlap": "one active position per symbol and period for each entry variant",
            "funding": "XT settlement rates used when available; missing settlements mark trade funding incomplete; mark uses previous candle close proxy",
            "limitations": "OHLC cannot establish queue priority, intrabar order, partial fills, market impact, liquidation or position sizing; not live execution or investment performance",
        },
        "variants": {},
    }
    for name, state in variants.items():
        trades = state["filled"]
        output["variants"][name] = {
            "eligible_events": state["eligible"], "filled_trades": len(trades),
            "fill_rate_pct": round(100 * len(trades) / state["eligible"], 2) if state["eligible"] else None,
            "no_fill_or_invalid": state["no_fill"], "overlap_skipped": state["skipped_overlap"],
            "by_period": {},
        }
        for period in ("development_60d", "out_of_sample_30d"):
            period_stats = _summary([t for t in trades if t["period"] == period])
            period_stats["eligible_events"] = state["eligible_by_period"].get(period, 0)
            period_stats["fill_rate_pct"] = (
                round(100 * period_stats["trades"] / period_stats["eligible_events"], 2)
                if period_stats["eligible_events"] else None
            )
            output["variants"][name]["by_period"][period] = period_stats
        }
    lines = [
        "# Breakout entry timing comparison (research only)", "",
        f"- Source events: {len(events)}; candle coverage: {len(data)}/{len(symbols)} symbols",
        f"- Assumed fee: {FEE_BPS:g} bps/side; adverse slippage: {SLIPPAGE_BPS:g} bps/side",
        "", "| Variant | Period | Eligible | Filled | Fill rate | Gross avg R | Net avg R | Positive net |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for name, value in output["variants"].items():
        for period, stats in value["by_period"].items():
            lines.append(
                f"| {name} | {period} | {stats['eligible_events']} | {stats['trades']} | "
                f"{stats['fill_rate_pct']}% | {stats.get('gross_r_avg')} | {stats.get('net_r_avg')} | "
                f"{stats.get('positive_net_trades_pct')}% |"
            )
    lines += ["", "## Methodology"] + [f"- {k}: {v}" for k, v in output["assumptions"].items()]
    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    with open(OUTPUT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(json.dumps(output["variants"], indent=2))
    if len(data) < 20:
        raise SystemExit("Insufficient candle coverage")


if __name__ == "__main__":
    main()
