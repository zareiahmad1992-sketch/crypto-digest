import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from futures_alerts import check_news_guard


class NewsGuardTests(unittest.TestCase):
    @patch("futures_alerts._load_json", return_value=None)
    @patch("futures_alerts.SESSION.get")
    def test_http_failure_pauses_new_entries(self, mocked_get, _cache):
        class Response:
            status_code = 503
        mocked_get.return_value = Response()
        ok, reason = check_news_guard()
        self.assertFalse(ok)
        self.assertIn("unavailable", reason)

    @patch("futures_alerts._load_json", return_value=None)
    @patch("futures_alerts.SESSION.get")
    def test_empty_calendar_pauses_new_entries(self, mocked_get, _cache):
        class Response:
            status_code = 200
            def json(self):
                return []
        mocked_get.return_value = Response()
        ok, reason = check_news_guard()
        self.assertFalse(ok)
        self.assertIn("empty", reason)

    @patch("futures_alerts._load_json", return_value=None)
    @patch("futures_alerts.SESSION.get")
    @patch("futures_alerts._save_json")
    def test_malformed_event_pauses_new_entries(self, _save, mocked_get, _cache):
        class Response:
            status_code = 200
            def json(self):
                return [{"country": "USD"}]
        mocked_get.return_value = Response()
        ok, reason = check_news_guard()
        self.assertFalse(ok)
        self.assertIn("missing required fields", reason)

    @patch("futures_alerts._load_json", return_value=None)
    @patch("futures_alerts.SESSION.get")
    @patch("futures_alerts._save_json")
    def test_valid_calendar_without_nearby_high_impact_event_allows_entries(self, _save, mocked_get, _cache):
        future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        class Response:
            status_code = 200
            def json(self):
                return [{"country": "USD", "impact": "High", "date": future, "title": "CPI"}]
        mocked_get.return_value = Response()
        ok, reason = check_news_guard()
        self.assertTrue(ok)
        self.assertEqual(reason, "Clear")


if __name__ == "__main__":
    unittest.main()
