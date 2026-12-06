import json
import os
import tempfile
import unittest

from merge_signal_archive import merge_archives


class SignalArchiveMergeTests(unittest.TestCase):
    def test_replay_outcome_merges_without_overwriting_newer_candidate_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            base = os.path.join(directory, "base.jsonl")
            updates = os.path.join(directory, "updates.jsonl")
            output = os.path.join(directory, "merged.jsonl")
            with open(base, "w", encoding="utf-8") as handle:
                handle.write(json.dumps({
                    "archive_key": "btc:1", "symbol": "btc_usdt",
                    "entry": 101, "features": {"score": 88},
                }) + "\n")
            with open(updates, "w", encoding="utf-8") as handle:
                handle.write(json.dumps({
                    "archive_key": "btc:1", "symbol": "btc_usdt",
                    "entry": 99, "features": {"score": 70},
                    "replay": {"status": "replayed", "evaluated_at_ms": 10,
                               "outcome": {"r_net": 1.0}},
                }) + "\n")
            result = merge_archives(base, updates, output)
            row = json.loads(open(output, encoding="utf-8").readline())
            self.assertEqual(result["replay_updates_applied"], 1)
            self.assertEqual(row["entry"], 101)
            self.assertEqual(row["features"]["score"], 88)
            self.assertEqual(row["replay"]["outcome"]["r_net"], 1.0)

    def test_pending_replay_does_not_replace_completed_outcome(self):
        with tempfile.TemporaryDirectory() as directory:
            base = os.path.join(directory, "base.jsonl")
            updates = os.path.join(directory, "updates.jsonl")
            output = os.path.join(directory, "merged.jsonl")
            old = {"status": "replayed", "evaluated_at_ms": 10,
                   "outcome": {"r_net": 0.5}}
            new = {"status": "pending_data_end", "evaluated_at_ms": 20}
            for path, replay in ((base, old), (updates, new)):
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(json.dumps({"archive_key": "x:1", "replay": replay}) + "\n")
            merge_archives(base, updates, output)
            row = json.loads(open(output, encoding="utf-8").readline())
            self.assertEqual(row["replay"]["outcome"]["r_net"], 0.5)

    def test_new_candidate_is_appended(self):
        with tempfile.TemporaryDirectory() as directory:
            base = os.path.join(directory, "base.jsonl")
            updates = os.path.join(directory, "updates.jsonl")
            output = os.path.join(directory, "merged.jsonl")
            open(base, "w", encoding="utf-8").close()
            with open(updates, "w", encoding="utf-8") as handle:
                handle.write(json.dumps({"archive_key": "eth:2", "symbol": "eth_usdt"}) + "\n")
            result = merge_archives(base, updates, output)
            self.assertEqual(result["merged_records"], 1)


if __name__ == "__main__":
    unittest.main()
