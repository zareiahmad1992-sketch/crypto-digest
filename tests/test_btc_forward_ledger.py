import unittest

from research.btc_lab.forward_ledger import merge_reports


def report(policy_id="btc-forward-v1", policy_hash="abc", observations=None):
    return {
        "metadata": {
            "policy": {"policy_id": policy_id},
            "policy_sha256": policy_hash,
            "freeze_boundary_ms_exclusive": 123,
        },
        "summary": {},
        "observations": observations or [],
    }


def row(ts, status="WAITING"):
    return {
        "policy_id": "btc-forward-v1",
        "candidate": "donchian20",
        "horizon_hours": 1,
        "setup_close_time_ms": ts,
        "confirmation_status": status,
        "outcome_status": status,
    }


class ForwardLedgerTests(unittest.TestCase):
    def test_merges_unique_observations_and_sorts(self):
        previous = report(observations=[row(200), row(100)])
        current = report(observations=[row(300), row(200, "MATURED")])
        result = merge_reports(current, previous)
        self.assertEqual([x["setup_close_time_ms"] for x in result["observations"]], [100, 200, 300])
        self.assertEqual(result["summary"]["matured"], 1)
        self.assertTrue(result["metadata"]["previous_snapshot_merged"])

    def test_matured_observation_is_not_downgraded(self):
        previous = report(observations=[row(100, "MATURED")])
        current = report(observations=[row(100, "INCOMPLETE_DATA_GAP")])
        result = merge_reports(current, previous)
        self.assertEqual(result["observations"][0]["outcome_status"], "MATURED")

    def test_policy_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "policy_id mismatch"):
            merge_reports(report(), report(policy_id="btc-forward-v2"))

    def test_policy_hash_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "policy hash mismatch"):
            merge_reports(report(), report(policy_hash="different"))

    def test_freeze_boundary_mismatch_is_rejected(self):
        previous = report()
        previous["metadata"]["freeze_boundary_ms_exclusive"] = 999
        with self.assertRaisesRegex(ValueError, "freeze boundary mismatch"):
            merge_reports(report(), previous)


if __name__ == "__main__":
    unittest.main()
