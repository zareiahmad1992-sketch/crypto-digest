import unittest
from datetime import datetime, timezone, timedelta

import futures_alerts as fa


TEHRAN = timezone(timedelta(hours=3, minutes=30))


def ms(value):
    return int(value.timestamp() * 1000)


class DailyLossLockTests(unittest.TestCase):
    def test_quality_threshold_is_fixed_by_available_data_not_daily_loss(self):
        self.assertEqual(fa.display_confirmation_threshold(False, available=9), 7)
        self.assertEqual(fa.display_confirmation_threshold(True, available=9), 7)
        self.assertEqual(fa.display_confirmation_threshold(available=5), 4)
        self.assertEqual(fa.display_confirmation_threshold(available=6), 5)

    def test_loss_limit_latches_even_after_later_recovery(self):
        now = datetime(2026, 12, 6, 12, 0, tzinfo=TEHRAN)
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        history = [
            {"close_ms": ms(day_start + timedelta(hours=1)), "r_net": -1.1},
            {"close_ms": ms(day_start + timedelta(hours=2)), "r_net": -1.1},
            {"close_ms": ms(day_start + timedelta(hours=3)), "r_net": -1.0},
            {"close_ms": ms(day_start + timedelta(hours=4)), "r_net": 0.8},
        ]
        state = {}
        locked, total = fa.daily_loss_status(state, history, ms(now))
        self.assertTrue(locked)
        self.assertAlmostEqual(total, -2.4)
        # A later winning trade cannot unlock the same session.
        history.append({"close_ms": ms(day_start + timedelta(hours=5)), "r_net": 1.0})
        locked, total = fa.daily_loss_status(state, history, ms(now + timedelta(hours=1)))
        self.assertTrue(locked)
        self.assertAlmostEqual(total, -1.4)

    def test_lock_resets_at_next_tehran_day(self):
        first_day = datetime(2026, 12, 6, 23, 55, tzinfo=TEHRAN)
        state = {"daily_loss_lock": {"day": "2026-12-06", "locked": True}}
        next_day = datetime(2026, 12, 7, 0, 5, tzinfo=TEHRAN)
        locked, total = fa.daily_loss_status(state, [], ms(next_day))
        self.assertFalse(locked)
        self.assertEqual(total, 0)
        self.assertEqual(state["daily_loss_lock"]["day"], "2026-12-07")

    def test_previous_day_losses_do_not_count_toward_today(self):
        now = datetime(2026, 12, 6, 12, 0, tzinfo=TEHRAN)
        previous = now.replace(day=5, hour=23, minute=59)
        history = [{"close_ms": ms(previous), "r_net": -5.0}]
        locked, total = fa.daily_loss_status({}, history, ms(now))
        self.assertFalse(locked)
        self.assertEqual(total, 0)


if __name__ == "__main__":
    unittest.main()
