import unittest
from datetime import date, datetime

from tests.helpers import js

WORKDAYS = js.DEFAULT_WORKDAYS
NOW = datetime(2026, 12, 21, 0, 0)  # a Monday
TEAM = {"Ann": {"mon": 8, "tue": 8, "wed": 8, "thu": 8, "fri": 8, "days_off": {date(2026, 12, 25)}}}


def story(assignee, start, end, progress=0.0):
    return {"assignee": assignee, "start": start, "end": end, "progress": progress}


class WorkloadDaysTest(unittest.TestCase):
    def test_story_work_is_spread_over_its_days(self):
        s = [story("Ann", "2026-12-21", "2026-12-22 12:00")]  # 12 h
        days = js.workload_days(s, TEAM, WORKDAYS, NOW)["Ann"]
        self.assertEqual(days["2026-12-21"], [8, 8, 0])
        self.assertEqual(days["2026-12-22"], [8, 4, 0])

    def test_member_without_stories_is_all_free(self):
        team = dict(TEAM, Bob=dict(TEAM["Ann"]))
        days = js.workload_days([story("Ann", "2026-12-21", "2026-12-23")], team, WORKDAYS, NOW)
        self.assertEqual(days["Bob"]["2026-12-22"], [8, 0, 0])

    def test_days_off_and_holidays_are_off(self):
        days = js.workload_days([story("Ann", "2026-12-21", "2026-12-29")], TEAM, WORKDAYS, NOW)["Ann"]
        self.assertEqual(days["2026-12-25"], [8, 0, 8])
        self.assertNotIn("2026-12-26", days)  # Saturday: not a workday

    def test_today_counts_from_now(self):
        now = datetime(2026, 12, 21, 12, 0)
        days = js.workload_days([story("Ann", "2026-12-21 12:00", "2026-12-22")], TEAM, WORKDAYS, now)["Ann"]
        self.assertEqual(days["2026-12-21"], [4, 4, 0])

    def test_started_story_counts_only_remaining_work(self):
        # A 16 h bar, half done: the remaining 8 h run on the 22nd
        s = [story("Ann", "2026-12-21", "2026-12-23", progress=0.5)]
        days = js.workload_days(s, TEAM, WORKDAYS, NOW)["Ann"]
        self.assertEqual(days["2026-12-21"], [8, 0, 0])
        self.assertEqual(days["2026-12-22"], [8, 8, 0])

    def test_done_stories_and_outsiders_are_ignored(self):
        s = [story("Ann", "2026-12-21", "2026-12-23"), story("Ann", "2026-12-01", "2026-12-30", progress=1.0),
             story("Zed", "2026-12-21", "2027-01-30")]
        days = js.workload_days(s, TEAM, WORKDAYS, NOW)
        self.assertEqual(list(days), ["Ann"])
        self.assertEqual(max(days["Ann"]), "2026-12-22")  # the range ends with Ann's last open story

    def test_days_outside_in_team_are_left_out(self):
        team = {"Ann": dict(TEAM["Ann"], in_team=[(None, date(2026, 12, 22))]), "Bob": dict(TEAM["Ann"])}
        days = js.workload_days([story("Bob", "2026-12-21", "2026-12-25")], team, WORKDAYS, NOW)
        self.assertEqual(sorted(days["Ann"]), ["2026-12-21", "2026-12-22"])

    def test_no_open_work_gives_nothing(self):
        self.assertEqual(js.workload_days([], TEAM, WORKDAYS, NOW), {})


if __name__ == "__main__":
    unittest.main()
