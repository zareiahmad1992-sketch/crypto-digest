"""Prospective BTC signal/confirmation observer; no orders are ever sent."""
from __future__ import annotations

import argparse
import bisect
import hashlib
import json
from pathlib import Path

from research.btc_lab.btc_candidate_lab import _load_timeframe, add_features
from research.btc_lab.binance_mark_data import load_mark_price_csv, describe_mark_price_gaps
from research.btc_lab.entry_confirmation import authorize_mark_price_entry, evaluate_entry_confirmation
from research.btc_lab.mark_price_execution_replay import (
    HOUR_MS, TARGET_R_MULTIPLES, _candidate_side, simulate_mark_trade,
)

POLICY_PATH = Path(__file__).with_name("forward_policy.json")


def classify_target_scenarios(scenarios):
    """A trade is matured only when every independent target replay closes."""
    statuses = {row.get("status") for row in scenarios.values()}
    if statuses == {"CLOSED"}:
        return "MATURED"
    if "INCOMPLETE_DATA_GAP" in statuses:
        return "INCOMPLETE_DATA_GAP"
    if statuses & {"MISSING_ENTRY_MARK", "NO_ENTRY_MARK"}:
        return "MISSING_EXECUTION_DATA"
    if "NO_HORIZON_MARK" in statuses:
        return "INSUFFICIENT_HORIZON_DATA"
    return "REPLAY_BLOCKED"


