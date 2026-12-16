import contextlib
import io
import unittest
from datetime import date, datetime, timedelta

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
        self.assertEqual(max(days["Ann"]), "2027-01-29")  # the range ends with the last open story of the plan

    def test_days_outside_in_team_are_left_out(self):
        team = {"Ann": dict(TEAM["Ann"], in_team=[(None, date(2026, 12, 22))]), "Bob": dict(TEAM["Ann"])}
        days = js.workload_days([story("Bob", "2026-12-21", "2026-12-25")], team, WORKDAYS, NOW)
        self.assertEqual(sorted(days["Ann"]), ["2026-12-21", "2026-12-22"])

    def test_hours_on_a_day_outside_workdays_count(self):
        # The planner books Ann's Saturday hours, so the workload shows them too
        team = {"Ann": dict(TEAM["Ann"], sat=4)}
        days = js.workload_days([story("Ann", "2026-12-21", "2026-12-26 12:00")], team, WORKDAYS, NOW)["Ann"]
        self.assertEqual(days["2026-12-26"], [4, 2, 0])

    def test_range_runs_to_the_last_open_story_of_the_plan(self):
        # A story under "Unassigned" after Ann's last story: Ann is free until it ends
        s = [story("Ann", "2026-12-21", "2026-12-22"), story("Unassigned", "2026-12-21", "2026-12-24")]
        days = js.workload_days(s, TEAM, WORKDAYS, NOW)["Ann"]
        self.assertEqual(max(days), "2026-12-23")
        self.assertEqual(days["2026-12-23"], [8, 0, 0])

    def test_no_open_work_gives_nothing(self):
        self.assertEqual(js.workload_days([], TEAM, WORKDAYS, NOW), {})


class WorkloadSegmentsTest(unittest.TestCase):
    def segments(self, stories, team=TEAM, now=NOW):
        return js.workload_segments(stories, team, now)

    def test_available_time_interrupts_the_work(self):
        # Work until Tuesday noon, then nothing until the next story on Thursday
        s = [story("Ann", "2026-12-21", "2026-12-22 12:00"), story("Ann", "2026-12-24", "2026-12-26")]
        self.assertEqual(self.segments(s)["Ann"], [
            ["2026-12-21", "2026-12-22 12:00", "work", 12],
            ["2026-12-22 12:00", "2026-12-24", "available", 12],
            ["2026-12-24", "2026-12-25", "work", 8],
            ["2026-12-25", "2026-12-26", "off", 8, 1]])

    def test_a_weekend_is_time_off(self):
        s = [story("Ann", "2026-12-18", "2026-12-22")]  # Friday to Monday
        now = datetime(2026, 12, 18)
        self.assertEqual(self.segments(s, now=now)["Ann"], [
            ["2026-12-18", "2026-12-19", "work", 8],
            ["2026-12-19", "2026-12-21", "off", 0, 0],
            ["2026-12-21", "2026-12-22", "work", 8]])

    def test_a_weekend_between_two_kinds_is_time_off(self):
        s = [story("Ann", "2026-12-18", "2026-12-19"), story("Bob", "2026-12-18", "2026-12-22")]
        team = dict(TEAM, Bob=dict(TEAM["Ann"]))
        self.assertEqual(self.segments(s, team, datetime(2026, 12, 18))["Ann"], [
            ["2026-12-18", "2026-12-19", "work", 8],
            ["2026-12-19", "2026-12-21", "off", 0, 0],
            ["2026-12-21", "2026-12-22", "available", 8]])

    def test_a_weekend_next_to_time_off_is_time_off(self):
        # Friday 18th off, then a weekend, then available; and a weekend before Monday the 28th off
        team = dict(TEAM, Ann=dict(TEAM["Ann"], days_off=TEAM["Ann"]["days_off"] | {date(2026, 12, 18),
                                                                                  date(2026, 12, 28)}))
        s = [story("Ann", "2026-12-17", "2026-12-18"), story("Ann", "2026-12-23", "2026-12-24"),
             story("Ann", "2026-12-29", "2026-12-30")]
        self.assertEqual(self.segments(s, team, datetime(2026, 12, 17))["Ann"], [
            ["2026-12-17", "2026-12-18", "work", 8],
            ["2026-12-18", "2026-12-21", "off", 8, 1],
            ["2026-12-21", "2026-12-23", "available", 16],
            ["2026-12-23", "2026-12-24", "work", 8],
            ["2026-12-24", "2026-12-25", "available", 8],
            ["2026-12-25", "2026-12-29", "off", 16, 2],
            ["2026-12-29", "2026-12-30", "work", 8]])

    def test_a_weekend_before_time_off_is_time_off(self):
        team = dict(TEAM, Ann=dict(TEAM["Ann"], days_off=TEAM["Ann"]["days_off"] | {date(2026, 12, 21)}))
        s = [story("Ann", "2026-12-18", "2026-12-19"), story("Ann", "2026-12-22", "2026-12-23")]
        self.assertEqual(self.segments(s, team, datetime(2026, 12, 18))["Ann"], [
            ["2026-12-18", "2026-12-19", "work", 8],
            ["2026-12-19", "2026-12-22", "off", 8, 1],
            ["2026-12-22", "2026-12-23", "work", 8]])

    def test_a_gap_of_a_minute_between_two_stories_is_not_available_time(self):
        # The moments of the plan are rounded to the minute, so the next story can start a minute later
        s = [story("Ann", "2026-12-21", "2026-12-22 13:20"), story("Ann", "2026-12-22 13:21", "2026-12-24")]
        self.assertEqual([piece[2] for piece in self.segments(s)["Ann"]], ["work"])

    def test_time_off_counts_the_working_days_in_it(self):
        # Ann is off for two weeks from Monday the 4th, which has ten working days and a weekend
        team = dict(TEAM, Ann=dict(TEAM["Ann"], days_off={date(2027, 1, 4) + timedelta(days=n) for n in range(12)}))
        s = [story("Ann", "2027-01-01", "2027-01-02"), story("Ann", "2027-01-18", "2027-01-19")]
        pieces = self.segments(s, team, datetime(2027, 1, 1))["Ann"]
        self.assertIn(["2027-01-02", "2027-01-18", "off", 80, 10], pieces)

    def test_time_outside_the_team_is_not_bridged(self):
        team = {"Ann": dict(TEAM["Ann"], in_team=[(None, date(2026, 12, 21)), (date(2026, 12, 23), None)]),
                "Bob": dict(TEAM["Ann"])}
        s = [story("Bob", "2026-12-21", "2026-12-24")]
        self.assertEqual(self.segments(s, team)["Ann"], [
            ["2026-12-21", "2026-12-22", "available", 8],
            ["2026-12-23", "2026-12-24", "available", 8]])

    def test_it_starts_at_now_and_skips_done_work(self):
        s = [story("Ann", "2026-12-21", "2026-12-23", progress=0.5)]  # remaining 8 h on the 22nd
        now = datetime(2026, 12, 21, 12, 0)
        self.assertEqual(self.segments(s, now=now)["Ann"], [
            ["2026-12-21 12:00", "2026-12-22", "available", 4],
            ["2026-12-22", "2026-12-23", "work", 8]])

    def test_no_open_work_gives_nothing(self):
        self.assertEqual(self.segments([]), {})


