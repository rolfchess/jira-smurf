"""Tests for workload_until and the capacity table of the workload section."""
import contextlib
import io
import tempfile
import unittest
from datetime import date, datetime

from tests.helpers import js, write_toml

WORKDAYS = js.DEFAULT_WORKDAYS
NOW = datetime(2026, 12, 21, 0, 0)  # a Monday
TEAM = {"Ann": {"mon": 8, "tue": 8, "wed": 8, "thu": 8, "fri": 8, "days_off": set()}}

BASE = """
start_date = "2026-01-05"
{extra}
[team]
alice = {{mon = 8, tue = 8, wed = 8, thu = 8, fri = 8}}

[epics.X-1]
"""


def story(assignee, start, end, progress=0.0):
    return {"assignee": assignee, "start": start, "end": end, "progress": progress}


def load(extra):
    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
        return js.load_gantt_config(write_toml(tmp, BASE.format(extra=extra)))


def render(workload, visuals=None, until=None):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        js.write_gantt_html([], {}, team=TEAM, workload=workload, visuals=visuals, workload_until=until)
    return out.getvalue()


class WorkloadUntilSettingTest(unittest.TestCase):
    def test_it_is_optional(self):
        self.assertIsNone(load("").workload_until)

    def test_a_date(self):
        self.assertEqual(load('workload_until = "2027-06-30"').workload_until, date(2027, 6, 30))
        self.assertEqual(load("workload_until = 2027-06-30").workload_until, date(2027, 6, 30))

    def test_a_period(self):
        self.assertEqual(load('workload_until = "6 months"').workload_until, (6, "months"))
        self.assertEqual(load('workload_until = "1 Week"').workload_until, (1, "weeks"))
        self.assertEqual(load('workload_until = "2 years"').workload_until, (2, "years"))

    def test_other_values_are_refused(self):
        for value in ('"soon"', '"0 weeks"', '"6 fortnights"', "6", '"2027-02-30"'):
            with self.subTest(value=value), self.assertRaises(SystemExit):
                load(f"workload_until = {value}")

    def test_it_is_a_top_level_setting(self):
        self.assertIn("workload_until", js.TOP_LEVEL_SETTINGS)


class WorkloadUntilDateTest(unittest.TestCase):
    def test_a_date_stays_the_same(self):
        self.assertEqual(js.workload_until_date(date(2027, 6, 30), date(2026, 12, 21)), date(2027, 6, 30))

    def test_none_stays_none(self):
        self.assertIsNone(js.workload_until_date(None, date(2026, 12, 21)))

    def test_a_period_ends_the_day_before_the_same_date_one_period_later(self):
        today = date(2026, 12, 21)
        self.assertEqual(js.workload_until_date((10, "days"), today), date(2026, 12, 30))
        self.assertEqual(js.workload_until_date((2, "weeks"), today), date(2027, 1, 3))
        self.assertEqual(js.workload_until_date((6, "months"), today), date(2027, 6, 20))
        self.assertEqual(js.workload_until_date((1, "years"), today), date(2027, 12, 20))

    def test_a_month_from_the_31st_ends_before_the_last_day_of_a_short_month(self):
        self.assertEqual(js.workload_until_date((1, "months"), date(2027, 1, 31)), date(2027, 2, 27))


class WorkloadDaysUntilTest(unittest.TestCase):
    def test_the_range_runs_past_the_plan_to_until(self):
        days = js.workload_days([story("Ann", "2026-12-21", "2026-12-22")], TEAM, WORKDAYS, NOW,
                                until=date(2026, 12, 31))["Ann"]
        self.assertEqual(max(days), "2026-12-31")
        self.assertEqual(days["2026-12-30"], [8, 0, 0])

    def test_the_range_stops_at_until_before_the_end_of_the_plan(self):
        days = js.workload_days([story("Ann", "2026-12-21", "2027-01-30")], TEAM, WORKDAYS, NOW,
                                until=date(2026, 12, 23))["Ann"]
        self.assertEqual(max(days), "2026-12-23")

    def test_without_open_work_the_whole_range_is_available(self):
        days = js.workload_days([], TEAM, WORKDAYS, NOW, until=date(2026, 12, 22))
        self.assertEqual(days, {"Ann": {"2026-12-21": [8, 0, 0], "2026-12-22": [8, 0, 0]}})

    def test_until_in_the_past_gives_nothing(self):
        self.assertEqual(js.workload_days([story("Ann", "2026-12-21", "2026-12-22")], TEAM, WORKDAYS, NOW,
                                          until=date(2026, 12, 1)), {})


class WorkloadSegmentsUntilTest(unittest.TestCase):
    def test_the_bars_run_to_until_or_the_end_of_the_plan_whichever_is_later(self):
        s = [story("Ann", "2026-12-21", "2026-12-22")]
        later = js.workload_segments(s, TEAM, NOW, until=date(2026, 12, 23))["Ann"]
        self.assertEqual(later[-1], ["2026-12-22", "2026-12-24", "available", 16])
        earlier = js.workload_segments([story("Ann", "2026-12-21", "2026-12-23")], TEAM, NOW,
                                       until=date(2026, 12, 21))["Ann"]
        self.assertEqual(earlier, [["2026-12-21", "2026-12-23", "work", 16]])


class CapacityTablePageTest(unittest.TestCase):
    WORKLOAD = {"Ann": {"2026-12-21": [8, 2, 0], "2026-12-22": [8, 0, 8]}}

    def test_the_label_names_the_end_date(self):
        self.assertIn("6 h available until 30 Jun 2027", render(self.WORKLOAD, until=date(2027, 6, 30)))
        self.assertIn("6 h available</span>", render(self.WORKLOAD))

    def test_show_capacity_table_is_off_by_default_and_must_be_bool(self):
        self.assertIs(js.parse_visuals({}, "x.toml")["show_capacity_table"], False)
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            js.parse_visuals({"show_capacity_table": "yes"}, "x.toml")

    def test_no_table_by_default(self):
        page = render(self.WORKLOAD)
        self.assertNotIn('<div id="capacity-body" class="section-rows">', page)
        self.assertIn("var CAPACITY = {};", page)

    def test_the_table_has_a_row_per_member_a_total_and_the_available_hours(self):
        page = render(self.WORKLOAD, visuals=js.parse_visuals({"show_capacity_table": True}, "x.toml"))
        self.assertIn('<div id="capacity-body" class="section-rows">', page)
        self.assertIn('<div class="row-label" data-member="Ann">', page)
        self.assertIn('<div class="row-label capacity-total">Total</div>', page)
        self.assertIn('var CAPACITY = {"Ann":{"2026-12-21":6,"2026-12-22":0}};', page)
        self.assertIn("function drawCapacity", page)

    def test_the_timeline_runs_to_the_day_after_workload_until(self):
        self.assertIn('var WORKLOAD_END = "2027-07-01" ? parseMoment("2027-07-01") : null;',
                      render(self.WORKLOAD, until=date(2027, 6, 30)))
        self.assertIn("var WORKLOAD_END = null ? parseMoment(null) : null;", render(self.WORKLOAD))

    def test_the_table_is_inside_the_workload_section(self):
        page = render(self.WORKLOAD, visuals=js.parse_visuals({"show_capacity_table": True}, "x.toml"))
        section = page.split('<details id="workload" class="section">')[1].split("</details>")[0]
        self.assertIn('<div id="capacity-body" class="section-rows">', section)


if __name__ == "__main__":
    unittest.main()
