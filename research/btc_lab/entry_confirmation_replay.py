"""Compare direct candidate entries with closed-15m-confirmed entries.

This is an isolated research replay. Signal inputs remain Last Price; confirmed
entry, stop/target execution and all fills use the separate Mark Price archive.
No exchange orders are sent.
"""
from __future__ import annotations

import argparse
import bisect
import json
from pathlib import Path

from research.btc_lab.btc_candidate_lab import _load_timeframe, add_features
from research.btc_lab.binance_mark_data import load_mark_price_csv, describe_mark_price_gaps
from research.btc_lab.entry_confirmation import authorize_mark_price_entry
from research.btc_lab.mark_price_execution_replay import (
    HOUR_MS, TARGET_R_MULTIPLES, _candidate_side, simulate_mark_trade,
)


def run_confirmation_comparison(last_price_dir, mark_price_dir, *,
                                fee_bps_per_side=5.0,
                                slippage_bps_per_side=2.0,
                                max_wait_bars=4):
    root, mark_root = Path(last_price_dir), Path(mark_price_dir)
    candles15 = _load_timeframe(root, "15m")
    candles1 = add_features(_load_timeframe(root, "1h"), "1h")
    candles4 = add_features(_load_timeframe(root, "4h"), "4h")
    mark = load_mark_price_csv(
        mark_root / "binance_btcusdt_mark_15m.csv", "15m", allow_gaps=True
    )
    mark_opens = [int(row["open_time_ms"]) for row in mark]
    closes15 = [int(row["close_time_ms"]) for row in candles15]
    closes1 = [int(row["close_time_ms"]) for row in candles1]
    closes4 = [int(row["close_time_ms"]) for row in candles4]
    gaps = describe_mark_price_gaps(mark, "15m")

    cutoff_index = int(len(candles15) * 0.80) - 1
    cutoff_time = int(candles15[cutoff_index]["close_time_ms"])
    opportunities = {}
    for horizon in (1, 4, 12):
        origins = []
        for i15 in range(0, cutoff_index + 1, horizon * 4):
            origin = int(candles15[i15]["close_time_ms"])
            if origin + horizon * HOUR_MS > cutoff_time:
                continue
            i1 = bisect.bisect_right(closes1, origin) - 1
            i4 = bisect.bisect_right(closes4, origin) - 1
            if i1 >= 60 and i4 >= 60:
                origins.append((i15, i1, i4, origin))
        split = int(len(origins) * 0.75)
        opportunities[horizon] = origins[split:]

    results = {}
    for horizon, validation in opportunities.items():
        by_candidate = {}
        for candidate in ("donchian20", "momentum_breakout", "ema4h_rsi65"):
            counts = {
                "setups": 0, "confirmed": 0, "waiting_at_cutoff": 0,
                "invalidated": 0, "expired": 0, "data_gap": 0,
                "missing_mark": 0, "blocked_risk_or_data": 0,
                "confirmation_after_cutoff": 0, "confirmation_horizon_overrun": 0,
            }
            confirmed_signals = []
            for setup_i, i1, i4, origin in validation:
                side = _candidate_side(candidate, candles1[i1], candles4[i4])
                if side is None:
                    continue
                counts["setups"] += 1
                # Bound Mark Price validation to the only possible entry window.
                # Passing the entire 3-year archive here would rescan ~105k rows
                # for every setup (quadratic runtime) without adding information.
                mark_start = bisect.bisect_left(mark_opens, origin + 1)
                mark_end = bisect.bisect_right(
                    mark_opens, origin + (max_wait_bars + 1) * 15 * 60_000
                )
                mark_window = mark[mark_start:mark_end]
                decision = authorize_mark_price_entry(
                    candles15[:cutoff_index + 1], mark_window,
                    setup_index=setup_i, side=side,
                    max_wait_bars=max_wait_bars,
                    history_1h=candles1[:bisect.bisect_right(closes1, origin)],
                    atr_1h=candles1[bisect.bisect_right(closes1, origin) - 1]["atr14"],
                )
                state = decision["status"]
                if state == "WAITING":
                    counts["waiting_at_cutoff"] += 1
                    continue
                if state == "INVALIDATED":
                    counts["invalidated"] += 1
                    continue
                if state == "EXPIRED":
                    counts["expired"] += 1
                    continue
                if state == "DATA_GAP":
                    counts["data_gap"] += 1
                    continue
                if state == "MISSING_ENTRY_MARK_PRICE":
                    counts["missing_mark"] += 1
                    continue
                if state != "ENTRY_READY":
                    counts["blocked_risk_or_data"] += 1
                    continue
                entry_time = int(decision["entry_open_time_ms"])
                if entry_time - 1 > cutoff_time:
                    counts["confirmation_after_cutoff"] += 1
                    continue
                if entry_time - 1 + horizon * HOUR_MS > cutoff_time:
                    counts["confirmation_horizon_overrun"] += 1
                    continue
                counts["confirmed"] += 1
                entry_idx = bisect.bisect_left(mark_opens, entry_time)
                confirmed_signals.append({
                    "origin_time": entry_time - 1,
                    "entry_index": entry_idx,
                    "plan": decision["risk_plan"],
                })

            target_results = {}
            for target_r in TARGET_R_MULTIPLES:
                trades = []
                for signal in confirmed_signals:
                    trades.append(simulate_mark_trade(
                        mark, entry_index=signal["entry_index"],
                        signal_close_time_ms=signal["origin_time"],
                        horizon_hours=horizon, plan=signal["plan"],
                        target_r=target_r, fee_bps_per_side=fee_bps_per_side,
                        slippage_bps_per_side=slippage_bps_per_side,
                        mark_opens=mark_opens,
                    ))
                closed = [t for t in trades if t["status"] == "CLOSED"]
                target_results[f"{int(target_r)}R"] = {
                    "trades_attempted": len(trades),
                    "trades_closed": len(closed),
                    "incomplete_or_blocked": len(trades) - len(closed),
                    "mean_gross_r": (
                        sum(t["gross_r"] for t in closed) / len(closed)
                        if closed else None
                    ),
                    "mean_net_r_assumed": (
                        sum(t["net_r_assumed"] for t in closed) / len(closed)
                        if closed else None
                    ),
                    "win_rate_net_assumed": (
                        sum(t["net_r_assumed"] > 0 for t in closed) / len(closed)
                        if closed else None
                    ),
                    "exit_reason_counts": {
                        reason: sum(t["exit_reason"] == reason for t in closed)
                        for reason in sorted({t["exit_reason"] for t in closed})
                    },
                }
            by_candidate[candidate] = {**counts, "targets": target_results}
        results[f"{horizon}h"] = {
            "validation_opportunities": len(validation),
            "candidate_results": by_candidate,
        }

    return {
        "symbol": "BTCUSDT",
        "signal_source": "binance_usdm_last_trade_ohlc",
        "confirmation_source": "closed_binance_usdm_last_trade_15m",
        "execution_source": "binance_usdm_mark_price_ohlc",
        "confirmation_rule": "bullish close above prior four-bar high for LONG; bearish close below prior four-bar low for SHORT",
        "max_wait_closed_15m_bars": max_wait_bars,
        "data_cutoff_ms": cutoff_time,
        "partition": "first 80 percent only; chronological 75/25 opportunity split; prior full-history inspection means not blind OOS",
        "mark_price_gap_windows": gaps,
        "cost_assumptions": {
            "fee_bps_per_side": fee_bps_per_side,
            "slippage_bps_per_side": slippage_bps_per_side,
            "funding_included": False,
        },
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--last-price-dir", default="data/btc_usdm_history")
    parser.add_argument("--mark-price-dir", default="data/btc_usdm_mark_price_history")
    parser.add_argument("--fee-bps-per-side", type=float, default=5.0)
    parser.add_argument("--slippage-bps-per-side", type=float, default=2.0)
    parser.add_argument("--max-wait-bars", type=int, default=4)
    parser.add_argument("--output", default="reports/btc_entry_confirmation_comparison.json")
    args = parser.parse_args()
    report = run_confirmation_comparison(
        args.last_price_dir, args.mark_price_dir,
        fee_bps_per_side=args.fee_bps_per_side,
        slippage_bps_per_side=args.slippage_bps_per_side,
        max_wait_bars=args.max_wait_bars,
    )
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    for horizon, section in report["results"].items():
        print(f"\\n{horizon} validation={section['validation_opportunities']}")
        for name, result in section["candidate_results"].items():
            print(name, "setups=", result["setups"], "confirmed=", result["confirmed"])
            for target, stats in result["targets"].items():
                print(target, "n=", stats["trades_closed"],
                      "netR=", stats["mean_net_r_assumed"])
    print(f"Report: {output}")


if __name__ == "__main__":
    main()
