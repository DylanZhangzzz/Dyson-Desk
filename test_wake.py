import unittest
from datetime import date, datetime
from zoneinfo import ZoneInfo
from unittest.mock import patch

import wake


class ScheduleTests(unittest.TestCase):
    def test_off_mode_has_no_wake_and_can_still_have_off_time(self):
        schedule = wake.Schedule(mode="off", off_time="22:30")
        self.assertIsNone(schedule.wake_time(date(2025, 1, 2)))
        schedule.validate()

    def test_fixed_time_returns_local_naive_datetime(self):
        schedule = wake.Schedule(mode="fixed", clock="06:45", place="ignored")
        self.assertEqual(schedule.wake_time(date(2025, 1, 2)), datetime(2025, 1, 2, 6, 45))

    def test_sunrise_uses_os_local_timezone_dst_and_offset(self):
        schedule = wake.Schedule(mode="sunrise", place="London", offset=15)
        london_tz = ZoneInfo("Europe/London")
        with patch.object(wake, "_local_timezone", return_value=london_tz):
            winter = schedule.wake_time(date(2024, 1, 15))
            summer = schedule.wake_time(date(2024, 7, 15))

        self.assertIsNone(winter.tzinfo)
        self.assertIsNone(summer.tzinfo)
        self.assertGreater(winter.hour, summer.hour + 2)

    def test_manual_decimal_coordinates_are_accepted(self):
        schedule = wake.Schedule(mode="sunrise", place=" 51.5, -0.1 ")
        schedule.validate()
        with patch.object(wake, "_local_timezone", return_value=ZoneInfo("Europe/London")):
            result = schedule.wake_time(date(2024, 6, 1))
        self.assertEqual(result.date(), date(2024, 6, 1))

    def test_invalid_values_raise_friendly_chinese_errors(self):
        cases = [
            (wake.Schedule(mode="unknown"), "唤醒方式"),
            (wake.Schedule(mode="fixed", clock="7:00"), "HH:mm"),
            (wake.Schedule(mode="fixed", clock="24:00"), "HH:mm"),
            (wake.Schedule(mode="fixed", off_time="12:60"), "HH:mm"),
            (wake.Schedule(mode="sunrise", place="91,0"), "坐标范围"),
            (wake.Schedule(mode="sunrise", place="not a real city"), "找不到这个城市"),
            (wake.Schedule(mode="sunrise", place="Europe"), "具体城市"),
            (wake.Schedule(mode="sunrise", place="London", offset=1.5), "整数"),
        ]
        for schedule, message in cases:
            with self.subTest(schedule=schedule):
                with self.assertRaisesRegex(ValueError, message):
                    schedule.validate()


class DueTests(unittest.TestCase):
    def setUp(self):
        self.local_tz = ZoneInfo("Europe/London")
        self.patch_timezone = patch.object(wake, "_local_timezone", return_value=self.local_tz)
        self.patch_timezone.start()
        self.addCleanup(self.patch_timezone.stop)

    def test_wake_has_a_ten_minute_inclusive_grace_once_per_date(self):
        schedule = wake.Schedule(mode="fixed", clock="07:00")
        self.assertEqual(wake.due(schedule, datetime(2025, 1, 2, 7, 0), None, None), "on")
        self.assertEqual(wake.due(schedule, datetime(2025, 1, 2, 7, 10), None, None), "on")
        self.assertIsNone(wake.due(schedule, datetime(2025, 1, 2, 7, 10, 1), None, None))
        self.assertIsNone(wake.due(schedule, datetime(2025, 1, 2, 7, 5), "2025-01-02", None))
        self.assertEqual(wake.due(schedule, datetime(2025, 1, 3, 7, 5), "2025-01-02", None), "on")

    def test_off_time_runs_even_when_wake_mode_is_off_and_is_once_per_date(self):
        schedule = wake.Schedule(mode="off", off_time="22:30")
        self.assertEqual(wake.due(schedule, datetime(2025, 1, 2, 22, 40), None, None), "off")
        self.assertIsNone(wake.due(schedule, datetime(2025, 1, 2, 22, 35), None, "2025-01-02"))
        self.assertIsNone(wake.due(schedule, datetime(2025, 1, 2, 22, 40, 1), None, None))

    def test_off_after_wake_suppresses_later_wake_but_midnight_off_does_not(self):
        evening_off = wake.Schedule(mode="fixed", clock="07:00", off_time="08:00")
        self.assertEqual(wake.due(evening_off, datetime(2025, 1, 2, 7, 5), None, None), "on")
        self.assertIsNone(
            wake.due(evening_off, datetime(2025, 1, 2, 8, 5), "2025-01-02", "2025-01-02")
        )

        midnight_off = wake.Schedule(mode="fixed", clock="07:00", off_time="00:15")
        self.assertEqual(
            wake.due(midnight_off, datetime(2025, 1, 2, 7, 5), None, "2025-01-02"),
            "on",
        )

    def test_overlapping_wake_and_off_window_prefers_off(self):
        schedule = wake.Schedule(mode="fixed", clock="07:00", off_time="07:05")
        now = datetime(2025, 1, 2, 7, 6)
        self.assertEqual(wake.due(schedule, now, None, None), "off")
        self.assertIsNone(wake.due(schedule, now, None, "2025-01-02"))

    def test_aware_now_is_converted_to_the_computer_local_date_and_time(self):
        schedule = wake.Schedule(mode="fixed", clock="07:00")
        now_utc = datetime(2025, 1, 2, 7, 5, tzinfo=ZoneInfo("UTC"))
        # London is UTC in January, so this is still inside the 07:00 window.
        self.assertEqual(wake.due(schedule, now_utc, None, None), "on")


if __name__ == "__main__":
    unittest.main()
