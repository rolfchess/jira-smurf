"""Tests the marks at the end of a bar and on a due date: group_end_marker, due_marker and end_marker."""
import contextlib
import io
import tempfile
import unittest
from datetime import datetime

from tests.helpers import js, write_toml

BASE = """
start_date = "2026-12-07"
auto_assign = true
{visuals}
[team]
alice = {{mon = 8, tue = 8, wed = 8, thu = 8, fri = 8}}

[statuses]
"To Do" = 0
"Done" = 100

[epics.E-1]
{epic}
[stories.S-1]
{story}
"""


def load(visuals="", epic="", story=""):
    with tempfile.TemporaryDirectory() as tmp:
        return js.load_gantt_config(write_toml(tmp, BASE.format(visuals=visuals, epic=epic, story=story)))


def page(end_markers=None, visuals=None, group=False):
    """Return the chart of one story S-1 in the epic or group E-1."""
    config = load()
    issue = {"key": "S-1", "_epic": "Epic one", "_epic_key": "E-1",
             "fields": {"summary": "One", "status": {"name": "To Do"}, "issuetype": {"name": "Story"},
                        "duedate": "2026-12-10", "timeoriginalestimate": 16 * 3600,
                        "created": "2026-12-01T10:00:00.000+0100"}}
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        stories = js.schedule_stories(config, {"S-1": issue}, ["S-1"], {}, datetime(2026, 12, 7))
        js.write_gantt_html(stories, config.statuses, epics_info={"E-1": {
            "key": "E-1", "name": "Epic one", "group": group, "issue_type": "Spike", "badges": []}},
            epic_order=["E-1"], visuals=visuals, end_markers=end_markers, now=datetime(2026, 12, 7))
    return out.getvalue()


class MarkerConfigTest(unittest.TestCase):
    def test_defaults(self):
        config = load()
        self.assertEqual(config.visuals["group_end_marker"], "none")
        self.assertEqual(config.visuals["due_marker"], "red_diamond")
        self.assertEqual(config.end_markers, {})

    def test_settings(self):
        config = load('[visuals]\ngroup_end_marker = "yellow_flag"\ndue_marker = "blue_line"',
                      'end_marker = "blue_star"', 'end_marker = "green_line"')
        self.assertEqual(config.visuals["group_end_marker"], "yellow_flag")
        self.assertEqual(config.visuals["due_marker"], "blue_line")
        self.assertEqual(config.end_markers, {"E-1": "blue_star", "S-1": "green_line"})

    def test_an_unknown_marker_is_an_error(self):
        for args in (('[visuals]\ngroup_end_marker = "square"',), ('[visuals]\ngroup_end_marker = "flag"',),
                     ('[visuals]\ngroup_end_marker = "purple_star"',), ('[visuals]\ndue_marker = true',),
                     ("", 'end_marker = "big"'), ("", 'end_marker = "star"'), ("", "", 'end_marker = "red"')):
            with self.subTest(args=args), self.assertRaises(SystemExit), \
                    contextlib.redirect_stderr(io.StringIO()):
                load(*args)

    def test_the_old_setting_is_ignored(self):
        config = load("[visuals]\nshow_group_end_marker = true")
        self.assertEqual(config.visuals["group_end_marker"], "none")
        self.assertNotIn("show_group_end_marker", config.visuals)


class MarkerHtmlTest(unittest.TestCase):
    def test_no_end_marks_by_default(self):
        html = page()
        self.assertEqual(html.count('"end_marker": "none"'), 2)
        self.assertIn('var DUE_MARKER = "red_diamond";', html)

    def test_a_group_gets_group_end_marker(self):
        html = page(visuals=dict(js.DEFAULT_VISUALS, group_end_marker="black_diamond"), group=True)
        self.assertIn('"end_marker": "black_diamond"', html)
        # An epic that is not a group gets no mark
        html = page(visuals=dict(js.DEFAULT_VISUALS, group_end_marker="black_diamond"))
        self.assertNotIn('"end_marker": "black_diamond"', html)

    def test_end_marker_of_an_entry_wins(self):
        html = page({"E-1": "none", "S-1": "red_line"},
                    dict(js.DEFAULT_VISUALS, group_end_marker="black_diamond"), group=True)
        self.assertNotIn('"end_marker": "black_diamond"', html)
        self.assertIn('"end_marker": "red_line"', html)

    def test_due_marker(self):
        self.assertIn('var DUE_MARKER = "green_triangle";', page(visuals=dict(js.DEFAULT_VISUALS, due_marker="green_triangle")))


if __name__ == "__main__":
    unittest.main()
