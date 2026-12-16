import re
import unittest
from contextlib import redirect_stderr
from datetime import date
from io import StringIO

import requests

from tests.helpers import js

W44, W45, W46, W47 = date(2026, 10, 26), date(2026, 11, 2), date(2026, 11, 9), date(2026, 11, 16)
TODAY = date(2026, 11, 25)  # a Wednesday in W48, so the chart ends with W47
EPIC = {"key": "E-1", "name": "Epic", "status": "In Development", "original_estimate": 100.0}


def story(key, created, points=None, status="To Do"):
    fields = {"created": created + "T10:15:00.000+0100", "status": {"name": status}}
    if points is not None:
        fields["customfield_10016"] = points
    return {"key": key, "fields": fields}


def series(stories=(), worklogs=None, done_days=None, today=TODAY, velocity=1.0):
    return js.budget_series(EPIC, list(stories), done_days or {}, worklogs or {}, velocity, today)


class BudgetSeriesTest(unittest.TestCase):
    def test_spent_is_cumulative_per_week(self):
        result = series(worklogs={W45: 10, W47: 5})
        self.assertEqual(result["weeks"], [W45, W46, W47])
        self.assertEqual(result["spent"], [10, 10, 15])
        self.assertEqual((result["key"], result["name"], result["status"], result["baseline"]),
                         ("E-1", "Epic", "In Development", 100.0))

    def test_etc_drops_when_story_is_done(self):
        stories = [story("A", "2026-11-02", 8, "Done"), story("B", "2026-11-02", 16)]
        result = series(stories, {W45: 4, W46: 8}, {"A": date(2026, 11, 11)})
        self.assertEqual(result["spent"], [4, 12, 12])
        self.assertEqual(result["eac"], [28, 28, 28])

    def test_eac_starts_at_first_estimated_story(self):
        result = series([story("A", "2026-11-11", 5)], {W44: 2})
        self.assertEqual(result["weeks"][0], W44)
        self.assertEqual(result["eac"][0:2], [None, None])
        self.assertEqual(result["eac"][2], 2 + 5)

    def test_unestimated_story_counts_zero_and_is_reported(self):
        stories = [story("OPEN", "2026-11-02"), story("DONE", "2026-11-02", None, "Done"),
                   story("B", "2026-11-02", 3)]
        result = series(stories, {W45: 1}, {"DONE": date(2026, 11, 4)})
        self.assertEqual(result["unestimated"], ["OPEN"])
        self.assertEqual(result["eac"][0], 4)

    def test_weeks_start_at_first_booked_hours(self):
        result = series([story("A", "2026-10-26", 5)], {W46: 3})
        self.assertEqual(result["weeks"], [W46, W47])
        self.assertEqual(result["eac"], [3 + 5, 3 + 5])

    def test_epic_without_booked_hours_has_no_weeks_but_reports_unestimated(self):
        result = series([story("OPEN", "2026-11-02"), story("B", "2026-11-02", 3)], {W45: 0})
        self.assertEqual((result["weeks"], result["spent"], result["eac"]), ([], [], []))
        self.assertEqual(result["unestimated"], ["OPEN"])

    def test_current_week_is_left_out(self):
        result = series(worklogs={W46: 4, W47: 6}, today=date(2026, 11, 18))
        self.assertEqual(result["weeks"], [W46])
        self.assertEqual(result["spent"], [4])

    def test_hours_only_in_current_week_give_no_weeks(self):
        result = series(worklogs={W47: 6}, today=date(2026, 11, 18))
        self.assertEqual(result["weeks"], [])

    def test_epic_without_data_has_no_weeks(self):
        result = series()
        self.assertEqual((result["weeks"], result["spent"], result["eac"]), ([], [], []))

    def test_epic_worklogs_do_not_change_story_progress(self):
        config = type("C", (), {"statuses": {"to do": 0.0}, "progress_from_time_spent": True})()
        fields = {"status": {"name": "To Do"}, "aggregatetimespent": None}
        before = js.story_progress(fields, 16, config)
        series([story("A", "2026-11-02", 2)], {W45: 50})
        self.assertEqual(js.story_progress(fields, 16, config), before)


class FetchEpicWorklogHoursTest(unittest.TestCase):
    def fake(self, handler):
        original = js.jira_get
        js.jira_get = handler
        self.addCleanup(setattr, js, "jira_get", original)

    def test_sums_all_worklogs_per_monday_and_paginates(self):
        logs = [{"started": "2026-11-03T09:00:00.000+0100", "timeSpentSeconds": 3600},
                {"started": "2026-11-08T09:00:00.000+0100", "timeSpentSeconds": 7200},
                {"started": "2026-11-09T09:00:00.000+0100", "timeSpentSeconds": 1800}]
        calls = []

        def handler(path, params=None):
            calls.append((path, dict(params)))
            start = params["startAt"]
            return {"worklogs": logs[start:start + 2], "total": 3, "startAt": start}
        self.fake(handler)
        result = js.fetch_epic_worklog_hours(["E-1"])
        self.assertEqual(result, {"E-1": {W45: 3.0, W46: 0.5}})
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0], "issue/E-1/worklog")

    def test_request_error_warns_and_returns_none_for_that_epic(self):
        def handler(path, params=None):
            if "BAD" in path:
                raise requests.RequestException("boom")
            return {"worklogs": [{"started": "2026-11-03T09:00:00.000+0100", "timeSpentSeconds": 3600}],
                    "total": 1}
        self.fake(handler)
        err = StringIO()
        with redirect_stderr(err):
            result = js.fetch_epic_worklog_hours(["OK-1", "BAD-1"])
        self.assertEqual(result, {"OK-1": {W45: 1.0}, "BAD-1": None})
        self.assertIn("Warning:", err.getvalue())


