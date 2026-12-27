import unittest
from datetime import datetime, timedelta, timezone

from scripts.htma_watchdog import evaluate_runs


class WatchdogDecisionTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)

    def test_active_run_prevents_duplicate_dispatch(self):
        result = evaluate_runs(
            [{"id": 10, "status": "in_progress", "created_at": "2026-12-15T11:00:00Z"}],
            self.now,
        )
        self.assertFalse(result["dispatch"])
        self.assertEqual(result["reason"], "active_run")
        self.assertEqual(result["active_run_ids"], [10])

    def test_recent_completed_run_does_not_dispatch(self):
        result = evaluate_runs(
            [{"id": 11, "status": "completed", "created_at": "2026-12-15T11:57:00Z"}],
            self.now,
        )
        self.assertFalse(result["dispatch"])
        self.assertEqual(result["reason"], "recent_run")

    def test_stale_latest_run_requests_recovery(self):
        result = evaluate_runs(
            [
                {"id": 1, "status": "completed", "created_at": "2026-12-15T11:00:00Z"},
                {"id": 2, "status": "completed", "created_at": "2026-12-15T11:30:00Z"},
            ],
            self.now,
        )
        self.assertTrue(result["dispatch"])
        self.assertEqual(result["reason"], "stale_run")
        self.assertEqual(result["latest_run_id"], 2)

    def test_empty_history_requests_first_scan(self):
        result = evaluate_runs([], self.now)
        self.assertTrue(result["dispatch"])
        self.assertEqual(result["reason"], "no_prior_runs")

    def test_exact_threshold_is_not_stale(self):
        created = (self.now - timedelta(minutes=4)).isoformat()
        result = evaluate_runs([{"id": 3, "created_at": created, "status": "completed"}], self.now)
        self.assertFalse(result["dispatch"])

    def test_five_minute_gap_triggers_four_minute_htma_recovery(self):
        created = (self.now - timedelta(minutes=5)).isoformat()
        result = evaluate_runs([{"id": 5, "created_at": created, "status": "completed"}], self.now)
        self.assertTrue(result["dispatch"])
        self.assertEqual(result["reason"], "stale_run")

    def test_boswaves_15m_schedule_has_20m_recovery_grace(self):
        created = (self.now - timedelta(minutes=19)).isoformat()
        recent = evaluate_runs(
            [{"id": 6, "created_at": created, "status": "completed"}],
            self.now, stale_minutes=20,
        )
        self.assertFalse(recent["dispatch"])
        created = (self.now - timedelta(minutes=21)).isoformat()
        stale = evaluate_runs(
            [{"id": 7, "created_at": created, "status": "completed"}],
            self.now, stale_minutes=20,
        )
        self.assertTrue(stale["dispatch"])
        self.assertEqual(stale["reason"], "stale_run")

    def test_missing_timestamp_fails_loudly(self):
        with self.assertRaisesRegex(ValueError, "created_at"):
            evaluate_runs([{"id": 4}], self.now)


if __name__ == "__main__":
    unittest.main()