def observe_forward(last_price_dir, mark_price_dir):
    policy_bytes = POLICY_PATH.read_bytes()
    policy = json.loads(policy_bytes)
    policy_hash = hashlib.sha256(policy_bytes).hexdigest()
    freeze_ms = int(policy["freeze_after_ms"])

    candles15 = _load_timeframe(Path(last_price_dir), "15m")
    candles1 = add_features(_load_timeframe(Path(last_price_dir), "1h"), "1h")
    candles4 = add_features(_load_timeframe(Path(last_price_dir), "4h"), "4h")
    mark = load_mark_price_csv(
        Path(mark_price_dir) / "binance_btcusdt_mark_15m.csv", "15m", allow_gaps=True
    )
    closes15 = [int(row["close_time_ms"]) for row in candles15]
    closes1 = [int(row["close_time_ms"]) for row in candles1]
    closes4 = [int(row["close_time_ms"]) for row in candles4]
    mark_opens = [int(row["open_time_ms"]) for row in mark]
    live_tail_status_path = Path(mark_price_dir) / "forward_live_tail_status.json"
    live_tail_status = (
        json.loads(live_tail_status_path.read_text(encoding="utf-8"))
        if live_tail_status_path.is_file() else {"status": "NOT_RECORDED"}
    )
    last_closed = closes15[-1]
    last_mark_close = int(mark[-1]["close_time_ms"])
    lookback = int(policy["confirmation"]["lookback_closed_15m_bars"])
    max_wait = int(policy["confirmation"]["max_wait_closed_15m_bars"])
    fee = float(policy["assumed_costs_bps_per_side"]["fee"])
    slip = float(policy["assumed_costs_bps_per_side"]["slippage"])

    observations = []
    summary = {"setups": 0, "confirmed": 0, "waiting": 0, "invalidated": 0,
               "expired": 0, "blocked": 0, "matured": 0, "pending_horizon": 0,
               "incomplete_execution": 0, "replay_blocked": 0}
    for horizon in policy["horizons_hours"]:
        stride = int(horizon) * 4
        for setup_i, setup in enumerate(candles15):
            origin = int(setup["close_time_ms"])
            if origin <= freeze_ms:
                continue
            if origin + int(horizon) * HOUR_MS > last_closed:
                continue
            if setup_i < lookback:
                continue
            i1 = bisect.bisect_right(closes1, origin) - 1
            i4 = bisect.bisect_right(closes4, origin) - 1
            if i1 < 60 or i4 < 60:
                continue
            # Only retain origins on the fixed horizon grid after the freeze.
            if (setup_i - (bisect.bisect_right(closes15, freeze_ms))) % stride:
                continue
            for candidate in policy["candidates"]:
                side = _candidate_side(candidate, candles1[i1], candles4[i4])
                if side is None:
                    continue
                summary["setups"] += 1
                confirmation = evaluate_entry_confirmation(
                    candles15, setup_index=setup_i, side=side,
                    lookback=lookback, max_wait_bars=max_wait,
                )
                item = {
                    "policy_id": policy["policy_id"],
                    "candidate": candidate,
                    "horizon_hours": int(horizon),
                    "setup_close_time_ms": origin,
                    "side": side,
                    "confirmation_status": confirmation["status"],
                }
                if confirmation["status"] != "CONFIRMED":
                    status_key = {
                        "WAITING": "waiting", "INVALIDATED": "invalidated",
                        "EXPIRED": "expired",
                    }.get(confirmation["status"], "blocked")
                    summary[status_key] += 1
                    item["confirmation_detail"] = confirmation
                    observations.append(item)
                    continue

                confirmation_close = int(confirmation["confirmation_close_time_ms"])
                expected_entry = confirmation_close + 1
                mark_index = bisect.bisect_left(mark_opens, expected_entry)
                mark_slice = mark[mark_index:mark_index + 1] if mark_index < len(mark) else []
                history_end = bisect.bisect_right(closes1, confirmation_close)
                history = candles1[:history_end]
                atr = history[-1].get("atr14") if history else None
                authorized = authorize_mark_price_entry(
                    candles15[:int(confirmation["confirmation_index"]) + 1],
                    mark_slice,
                    setup_index=setup_i, side=side,
                    lookback=lookback, max_wait_bars=max_wait,
                    history_1h=history, atr_1h=atr,
                )
                item["confirmation_close_time_ms"] = confirmation_close
                item["authorization_status"] = authorized["status"]
                if authorized["status"] != "ENTRY_READY":
                    summary["blocked"] += 1
                    item["authorization_detail"] = authorized
                    observations.append(item)
                    continue

                summary["confirmed"] += 1
                item["entry_open_time_ms"] = int(authorized["entry_open_time_ms"])
                item["entry_mark_price"] = float(authorized["entry_mark_price"])
                item["risk_plan"] = authorized["risk_plan"]
                horizon_end = confirmation_close + int(horizon) * HOUR_MS
                if horizon_end > last_mark_close:
                    summary["pending_horizon"] += 1
                    item["outcome_status"] = "PENDING_FULL_HORIZON"
                    observations.append(item)
                    continue

                entry_idx = bisect.bisect_left(mark_opens, expected_entry)
                item["target_scenarios"] = {}
                for target_r in TARGET_R_MULTIPLES:
                    trade = simulate_mark_trade(
                        mark, entry_index=entry_idx,
                        signal_close_time_ms=confirmation_close,
                        horizon_hours=int(horizon),
                        plan=authorized["risk_plan"],
                        target_r=target_r,
                        fee_bps_per_side=fee,
                        slippage_bps_per_side=slip,
                        mark_opens=mark_opens,
                    )
                    item["target_scenarios"][f"{int(target_r)}R"] = trade
                item["outcome_status"] = classify_target_scenarios(item["target_scenarios"])
                if item["outcome_status"] == "MATURED":
                    summary["matured"] += 1
                elif item["outcome_status"] == "INCOMPLETE_DATA_GAP":
                    summary["incomplete_execution"] += 1
                else:
                    summary["replay_blocked"] += 1
                observations.append(item)

    return {
        "metadata": {
            "policy": policy,
            "policy_sha256": policy_hash,
            "last_price_source": "binance_usdm_last_trade_ohlc",
            "execution_source": "binance_usdm_mark_price_ohlc",
            "latest_closed_15m_ms": last_closed,
            "latest_mark_price_close_ms": last_mark_close,
            "freeze_boundary_ms_exclusive": freeze_ms,
            "strictly_post_freeze_only": True,
            "order_submitted": False,
            "historical_rows_used_only_for_indicator_warmup": True,
            "mark_price_gaps": describe_mark_price_gaps(mark, "15m"),
            "live_tail_collection": live_tail_status,
            "prospective_data_available": (
                last_closed > freeze_ms
                and int(mark[-1]["close_time_ms"]) > freeze_ms
            ),
        },
        "summary": summary,
        "observations": observations,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--last-price-dir", default="data/btc_usdm_history")
    parser.add_argument("--mark-price-dir", default="data/btc_usdm_mark_price_history")
    parser.add_argument("--output", default="reports/btc_forward_observations.json")
    args = parser.parse_args()
    report = observe_forward(args.last_price_dir, args.mark_price_dir)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report["summary"], sort_keys=True))
    print(f"Forward report: {output}")


if __name__ == "__main__":
    main()
