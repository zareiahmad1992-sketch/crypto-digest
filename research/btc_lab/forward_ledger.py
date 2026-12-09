"""Merge forward observation snapshots into a policy-pinned cumulative ledger."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


IDENTITY_FIELDS = ("policy_id", "candidate", "horizon_hours", "setup_close_time_ms")


def _identity(row):
    return tuple(row.get(key) for key in IDENTITY_FIELDS)


def merge_reports(current, previous=None):
    current_meta = current.get("metadata", {})
    current_policy = current_meta.get("policy", {})
    current_id = current_policy.get("policy_id")
    current_hash = current_meta.get("policy_sha256")
    if not current_id or not current_hash:
        raise ValueError("current report is missing frozen policy identity")

    merged = {}
    for row in (previous or {}).get("observations", []):
        merged[_identity(row)] = row
    for row in current.get("observations", []):
        key = _identity(row)
        old = merged.get(key)
        # Never downgrade a fully closed observation because a later fetch is
        # shorter or temporarily incomplete. Other states are refreshed from
        # the latest complete rolling collection.
        if old and old.get("outcome_status") == "MATURED" and row.get("outcome_status") != "MATURED":
            continue
        merged[key] = row

    observations = sorted(
        merged.values(),
        key=lambda row: (_identity(row)[3] or 0, _identity(row)[2] or 0, _identity(row)[1] or ""),
    )
    summary = {
        "observations_total": len(observations),
        "setups": len(observations),
        "confirmed": sum(row.get("confirmation_status") == "CONFIRMED" for row in observations),
        "waiting": sum(row.get("confirmation_status") == "WAITING" for row in observations),
        "invalidated": sum(row.get("confirmation_status") == "INVALIDATED" for row in observations),
        "expired": sum(row.get("confirmation_status") == "EXPIRED" for row in observations),
        "matured": sum(row.get("outcome_status") == "MATURED" for row in observations),
        "incomplete_execution": sum(row.get("outcome_status") == "INCOMPLETE_DATA_GAP" for row in observations),
        "replay_blocked": sum(
            str(row.get("outcome_status", "")).startswith(("MISSING_", "INSUFFICIENT_", "REPLAY_BLOCKED"))
            for row in observations
        ),
        "pending_horizon": sum(row.get("outcome_status") == "PENDING_FULL_HORIZON" for row in observations),
    }

    if previous:
        previous_meta = previous.get("metadata", {})
        previous_policy = previous_meta.get("policy", {})
        if previous_policy.get("policy_id") != current_id:
            raise ValueError("policy_id mismatch; do not mix prospective samples")
        if previous_meta.get("policy_sha256") != current_hash:
            raise ValueError("policy hash mismatch; do not mix prospective samples")
        if previous_meta.get("freeze_boundary_ms_exclusive") != current_meta.get("freeze_boundary_ms_exclusive"):
            raise ValueError("freeze boundary mismatch; do not mix prospective samples")

    metadata = dict(current_meta)
    metadata["cumulative_ledger"] = True
    metadata["previous_snapshot_merged"] = bool(previous)
    metadata["cumulative_observations"] = len(observations)
    return {"metadata": metadata, "summary": summary, "observations": observations}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--current", required=True)
    parser.add_argument("--previous")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    current = json.loads(Path(args.current).read_text(encoding="utf-8"))
    previous = (
        json.loads(Path(args.previous).read_text(encoding="utf-8"))
        if args.previous and Path(args.previous).is_file() else None
    )
    report = merge_reports(current, previous)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report["summary"], sort_keys=True))


if __name__ == "__main__":
    main()