def render(workload, segments=None):
    """Return the HTML of a chart without stories, with the given workload_days and workload_segments."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        js.write_gantt_html([], {}, team=TEAM, workload=workload, workload_segments=segments)
    return out.getvalue()


class WorkloadSettingTest(unittest.TestCase):
    def test_show_workload_defaults_to_true_and_must_be_bool(self):
        self.assertTrue(js.parse_visuals({}, "x.toml")["show_workload"])
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            js.parse_visuals({"show_workload": "yes"}, "x.toml")


class WorkloadColorTest(unittest.TestCase):
    def test_colors_have_defaults_and_must_be_css_colors(self):
        visuals = js.parse_visuals({}, "x.toml")
        self.assertEqual((visuals["workload_work_color"], visuals["workload_off_color"],
                          visuals["workload_available_color"]), ("#59a14f", "#f0f0f0", "#e15759"))
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            js.parse_visuals({"workload_available_color": "red; }"}, "x.toml")

    def test_page_uses_the_colors(self):
        visuals = js.parse_visuals({"workload_work_color": "#112233", "workload_off_color": "purple",
                                    "workload_available_color": "#abc"}, "x.toml")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            js.write_gantt_html([], {}, team=TEAM, workload={"Ann": {"2026-12-21": [8, 8, 0]}}, visuals=visuals)
        page = out.getvalue()
        self.assertIn(".workload-work { background: #112233; }", page)
        self.assertIn(".workload-off { background: purple; }", page)
        self.assertIn(".workload-free { background: #abc; }", page)


class WorkloadPageTest(unittest.TestCase):
    def test_page_has_a_closed_section_and_the_data(self):
        page = render({"Ann": {"2026-12-21": [8, 2, 0], "2026-12-22": [8, 0, 8]}},
                      {"Ann": [["2026-12-21", "2026-12-21 06:00", "work", 2]]})
        self.assertIn('<details id="workload" class="section"><summary><h3>Workload per team member</h3>', page)
        self.assertIn('var WORKLOAD = {"Ann":[["2026-12-21","2026-12-21 06:00","work",2]]}', page)
        self.assertIn('<div class="row-label" data-member="Ann">', page)
        self.assertIn("6 h available", page)

    def test_no_button_and_no_rows_in_the_chart(self):
        page = render({"Ann": {"2026-12-21": [8, 8, 0]}})
        self.assertNotIn("workload-button", page)
        self.assertNotIn('"workload_member"', page)

    def test_no_workload_no_section(self):
        page = render(None)
        self.assertNotIn('<details id="workload"', page)
        self.assertIn("var WORKLOAD = {}", page)

    def test_names_are_escaped(self):
        page = render({"<b>Ann</b>": {"2026-12-21": [8, 8, 0]}})
        self.assertIn("&lt;b&gt;Ann&lt;/b&gt;", page)
        self.assertNotIn('data-member="<b>', page)

    def test_page_has_the_workload_script(self):
        page = render({"Ann": {"2026-12-21": [8, 8, 0]}})
        for name in ("workload-piece", "function drawWorkload", "function scrollWorkload",
                     'gantt.attachEvent("onDataRender", drawWorkload);',
                     'gantt.attachEvent("onGanttScroll", scrollWorkload);', ".workload-off"):
            self.assertIn(name, page)


if __name__ == "__main__":
    unittest.main()
