#!/usr/bin/env python3
"""Merge replay-only fields from a research run into the latest main archive."""
import argparse
import json
import os


def read_rows(path):
    rows = {}
    if not os.path.exists(path):
        return rows
    with open(path, "r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            try:
                row = json.loads(line)
                key = row.get("archive_key")
                if key:
                    rows[str(key)] = row
            except json.JSONDecodeError:
                raise ValueError(f"invalid JSONL at {path}:{line_no}")
    return rows


def merge_archives(base_path, updates_path, output_path):
    base = read_rows(base_path)
    updates = read_rows(updates_path)
    merged = dict(base)
    applied = 0
    for key, update in updates.items():
        if key not in merged:
            merged[key] = update
            applied += 1
            continue
        current = dict(merged[key])
        new_replay = update.get("replay")
        old_replay = current.get("replay")
        # Never replace a completed outcome with an incomplete/pending replay.
        if new_replay and (
            not old_replay
            or (
                new_replay.get("status") == "replayed"
                and (
                    old_replay.get("status") != "replayed"
                    or int(new_replay.get("evaluated_at_ms") or 0) > int(old_replay.get("evaluated_at_ms") or 0)
                )
            )
        ):
            current["replay"] = new_replay
            applied += 1
        merged[key] = current
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    tmp = output_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        for key, row in sorted(merged.items(), key=lambda item: (
            int(item[1].get("trigger_time") or 0),
            str(item[1].get("symbol") or ""),
            item[0],
        )):
            handle.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
    os.replace(tmp, output_path)
    return {"base_records": len(base), "update_records": len(updates),
            "merged_records": len(merged), "replay_updates_applied": applied}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--updates", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    print(json.dumps(merge_archives(args.base, args.updates, args.output),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
