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
                    target_atr=0.5, stop_atr=0.5, horizon_bars=4, cache=None):
    """Next-open execution with contiguous bars and independently configurable exits."""
    confirmation = int(event["confirmation_time"])
    if cache is None:
        cache = {
            "index_by_close": {int(row["time"]) + 900_000: i for i, row in enumerate(rows)},
            "funding_by_time": {int(item["time"]): float(item["rate"]) for item in funding},
            "close_by_time": {int(row["time"]) + 900_000: float(row["close"]) for row in rows},
        }
    idx = cache["index_by_close"].get(confirmation)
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
    funding_by_time = cache["funding_by_time"]
    close_by_time = cache["close_by_time"]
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


def _context_groups(trades, field):
    groups = defaultdict(list)
    for trade in trades:
        groups[str(trade.get(field) or "UNKNOWN")].append(trade)
    return {key: _aggregate(value) for key, value in sorted(groups.items())}


def main():
    with open(INPUT, encoding="utf-8") as handle:
        report = json.load(handle)
    events = report.get("events", [])
    periods = ("development_60d", "out_of_sample_30d")
    symbols = sorted({x["symbol"] for x in events})
    generated = datetime.fromisoformat(report["generated_at"].replace("Z", "+00:00"))
    end_ms = int(generated.timestamp() * 1000)
    start_ms = end_ms - LOOKBACK_DAYS * 86_400_000
    boundary_ms = start_ms + 60 * 86_400_000
    rows_by_symbol, funding_by_symbol, funding_diag, execution_cache, data_errors = {}, {}, {}, {}, []

    def load_symbol(symbol):
        candles = market_data.fetch_15m(symbol, start_ms, end_ms)
        rates, complete, diagnostics = fetch_funding_history(symbol, start_ms, end_ms)
        return symbol, candles, rates, complete, diagnostics

    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {pool.submit(load_symbol, symbol): symbol for symbol in symbols}
        for future in as_completed(jobs):
            symbol = jobs[future]
            try:
                symbol, candles, rates, complete, diagnostics = future.result()
                rows_by_symbol[symbol] = candles
                funding_by_symbol[symbol] = (rates, complete)
                funding_diag[symbol] = diagnostics
                execution_cache[symbol] = {
                    "index_by_close": {int(row["time"]) + 900_000: i for i, row in enumerate(candles)},
                    "funding_by_time": {int(item["time"]): float(item["rate"]) for item in rates},
                    "close_by_time": {int(row["time"]) + 900_000: float(row["close"]) for row in candles},
                }
            except Exception as exc:
                data_errors.append({"symbol": symbol, "error": type(exc).__name__})

    funding_coverage = {}
    for symbol, (rates, complete) in funding_by_symbol.items():
        funding_coverage[symbol] = {
            "records": len(rates), "complete_90d": complete,
            "first_record_ms": rates[0]["time"] if rates else None,
            "last_record_ms": rates[-1]["time"] if rates else None,
            **funding_diag.get(symbol, {}),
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
                rates, complete_90d = funding_by_symbol[symbol]
                trade = _simulate_trade(event, rows_by_symbol[symbol], rates, fee, slip, cache=execution_cache[symbol])
                if trade:
                    trade["period"] = event.get("period", "unknown")
                    trade["funding_source_complete_90d"] = complete_90d
                    for field in ("retest_status", "regime_4h", "regime_1h",
                                  "side_alignment_4h", "side_alignment_1h",
                                  "direction_alignment", "volume_ratio_20",
                                  "atr_pct_at_confirmation", "confirmation_range_atr",
                                  "confirmation_body_ratio", "directional_close_location",
                                  "breakout_extension_atr", "confirmation_momentum_atr"):
                        trade[field] = event.get(field)
                    ratio = trade.get("volume_ratio_20")
                    trade["volume_confirmation"] = (
                        "AT_LEAST_1.2X" if ratio is not None and ratio >= 1.2
                        else "BELOW_1.2X" if ratio is not None else "UNKNOWN"
                    )
                    body_ratio = trade.get("confirmation_body_ratio")
                    close_location = trade.get("directional_close_location")
                    extension = trade.get("breakout_extension_atr")
                    trade["body_quality"] = (
                        "BODY_GE_0.6" if body_ratio is not None and body_ratio >= 0.6
                        else "BODY_LT_0.6" if body_ratio is not None else "UNKNOWN"
                    )
                    trade["close_location_quality"] = (
                        "CLOSE_IN_TOP_BOTTOM_QUARTILE" if close_location is not None and close_location >= 0.75
                        else "CLOSE_NOT_IN_DIRECTIONAL_QUARTILE" if close_location is not None else "UNKNOWN"
                    )
                    trade["breakout_extension_bucket"] = (
                        "EXTENSION_GE_0.5_ATR" if extension is not None and extension >= 0.5
                        else "EXTENSION_0.25_TO_0.5_ATR" if extension is not None and extension >= 0.25
                        else "EXTENSION_LT_0.25_ATR" if extension is not None else "UNKNOWN"
                    )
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
                    "context_breakdown": {
                        "side_alignment_4h": _context_groups(selected, "side_alignment_4h"),
                        "side_alignment_1h": _context_groups(selected, "side_alignment_1h"),
                        "retest_status": _context_groups(selected, "retest_status"),
                        "volume_confirmation": _context_groups(selected, "volume_confirmation"),
                        "body_quality": _context_groups(selected, "body_quality"),
                        "close_location_quality": _context_groups(selected, "close_location_quality"),
                        "breakout_extension_bucket": _context_groups(selected, "breakout_extension_bucket"),
                    },
                }
            scenarios[key] = {
                "assumptions": {"fee_bps_per_side": fee, "slippage_bps_per_side": slip},
                "by_period": by_period,
            }
            if fee == FEE_BPS[0] and slip == SLIPPAGE_BPS[0]:
                baseline_trades = trades

    # Exit-only sensitivity: same confirmed events and next-open entry, fixed 0.5 ATR stop.
    # Vary target distance and holding horizon; prevent overlapping positions per symbol.
    exit_policy_sensitivity = {}
    base_fee, base_slip = FEE_BPS[0], SLIPPAGE_BPS[0]
    for target_atr in (0.5, 0.75, 1.0, 1.5):
        for horizon in (4, 8, 12):
            policy_key = f"target_{target_atr:g}atr_stop_0.5atr_horizon_{horizon}bars"
            policy_trades, overlap_skipped, boundary_purged = [], 0, 0
            last_exit = {}
            ordered_events = sorted(
                events, key=lambda x: (x.get("period", ""), x["symbol"], int(x["confirmation_time"]))
            )
            for event in ordered_events:
                period = event.get("period", "unknown")
                symbol = event["symbol"]
                confirmation = int(event["confirmation_time"])
                if period == "development_60d" and confirmation + horizon * 900_000 >= boundary_ms:
                    boundary_purged += 1
                    continue
                if symbol not in rows_by_symbol or symbol not in funding_by_symbol:
                    continue
                rates, complete_90d = funding_by_symbol[symbol]
                trade = _simulate_trade(
                    event, rows_by_symbol[symbol], rates, base_fee, base_slip,
                    target_atr=target_atr, stop_atr=0.5, horizon_bars=horizon,
                    cache=execution_cache[symbol],
                )
                if not trade:
                    continue
                trade["period"] = period
                trade["funding_source_complete_90d"] = complete_90d
                overlap_key = (period, symbol)
                if trade["entry_time"] <= last_exit.get(overlap_key, -1):
                    overlap_skipped += 1
                    continue
                last_exit[overlap_key] = trade["exit_time"]
                policy_trades.append(trade)

            by_period = {}
            for period in periods:
                selected = [x for x in policy_trades if x["period"] == period]
                by_period[period] = {
                    "aggregate": _aggregate(selected),
                    "by_side": {
                        side: _aggregate([x for x in selected if x["side"] == side])
                        for side in ("LONG", "SHORT")
                    },
                }
            exit_policy_sensitivity[policy_key] = {
                "assumptions": {
                    "target_atr": target_atr, "stop_atr": 0.5, "horizon_bars": horizon,
                    "fee_bps_per_side": base_fee, "slippage_bps_per_side": base_slip,
                    "overlap_policy": "one open position per symbol within each sample period",
                    "development_boundary_purge": True,
                },
                "overlap_skipped": overlap_skipped,
                "boundary_purged": boundary_purged,
                "by_period": by_period,
            }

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
            "sample_separation": "development_60d and out_of_sample_30d reported separately",
            "entry": "next 15m candle open after the second confirmation close; entry candle included in horizon",
            "base_barriers": "symmetric +/-0.5 ATR from actual slipped entry fill",
            "exit_policy_grid": "same events and entries; fixed 0.5 ATR stop; target 0.5/0.75/1.0/1.5 ATR; horizon 4/8/12 bars",
            "overlap": "exit-policy variants permit only one open position per symbol within each period",
            "boundary": "development events whose selected horizon reaches the OOS boundary are purged",
            "same_bar": "if target and stop are both touched in one OHLC candle, pessimistically assume stop",
            "funding": "XT 8h settlement timestamps only when strictly inside the position holding interval; funding completeness is checked per trade, not inferred from 90d symbol coverage",
            "fees": "scenario assumptions charged on entry and exit notional; not asserted to be user's actual XT fee tier",
            "slippage": "scenario assumptions, adverse on both entry and exit",
            "limitations": "OHLC intrabar ordering is unknown; settlement exactly at entry/exit is excluded; no order-book impact, partial fills, liquidation, leverage or position sizing; per-unit R, not account equity return",
        },
        "scenarios": scenarios,
        "exit_policy_sensitivity": exit_policy_sensitivity,
        "baseline_trades": baseline_trades,
    }
    with open(OUTPUT_JSON, "w", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)

    lines = [
        "# Corrected breakout execution-cost and exit-policy sensitivity", "",
        f"- Source events: {len(events)}; development: {result['source_events_by_period']['development_60d']}; OOS: {result['source_events_by_period']['out_of_sample_30d']}",
        f"- Symbols with candles: {len(rows_by_symbol)}; symbols with funding data: {len(funding_by_symbol)}; symbols with complete 90d funding coverage: {sum(x['complete_90d'] for x in funding_coverage.values())}",
        "", "## Execution-cost sensitivity",
        "", "| Period | Fee/side | Slippage/side | Trades | Gross avg R | Net avg R | Positive net trades | Funding complete trades |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for key, item in scenarios.items():
        a = item["assumptions"]
        for period in periods:
            m = item["by_period"][period]["aggregate"]
            lines.append(
                f"| {period} | {a['fee_bps_per_side']:g} bps | {a['slippage_bps_per_side']:g} bps | "
                f"{m['trades']} | {m.get('gross_r_avg')} | {m.get('net_r_avg')} | "
                f"{m.get('positive_net_trades_pct')}% | {m.get('funding_complete_trades')} |"
            )
    lines += [
        "", "## Baseline context breakdown",
        "", "| Period | Context | Group | Trades | Gross avg R | Net avg R | Positive net trades |",
        "|---|---|---|---:|---:|---:|---:|",
    ]
    base_key = f"fee_{FEE_BPS[0]:g}bps_slippage_{SLIPPAGE_BPS[0]:g}bps_each_side"
    for period in periods:
        context = scenarios[base_key]["by_period"][period]["context_breakdown"]
        for field, groups in context.items():
            for group, metrics in groups.items():
                lines.append(
                    f"| {period} | {field} | {group} | {metrics['trades']} | "
                    f"{metrics.get('gross_r_avg')} | {metrics.get('net_r_avg')} | "
                    f"{metrics.get('positive_net_trades_pct')}% |"
                )
    lines += [
        "", "## Exit-policy sensitivity (same entries; fixed 0.5 ATR stop)",
        "", "| Period | Target ATR | Horizon bars | Trades | Targets | Stops | Ambiguous | Time exits | Gross avg R | Net avg R | Funding complete |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for key, item in exit_policy_sensitivity.items():
        a = item["assumptions"]
        for period in periods:
            m = item["by_period"][period]["aggregate"]
            lines.append(
                f"| {period} | {a['target_atr']:g} | {a['horizon_bars']} | {m['trades']} | "
                f"{m.get('targets', 0)} | {m.get('stops', 0)} | {m.get('ambiguous_stop_assumed', 0)} | "
                f"{m.get('time_exits', 0)} | {m.get('gross_r_avg')} | {m.get('net_r_avg')} | "
                f"{m.get('funding_complete_pct')}% |"
            )
    lines += ["", "## Funding coverage by symbol", ""]
    for symbol, item in sorted(funding_coverage.items()):
        lines.append(
            f"- {symbol}: {item['records']} records; pages={item.get('pages')}; "
            f"hasPrev={item.get('last_has_prev')}; stalled={item.get('pagination_stalled')}; "
            f"complete_90d={item['complete_90d']}; first={item['first_record_ms']}; last={item['last_record_ms']}"
        )
    lines += ["", "## Methodology"] + [f"- {k}: {v}" for k, v in result["execution_model"].items()]
    with open(OUTPUT_MD, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    print(json.dumps({
        "source_events_by_period": result["source_events_by_period"],
        "baseline": {k: v["by_period"]["out_of_sample_30d"]["aggregate"] for k, v in scenarios.items()},
        "exit_policy_sensitivity": {
            k: v["by_period"]["out_of_sample_30d"]["aggregate"]
            for k, v in exit_policy_sensitivity.items()
        },
        "funding_coverage": funding_coverage, "errors": data_errors,
    }, indent=2))
    if not scenarios or max(
        item["by_period"]["out_of_sample_30d"]["aggregate"]["trades"]
        for item in scenarios.values()
    ) < 100:
        raise SystemExit("Insufficient OOS execution-PnL coverage")


if __name__ == "__main__":
    main()
