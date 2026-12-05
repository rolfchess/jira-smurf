"""Tests for the [columns] settings, the estimate of a story and the export columns."""
import contextlib
import io
import tempfile
import unittest
from datetime import date

from tests.helpers import js, write_toml

BASE = """
start_date = "2026-01-05"
{extra}
[team]
alice = {{mon = 8, tue = 8, wed = 8, thu = 8, fri = 8}}

[statuses]
"Done" = 1.0

[epics.X-1]
{after}
"""


def load(extra="", after=""):
    """Load a minimal configuration and return it with what it wrote to standard error."""
    err = io.StringIO()
    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(err):
        config = js.load_gantt_config(write_toml(tmp, BASE.format(extra=extra, after=after)))
    return config, err.getvalue()


class ColumnSettingsTest(unittest.TestCase):
    def test_defaults_are_the_columns_of_before(self):
        config, err = load()
        self.assertEqual(config.columns["gantt"], ["status", "points", "sprint"])
        self.assertEqual(config.columns["export"],
                         ["epic", "sprint", "story_id", "title", "points", "status", "assignee"])
        self.assertEqual(config.columns["titles"]["points"], "Points")
        self.assertEqual(err, "")

    def test_order_extra_columns_and_titles(self):
        config, _ = load(after='[columns]\ngantt = ["assignee", "hours", "status"]\n'
                               'export = ["story_id", "hours"]\ntitles = { hours = "Estimate", story = "Work" }')
        self.assertEqual(config.columns["gantt"], ["assignee", "hours", "status"])
        self.assertEqual(config.columns["export"], ["story_id", "hours"])
        self.assertEqual(config.columns["titles"]["hours"], "Estimate")
        self.assertEqual(config.columns["titles"]["story"], "Work")
        self.assertEqual(config.columns["titles"]["status"], "Status")

    def test_unknown_or_repeated_columns_are_errors(self):
        for after in ('[columns]\ngantt = ["epic"]', '[columns]\nexport = ["due"]',
                      '[columns]\ngantt = ["status", "status"]', '[columns]\ntitles = { colour = "Red" }',
                      '[columns]\ntitles = { points = "" }', '[columns]\nwidth = 3'):
            with self.subTest(after=after), self.assertRaises(SystemExit):
                load(after=after)

    def test_old_settings_still_work_with_a_warning(self):
        config, err = load(after='[columns]\npoints = "Hours"\nsprint = false')
        self.assertEqual(config.columns["gantt"], ["status", "points"])
        self.assertEqual(config.columns["titles"]["points"], "Hours")
        self.assertIn('gantt = ["status", "points"]', err)
        self.assertIn('titles = { points = "Hours" }', err)


class EstimateTest(unittest.TestCase):
    def fields(self, points=None, hours=None):
        fields = {}
        if points is not None:
            fields["customfield_10016"] = points
        if hours is not None:
            fields["timeoriginalestimate"] = hours * 3600
        return fields

    def test_points_win_by_default(self):
        self.assertEqual(js.estimate_hours(self.fields(points=3, hours=10), 8), 24)

    def test_hours_win_with_estimate_source_hours(self):
        self.assertEqual(js.estimate_hours(self.fields(points=3, hours=10), 8, "hours"), 10)

    def test_the_other_estimate_fills_a_gap(self):
        self.assertEqual(js.estimate_hours(self.fields(hours=10), 8), 10)
        self.assertEqual(js.estimate_hours(self.fields(points=3), 8, "hours"), 24)

    def test_no_estimate(self):
        self.assertIsNone(js.estimate_hours(self.fields(), 8))
        self.assertIsNone(js.get_hours_estimate(self.fields()))

    def test_estimate_source_setting(self):
        self.assertEqual(load()[0].estimate_source, "points")
        self.assertEqual(load(extra='estimate_source = "hours"')[0].estimate_source, "hours")
        with self.assertRaises(SystemExit):
            load(extra='estimate_source = "days"')

    def test_budget_uses_the_hours_estimate(self):
        epic = {"key": "E-1", "name": "Epic", "status": "In Development", "original_estimate": None}
        stories = [{"key": "A", "fields": {"created": "2026-11-02T10:00:00.000+0100", "status": {"name": "To Do"},
                                           "timeoriginalestimate": 20 * 3600}}]
        result = js.budget_series(epic, stories, {}, {date(2026, 11, 2): 5}, 8, date(2026, 11, 4))
        self.assertEqual(result["eac"], [25])
        self.assertEqual(result["unestimated"], [])


class ExportColumnsTest(unittest.TestCase):
    def test_html_uses_the_order_and_titles(self):
        rows = [{"story_id": "X-1", "title": "One", "status": "Blocked", "hours": "7,5"}]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            js.write_html(rows, ["hours", "story_id"], {"blocked": "#fcc"}, dict(js.COLUMN_TITLES, hours="Estimate"))
        html = out.getvalue()
        self.assertIn("<tr><th>Estimate</th><th>Story ID</th></tr>", html)
        self.assertIn('<tr class="status-color-0"><td>7,5</td><td><a href=', html)


if __name__ == "__main__":
    unittest.main()
