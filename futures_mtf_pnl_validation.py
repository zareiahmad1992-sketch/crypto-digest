#!/usr/bin/env python3
"""Execution-cost sensitivity for corrected event-time futures breakouts; research only."""
import json
import os
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import requests
import support_resistance_backtest as market_data

INPUT = "futures_mtf_corrected_breakout_validation.json"
OUTPUT_JSON = "futures_mtf_pnl_validation.json"
OUTPUT_MD = "futures_mtf_pnl_validation.md"
API = "https://fapi.xt.com"
FEE_BPS = [float(x) for x in os.getenv("PNL_FEE_BPS", "2,5,10").split(",")]
SLIPPAGE_BPS = [float(x) for x in os.getenv("PNL_SLIPPAGE_BPS", "1,2,5").split(",")]
LOOKBACK_DAYS = 90


def _timestamp_ms(value):
    value = int(value)
    return value * 1000 if value < 10**11 else value


def fetch_funding_history(symbol, start_ms, end_ms):
    """Page backward through XT funding records and expose pagination diagnostics."""
    records, cursor, complete = [], None, False
    pages, last_has_prev, stalled = 0, None, False
    seen_cursors = set()
    for _ in range(30):
        params = {"symbol": symbol, "direction": "PREV", "limit": 100}
        if cursor is not None:
            params["id"] = cursor
        response = requests.get(
            API + "/future/market/v1/public/q/funding-rate-record",
            params=params, timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("returnCode") != 0:
            raise RuntimeError("invalid funding response")
        result = payload.get("result") or {}
        items = result.get("items") or []
        pages += 1
        last_has_prev = bool(result.get("hasPrev"))
        if not items:
            break
        records.extend(items)
        parsed = [(_timestamp_ms(x["createdTime"]), int(x["id"])) for x in items]
        oldest_time, oldest_id = min(parsed)
        if oldest_time <= start_ms:
            complete = True
            break
        if not last_has_prev:
            break
        next_cursor = oldest_id
        if next_cursor == cursor or next_cursor in seen_cursors:
            stalled = True
            break
        seen_cursors.add(next_cursor)
        cursor = next_cursor
        time.sleep(0.03)
    cleaned = {}
    for item in records:
        try:
            ts = _timestamp_ms(item["createdTime"])
            rate = float(item["fundingRate"])
            if start_ms <= ts <= end_ms:
                cleaned[ts] = {"time": ts, "rate": rate}
        except (KeyError, TypeError, ValueError):
            continue
    ordered = [cleaned[k] for k in sorted(cleaned)]
    coverage_start = ordered[0]["time"] if ordered else None
    coverage_end = ordered[-1]["time"] if ordered else None
    complete = bool(complete and coverage_start is not None and coverage_start <= start_ms)
    diagnostics = {
        "pages": pages, "last_has_prev": last_has_prev, "pagination_stalled": stalled,
        "first_id": min((int(x["id"]) for x in records), default=None),
        "last_id": max((int(x["id"]) for x in records), default=None),
    }
    return ordered, complete, diagnostics

def _simulate_trade(event, rows, funding, fee_bps, slippage_bps,
                    target_atr=0.5, stop_atr=0.5, horizon_bars=4):
    """Next-open execution with contiguous bars and independently configurable exits."""
    confirmation = int(event["confirmation_time"])
    index_by_close = {int(row["time"]) + 900_000: i for i, row in enumerate(rows)}
    idx = index_by_close.get(confirmation)
    if idx is None or idx + 1 + horizon_bars > len(rows):
        return None
    entry_bar = rows[idx + 1]
    entry_time = int(entry_bar["time"])
    if entry_time != confirmation:
        return None
    window = rows[idx + 1:idx + 1 + horizon_bars]
    if any(int(window[i]["time"]) - int(window[i - 1]["time"]) != 900_000
           for i in range(1, len(window))):
        return None

    side = event["side"]
    slip = slippage_bps / 10_000.0
    fee = fee_bps / 10_000.0
    raw_entry = float(entry_bar["open"])
    entry = raw_entry * (1 + slip if side == "LONG" else 1 - slip)
    atr = float(event["atr_at_confirmation"])
    target_distance = target_atr * atr
    stop_distance = stop_atr * atr
    target = entry + target_distance if side == "LONG" else entry - target_distance
    stop = entry - stop_distance if side == "LONG" else entry + stop_distance
    exit_price, outcome, exit_bar = None, "TIME_EXIT", None
    for bar in window:
        high, low = float(bar["high"]), float(bar["low"])
        if side == "LONG":
            target_hit, stop_hit = high >= target, low <= stop
        else:
            target_hit, stop_hit = low <= target, high >= stop
        if target_hit and stop_hit:
            outcome, exit_price, exit_bar = "AMBIGUOUS", stop, bar
            break
        if target_hit or stop_hit:
            outcome = "TARGET" if target_hit else "STOP"
            exit_price = target if target_hit else stop
            exit_bar = bar
            break
    if exit_price is None:
        exit_bar = window[-1]
        exit_price = float(exit_bar["close"])

    exit_time = int(exit_bar["time"]) + 900_000
    exit_fill = exit_price * (1 - slip if side == "LONG" else 1 + slip)
    direction = 1.0 if side == "LONG" else -1.0
    gross = direction * (exit_fill - entry)
    fees = (abs(entry) + abs(exit_fill)) * fee

    # XT funding settles every 8h at 00:00, 08:00 and 16:00 UTC.
    # Exclude settlement exactly at entry/exit timestamps: OHLC cannot establish
    # whether the position existed on the correct side of that instant.
    funding_by_time = {int(item["time"]): float(item["rate"]) for item in funding}
    close_by_time = {int(row["time"]) + 900_000: float(row["close"]) for row in rows}
    funding_cost, funding_events = 0.0, 0
    funding_complete = True
    interval_ms = 8 * 60 * 60 * 1000
    settlement = (entry_time // interval_ms + 1) * interval_ms
    while settlement < exit_time:
        rate = funding_by_time.get(settlement)
        mark = close_by_time.get(settlement)
        if rate is None or mark is None:
            funding_complete = False
        else:
            funding_cost += mark * rate * direction
            funding_events += 1
        settlement += interval_ms

    net = gross - fees - funding_cost
    risk = stop_distance
    return {
        "symbol": event["symbol"], "side": side, "outcome": outcome,
        "entry_time": entry_time, "exit_time": exit_time,
        "entry_fill": entry, "exit_fill": exit_fill,
        "gross_pnl_per_unit": gross, "fees_per_unit": fees,
        "funding_cost_per_unit": funding_cost, "net_pnl_per_unit": net,
        "gross_r": gross / risk if risk else None, "net_r": net / risk if risk else None,
        "risk_per_unit": risk, "target_atr": target_atr, "stop_atr": stop_atr,
        "horizon_bars": horizon_bars,
        "funding_events": funding_events, "funding_complete": funding_complete,
        "fee_bps_per_side": fee_bps, "slippage_bps_per_side": slippage_bps,
    }

def _aggregate(trades):
    if not trades:
        return {"trades": 0, "net_r_total": 0.0, "net_r_avg": None}
    valid = [x for x in trades if x["net_r"] is not None]
    risk = [x for x in valid if x.get("risk_per_unit")]
    return {
        "trades": len(trades),
        "targets": sum(x["outcome"] == "TARGET" for x in trades),
        "stops": sum(x["outcome"] == "STOP" for x in trades),
        "ambiguous_stop_assumed": sum(x["outcome"] == "AMBIGUOUS" for x in trades),
        "time_exits": sum(x["outcome"] == "TIME_EXIT" for x in trades),
        "gross_r_total": round(sum(x["gross_r"] for x in valid), 4),
        "gross_r_avg": round(sum(x["gross_r"] for x in valid) / len(valid), 5) if valid else None,
        "net_r_total": round(sum(x["net_r"] for x in valid), 4),
        "net_r_avg": round(sum(x["net_r"] for x in valid) / len(valid), 5) if valid else None,
        "positive_net_trades_pct": round(100 * sum(x["net_r"] > 0 for x in valid) / len(valid), 2) if valid else None,
        "mean_fee_r": round(sum(x["fees_per_unit"] / x["risk_per_unit"] for x in risk) / len(risk), 5) if risk else None,
        "mean_funding_r": round(sum(x["funding_cost_per_unit"] / x["risk_per_unit"] for x in risk) / len(risk), 5) if risk else None,
        "funding_complete_trades": sum(x["funding_complete"] for x in trades),
        "funding_complete_pct": round(100 * sum(x["funding_complete"] for x in trades) / len(trades), 2),
        "funding_events": sum(x["funding_events"] for x in trades),
    }


def main():
    with open(INPUT, encoding="utf-8") as handle:
        report = json.load(handle)
    events = report.get("events", [])
    periods = ("development_60d", "out_of_sample_30d")
    symbols = sorted({x["symbol"] for x in events})
    end_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    start_ms = end_ms - LOOKBACK_DAYS * 86_400_000
    rows_by_symbol, funding_by_symbol, data_errors = {}, {}, []

    def load_symbol(symbol):
        candles = market_data.fetch_15m(symbol, start_ms, end_ms)
        rates, complete = fetch_funding_history(symbol, start_ms, end_ms)
        return symbol, candles, rates, complete

    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {pool.submit(load_symbol, symbol): symbol for symbol in symbols}
        for future in as_completed(jobs):
            symbol = jobs[future]
            try:
                symbol, candles, rates, complete = future.result()
                rows_by_symbol[symbol] = candles
                funding_by_symbol[symbol] = (rates, complete)
            except Exception as exc:
                data_errors.append({"symbol": symbol, "error": type(exc).__name__})

    funding_coverage = {}
    for symbol, (rates, complete) in funding_by_symbol.items():
        funding_coverage[symbol] = {
            "records": len(rates), "complete_90d": complete,
            "first_record_ms": rates[0]["time"] if rates else None,
            "last_record_ms": rates[-1]["time"] if rates else None,
        }

    scenarios, baseline_trades = {}, []
    for fee in FEE_BPS:
        for slip in SLIPPAGE_BPS:
            key = f"fee_{fee:g}bps_slippage_{slip:g}bps_each_side"
            trades = []
            for event in events:
                symbol = event["symbol"]
                if symbol not in rows_by_symbol or symbol not in funding_by_symbol:
                    continue
                rates, complete = funding_by_symbol[symbol]
                trade = _simulate_trade(event, rows_by_symbol[symbol], rates, fee, slip)
                if trade:
                    trade["period"] = event.get("period", "unknown")
                    trade["funding_complete"] = complete
                    trades.append(trade)

            by_period = {}
            for period in periods:
                selected = [x for x in trades if x["period"] == period]
                by_symbol, by_side, by_symbol_side = {}, {}, {}
                for symbol in symbols:
                    by_symbol[symbol] = _aggregate([x for x in selected if x["symbol"] == symbol])
                    for side in ("LONG", "SHORT"):
                        by_symbol_side[f"{symbol}:{side}"] = _aggregate([
                            x for x in selected if x["symbol"] == symbol and x["side"] == side
                        ])
                for side in ("LONG", "SHORT"):
                    by_side[side] = _aggregate([x for x in selected if x["side"] == side])
                by_period[period] = {
                    "aggregate": _aggregate(selected), "by_symbol": by_symbol,
                    "by_side": by_side, "by_symbol_side": by_symbol_side,
                }
            scenarios[key] = {
                "assumptions": {"fee_bps_per_side": fee, "slippage_bps_per_side": slip},
                "by_period": by_period,
            }
            if fee == FEE_BPS[0] and slip == SLIPPAGE_BPS[0]:
                baseline_trades = trades

    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_validation_events": len(events),
        "source_events_by_period": {
            period: sum(x.get("period") == period for x in events) for period in periods
        },
        "symbols_with_candles": len(rows_by_symbol),
        "symbols_with_funding": len(funding_by_symbol),
        "funding_coverage_by_symbol": funding_coverage,
        "data_errors": data_errors,
        "execution_model": {
            "sample_separation": "development_60d and out_of_sample_30d are reported separately; no combined metric is presented as OOS",
            "entry": "next 15m candle open after the second confirmation close, with adverse entry slippage",
            "barriers": "symmetric +/-0.5 ATR from actual slipped entry fill",
            "exit": "first target/stop touch within four completed 15m candles beginning with the entry candle; if both touch in one OHLC candle, pessimistically assume stop; otherwise close after four bars",
            "fees": "scenario assumptions, charged on entry and exit notional; not asserted to be user's actual XT fee tier",
            "slippage": "scenario assumptions, adverse on both entry and exit",
            "funding": "historical XT funding-rate records; charged only when a funding timestamp falls while position is open; positive rates debit longs and credit shorts; incomplete 90d coverage is explicitly flagged",
            "limitations": "OHLC execution approximation; no order-book impact, partial fills, liquidation, leverage or position sizing; per-unit R, not account equity return; funding history may be incomplete",
        },
        "scenarios": scenarios,
        "baseline_trades": baseline_trades,
    }
    with open(OUTPUT_JSON, "w", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)

    lines = [
        "# Corrected breakout execution-cost sensitivity", "",
        f"- Source events: {len(events)}; development: {result['source_events_by_period']['development_60d']}; OOS: {result['source_events_by_period']['out_of_sample_30d']}",
        f"- Symbols with candles: {len(rows_by_symbol)}; symbols with funding data: {len(funding_by_symbol)}; symbols with complete 90d funding coverage: {sum(x['complete_90d'] for x in funding_coverage.values())}",
        "", "| Period | Fee/side | Slippage/side | Trades | Net R total | Avg net R | Positive net trades | Funding complete |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for key, item in scenarios.items():
        a = item["assumptions"]
        for period in periods:
            m = item["by_period"][period]["aggregate"]
            lines.append(
                f"| {period} | {a['fee_bps_per_side']:g} bps | {a['slippage_bps_per_side']:g} bps | "
                f"{m['trades']} | {m.get('net_r_total', 0)} | {m.get('net_r_avg')} | "
                f"{m.get('positive_net_trades_pct')}% | {m.get('funding_complete')} |"
            )
    lines += ["", "## Funding coverage by symbol", ""]
    for symbol, item in sorted(funding_coverage.items()):
        lines.append(f"- {symbol}: {item['records']} records; complete_90d={item['complete_90d']}; first={item['first_record_ms']}; last={item['last_record_ms']}")
    lines += ["", "## Methodology"] + [f"- {k}: {v}" for k, v in result["execution_model"].items()]
    with open(OUTPUT_MD, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    print(json.dumps({
        "source_events_by_period": result["source_events_by_period"],
        "scenarios": {k: {p: v["aggregate"] for p, v in item["by_period"].items()}
                      for k, item in scenarios.items()},
        "funding_coverage": funding_coverage, "errors": data_errors,
    }, indent=2))
    if not scenarios or max(
        item["by_period"]["out_of_sample_30d"]["aggregate"]["trades"]
        for item in scenarios.values()
    ) < 100:
        raise SystemExit("Insufficient OOS execution-PnL coverage")


if __name__ == "__main__":
    main()
