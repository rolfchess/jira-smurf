"""Tests the [[badges]] on epic and story rows, and their issue_types setting."""
import contextlib
import io
import tempfile
import unittest
from datetime import datetime

from tests.helpers import js, write_toml

BASE = """
start_date = "2026-12-07"
auto_assign = true

[team]
alice = {{mon = 8, tue = 8, wed = 8, thu = 8, fri = 8}}

[statuses]
"To Do" = 0
"Done" = 100

[epics.E-1]

[[badges]]
field = "customfield_10410"
label = "Paid"
stripe = true
{badge}
"""

PAID = {"customfield_10410": {"value": "Yes"}}


def load(badge=""):
    with tempfile.TemporaryDirectory() as tmp:
        return js.load_gantt_config(write_toml(tmp, BASE.format(badge=badge)))


def labels(issue_type, badge=""):
    """Return the badge texts that an issue of this type with the Paid field set gets."""
    fields = dict(PAID, issuetype={"name": issue_type})
    return [b["text"] for b in js.issue_badges(fields, load(badge).badges, {})]


class BadgeConfigTest(unittest.TestCase):
    def test_all_issue_types_by_default(self):
        self.assertEqual(load().badges[0]["issue_types"], [])
        self.assertEqual(labels("Epic"), ["Paid"])
        self.assertEqual(labels("Bug"), ["Paid"])

    def test_issue_types(self):
        badge = 'issue_types = ["Epic", "Story"]'
        self.assertEqual(load(badge).badges[0]["issue_types"], ["epic", "story"])
        self.assertEqual(labels("epic", badge), ["Paid"])
        self.assertEqual(labels("Story", badge), ["Paid"])
        self.assertEqual(labels("Bug", badge), [])

    def test_wrong_issue_types(self):
        for value in ("[]", '"Epic"', '[""]', "[1]"):
            with self.subTest(value=value), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    load(f"issue_types = {value}")


class BadgeHtmlTest(unittest.TestCase):
    def test_story_row_has_badge_and_stripe(self):
        config = load()
        issue = {"key": "S-1", "_epic": "Epic one", "_epic_key": "E-1",
                 "fields": dict(PAID, summary="One", status={"name": "To Do"}, issuetype={"name": "Story"},
                                timeoriginalestimate=16 * 3600, created="2026-12-01T10:00:00.000+0100")}
        issue["_badges"] = js.issue_badges(issue["fields"], config.badges, {})
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            stories = js.schedule_stories(config, {"S-1": issue}, ["S-1"], {}, datetime(2026, 12, 7))
            js.write_gantt_html(stories, config.statuses, epics_info={"E-1": {
                "key": "E-1", "name": "Epic one", "issue_type": "Epic", "badges": []}},
                epic_order=["E-1"], now=datetime(2026, 12, 7))
        page = out.getvalue()
        self.assertIn("field-badge", page)
        self.assertIn('"stripe_class": "badge-stripe-0"', page)
        self.assertIn('"badges_text": "Paid Yes"', page)


if __name__ == "__main__":
    unittest.main()