class BudgetSeriesListTest(unittest.TestCase):
    def test_epic_whose_worklogs_failed_has_no_chart(self):
        epics = {"E-1": EPIC, "E-2": dict(EPIC, key="E-2")}
        stories = {"E-1": [story("A", "2026-11-02", 3)], "E-2": [story("B", "2026-11-02", 3)]}
        result = js.budget_series_list(epics, stories, {}, {"E-1": {W45: 2.0}, "E-2": None}, 1.0, TODAY)
        self.assertEqual([item["key"] for item in result], ["E-1"])
        self.assertEqual(result[0]["spent"], [2.0, 2.0, 2.0])


def budget_series_entry(key="E-1", name="Epic", status="In Development", eac=(400.0, 411.0)):
    return {"key": key, "name": name, "status": status, "baseline": 550.0, "weeks": [W46, W47],
            "spent": [72.0, 107.0], "eac": list(eac), "unestimated": []}


class BudgetHtmlTest(unittest.TestCase):
    def test_budget_html_marks_active_cards(self):
        result = js.budget_html([budget_series_entry("E-1", status="In Development"),
                                 budget_series_entry("E-2", status="Done")], ("in development",))
        self.assertEqual(result.count('data-active="1"'), 1)
        self.assertEqual(result.count('data-active="0"'), 1)
        self.assertIn("Budget per epic", result)
        self.assertIn("Baseline 550 h \u00b7 Spent 107 h \u00b7 EAC 411 h", result)

    def test_budget_is_a_section_that_opens_and_closes(self):
        result = js.budget_html([budget_series_entry()], ("in development",))
        self.assertTrue(result.startswith('<details id="budget" class="section" open><summary><h3>Budget per epic</h3>'))
        self.assertTrue(result.endswith("</details>"))
        self.assertIn('<span class="legend budget-legend">', result.split("</summary>")[0])

    def test_budget_html_empty_without_weeks(self):
        empty = dict(budget_series_entry(), weeks=[], spent=[], eac=[])
        self.assertEqual(js.budget_html([empty], ("in development",)), "")
        self.assertEqual(js.budget_html([], ("in development",)), "")

    def test_budget_html_skips_missing_eac_points(self):
        result = js.budget_html([budget_series_entry(eac=(None, 30.0))], ("in development",))
        match = re.search(r'<polyline class="budget-eac" points="([^"]*)"', result)
        self.assertEqual(len(match.group(1).split()), 1)
        self.assertIn("W46-2026: Baseline 550 h, Spent 72 h, EAC \u2013</title>", result)

    def test_eac_has_square_markers_and_spent_circles(self):
        result = js.budget_html([budget_series_entry()], ("in development",))
        self.assertEqual(len(re.findall(r'<rect class="budget-eac-dot"', result)), 2)
        self.assertEqual(len(re.findall(r'<circle class="budget-spent-dot"', result)), 2)
        self.assertNotIn('<circle class="budget-eac-dot"', result)
        self.assertIn('<span class="swatch eac square"></span>EAC', result)
        self.assertIn('<span class="swatch spent circle"></span>Spent', result)

    def test_y_axis_ticks_are_round(self):
        # Baseline 550 gave ticks 0/151/302/454/605 before.
        result = js.budget_html([budget_series_entry()], ("in development",))
        ticks = re.findall(r'<text class="axis" x="[0-9.]+" [^>]*text-anchor="end">([^<]*)</text>', result)
        self.assertEqual(ticks, ["0", "200", "400", "600", "800"])
        small = dict(budget_series_entry(), baseline=None, spent=[0.5, 1.0], eac=[None, 1.2])
        ticks = re.findall(r'<text class="axis" x="[0-9.]+" [^>]*text-anchor="end">([^<]*)</text>',
                           js.budget_html([small], ("in development",)))
        self.assertEqual(ticks, ["0", "1", "2", "3", "4"])

    def test_budget_html_escapes_names(self):
        result = js.budget_html([budget_series_entry(name="A & <B>")], ("in development",))
        self.assertIn("A &amp; &lt;B&gt;", result)
        self.assertNotIn("<B>", result)


class BelowChartHtmlTest(unittest.TestCase):
    TREND, BUDGET = '<div id="trend"></div>', '<div id="budget"></div>'

    def test_below_chart_follows_settings(self):
        visuals = dict(js.DEFAULT_VISUALS)
        self.assertEqual(js.below_chart_html(self.TREND, self.BUDGET, visuals), self.TREND + self.BUDGET)
        self.assertEqual(js.below_chart_html(self.TREND, self.BUDGET, dict(visuals, show_trend=False)), self.BUDGET)
        self.assertEqual(js.below_chart_html(self.TREND, self.BUDGET, dict(visuals, show_budget=False)), self.TREND)


if __name__ == "__main__":
    unittest.main()
