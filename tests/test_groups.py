"""Tests for groups of a custom group type, and for external work, planned in weekdays from a processing time."""
import contextlib
import io
import tempfile
import unittest
from datetime import date, datetime

from tests.helpers import js, write_toml

BASE = """
start_date = "2026-12-07"
auto_assign = true
{extra}
[team]
alice = {{mon = 8, tue = 8, wed = 8, thu = 8, fri = 8}}

[statuses]
"To Do" = 0
"In Progress" = 20
"Done" = 100

[epics.M-1]
"""


def load(extra=""):
    with tempfile.TemporaryDirectory() as tmp:
        return js.load_gantt_config(write_toml(tmp, BASE.format(extra=extra)))


def issue(key, status="To Do", days=None, assignee=None, external=True):
    fields = {"summary": f"Item {key}", "status": {"name": status}, "issuetype": {"name": "Task"},
              "created": "2026-12-01T10:00:00.000+0100"}
    if days is not None:
        fields["customfield_10444"] = days
    if assignee:
        fields["assignee"] = {"displayName": assignee}
    return {"key": key, "fields": fields, "_epic": "Group one", "_epic_key": "M-1",
            **({"_external": True} if external else {})}


class GroupConfigTest(unittest.TestCase):
    def test_defaults(self):
        config = load()
        self.assertEqual(config.group_types, ())
        self.assertEqual(list(config.group_links), [])
        self.assertEqual(config.processing_time_field, "")

    def test_settings(self):
        config = load('group_types = ["Deliverable", "Spike"]\n'
                      'group_links = ["Polaris datapoint work item link"]\n'
                      'processing_time_field = "customfield_10444"')
        self.assertEqual(config.group_types, ("deliverable", "spike"))
        self.assertEqual(config.group_links, ["polaris datapoint work item link"])
        self.assertEqual(config.processing_time_field, "customfield_10444")

    def test_bad_field_is_an_error(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            load('processing_time_field = "Processing time"')

    def test_bad_links_are_an_error(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            load('group_links = "Blocks"')


class FetchGroupsTest(unittest.TestCase):
    def test_only_groups_and_their_link_types(self):
        def fake_get(path, params=None):
            return {"issues": [
                {"key": "M-1", "fields": {"issuetype": {"name": "Deliverable"}, "issuelinks": [
                    {"type": {"name": "Polaris datapoint work item link"}, "outwardIssue": {"key": "T-1"}},
                    {"type": {"name": "Blocks"}, "outwardIssue": {"key": "T-9"}},
                    {"type": {"name": "Polaris datapoint work item link"}, "inwardIssue": {"key": "T-2"}},
                ]}},
                {"key": "E-1", "fields": {"issuetype": {"name": "Epic"}, "issuelinks": [
                    {"type": {"name": "Polaris datapoint work item link"}, "outwardIssue": {"key": "T-3"}},
                ]}},
            ]}

        original = js.jira_post
        js.jira_post = fake_get
        self.addCleanup(setattr, js, "jira_post", original)
        found = js.fetch_groups(["M-1", "E-1"], ("deliverable",), ["polaris datapoint work item link"])
        self.assertEqual(found, {"M-1": ["T-1", "T-2"]})

    def test_sub_tasks_come_first_also_without_link_types(self):
        def fake_get(path, params=None):
            self.assertIn("subtasks", params["fields"])
            return {"issues": [{"key": "M-1", "fields": {
                "issuetype": {"name": "Deliverable"},
                "subtasks": [{"key": "M-2"}, {"key": "M-3"}],
                "issuelinks": [{"type": {"name": "Relates"}, "outwardIssue": {"key": "T-1"}}],
            }}]}

        original = js.jira_post
        js.jira_post = fake_get
        self.addCleanup(setattr, js, "jira_post", original)
        self.assertEqual(js.fetch_groups(["M-1"], ("deliverable",), []), {"M-1": ["M-2", "M-3"]})
        self.assertEqual(js.fetch_groups(["M-1"], ("deliverable",), ["relates"]), {"M-1": ["M-2", "M-3", "T-1"]})

    def test_every_non_epic_is_a_group_without_group_types(self):
        def fake_get(path, params=None):
            return {"issues": [
                {"key": "S-1", "fields": {"issuetype": {"name": "Story"}, "subtasks": [{"key": "S-2"}]}},
                {"key": "M-1", "fields": {"issuetype": {"name": "Deliverable"}}},
                {"key": "E-1", "fields": {"issuetype": {"name": "Epic"}, "subtasks": [{"key": "E-2"}]}},
                {"key": "E-3", "fields": {"issuetype": {"name": "Feature", "hierarchyLevel": 1}}},
            ]}

        original = js.jira_post
        js.jira_post = fake_get
        self.addCleanup(setattr, js, "jira_post", original)
        self.assertEqual(js.fetch_groups(["S-1", "M-1", "E-1", "E-3"], (), []), {"S-1": ["S-2"], "M-1": []})
        self.assertEqual(js.fetch_groups(["S-1", "M-1"], ("deliverable",), []), {"M-1": []})


class ProcessingDaysTest(unittest.TestCase):
    def test_values(self):
        self.assertEqual(js.processing_days({"customfield_10444": 14}, "customfield_10444"), 14.0)
        self.assertEqual(js.processing_days({"customfield_10444": "2.5"}, "customfield_10444"), 2.5)
        self.assertIsNone(js.processing_days({"customfield_10444": None}, "customfield_10444"))
        self.assertIsNone(js.processing_days({"customfield_10444": -1}, "customfield_10444"))
        self.assertIsNone(js.processing_days({"customfield_10444": 3}, ""))


class ScheduleExternalTest(unittest.TestCase):
    NOW = datetime(2026, 12, 7, 9, 0)  # a Monday

    def schedule(self, story_data, dependencies=None, done_dates=None):
        config = load('processing_time_field = "customfield_10444"')
        config.dependencies = dependencies or {}
        with contextlib.redirect_stderr(io.StringIO()):
            scheduled = js.schedule_stories(config, story_data, list(story_data), done_dates or {}, self.NOW)
        return {s["key"]: s for s in scheduled}

    def test_weekdays_in_a_chain_without_team_hours(self):
        story_data = {"T-1": issue("T-1", days=1), "T-2": issue("T-2", days=14), "T-3": issue("T-3", days=70)}
        result = self.schedule(story_data, {"T-2": ["T-1"], "T-3": ["T-2"]})
        self.assertEqual(result["T-1"]["start"], "2026-12-07 09:00")
        self.assertEqual(result["T-1"]["end"], "2026-12-08 09:00")
        # 14 weekdays skip three weekends, but not Christmas
        self.assertEqual(result["T-2"]["end"], "2026-12-28 09:00")
        # 70 weekdays are 14 weeks
        self.assertEqual(result["T-3"]["end"], "2027-04-05 09:00")
        for entry in result.values():
            self.assertEqual(entry["assignee"], "External")
            self.assertEqual(entry["effort"], 0)
            self.assertTrue(entry["external"])

    def test_team_member_is_not_used(self):
        # The external item takes no time of alice, so her story still starts now
        story_data = {"T-1": issue("T-1", days=30, assignee="alice"),
                      "S-1": issue("S-1", external=False)}
        story_data["S-1"]["fields"]["timeoriginalestimate"] = 8 * 3600
        result = self.schedule(story_data)
        self.assertEqual(result["T-1"]["assignee"], "External")
        self.assertEqual(result["S-1"]["assignee"], "alice")
        self.assertEqual(result["S-1"]["start"], "2026-12-07 09:00")

    def test_team_story_waits_for_external_work(self):
        story_data = {"T-1": issue("T-1", days=10), "S-1": issue("S-1", external=False)}
        result = self.schedule(story_data, {"S-1": ["T-1"]})
        self.assertEqual(result["S-1"]["start"], "2026-12-21 09:00")

    def test_started_item_runs_from_its_start(self):
        item = issue("T-1", status="In Progress", days=10)
        item["_external_started"] = "2026-12-03"
        result = self.schedule({"T-1": item})["T-1"]
        self.assertEqual(result["start"], "2026-12-03")
        self.assertEqual(result["end"], "2026-12-17")
        # Thursday, Friday and 9 hours of Monday have passed, not the weekend
        self.assertAlmostEqual(result["progress"], (2 + 9 / 24) / 10)
        self.assertAlmostEqual(result["remaining_days"], 7 + 15 / 24)

    def test_work_does_not_start_in_a_weekend(self):
        item = issue("T-1", days=2)
        item["_start_date"] = "2026-12-12"  # a Saturday
        result = self.schedule({"T-1": item})["T-1"]
        self.assertEqual((result["start"], result["end"]), ("2026-12-14", "2026-12-16"))

    def test_overdue_started_item_ends_now(self):
        item = issue("T-1", status="In Progress", days=2)
        item["_external_started"] = "2026-12-01"
        result = self.schedule({"T-1": item})["T-1"]
        self.assertEqual(result["end"], "2026-12-07 09:00")
        self.assertLess(result["progress"], 1)

    def test_done_item_uses_its_history(self):
        result = self.schedule({"T-1": issue("T-1", status="Done", days=5)},
                               done_dates={"T-1": (date(2026, 11, 20), date(2026, 11, 26))})["T-1"]
        self.assertEqual((result["start"], result["end"]), ("2026-11-20", "2026-11-27"))

    def test_shows_only_its_own_start_date(self):
        # An item waits for the Start date of the group, but does not show it as its own Start date
        first, second = issue("T-1", days=1), issue("T-2", days=14)
        for item in (first, second):
            item["_start_date"] = "2026-12-08"
        second["_own_start_date"] = ""
        result = self.schedule({"T-1": first, "T-2": second}, {"T-2": ["T-1"]})
        self.assertEqual(result["T-1"]["start"], "2026-12-08")
        self.assertEqual(result["T-2"]["start"], "2026-12-09")
        self.assertEqual(result["T-2"]["start_date"], "")


class GroupHtmlTest(unittest.TestCase):
    def test_group_row_and_external_bar(self):
        config = load('processing_time_field = "customfield_10444"')
        with contextlib.redirect_stderr(io.StringIO()):
            scheduled = js.schedule_stories(config, {"T-1": issue("T-1", days=14)}, ["T-1"], {},
                                            datetime(2026, 12, 7))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            js.write_gantt_html(scheduled, config.statuses, epics_info={"M-1": {
                "key": "M-1", "name": "Group one", "group": True, "issue_type": "Deliverable", "badges": []}},
                epic_order=["M-1"], visuals=dict(js.DEFAULT_VISUALS, group_end_marker="black_diamond"),
                now=datetime(2026, 12, 7))
        page = out.getvalue()
        self.assertIn('"end_marker": "black_diamond"', page)
        self.assertIn('"external": true', page)
        self.assertIn('"effort": "14d"', page)
        self.assertIn("bar-marker", page)

    def test_no_diamond_by_default(self):
        team_item = issue("T-1", external=False)
        config = load()
        with contextlib.redirect_stderr(io.StringIO()):
            scheduled = js.schedule_stories(config, {"T-1": team_item}, ["T-1"], {}, datetime(2026, 12, 7))
        self.assertEqual(scheduled[0]["assignee"], "alice")  # team work in a group is planned as usual
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            js.write_gantt_html(scheduled, config.statuses, epics_info={"M-1": {
                "key": "M-1", "name": "Group one", "group": True, "issue_type": "Spike", "badges": []}},
                epic_order=["M-1"], now=datetime(2026, 12, 7))
        page = out.getvalue()
        self.assertIn('"end_marker": "none"', page)
        self.assertIn('"icon": "\\ud83d\\udd2c"', page)  # the spike icon, not the epic icon


if __name__ == "__main__":
    unittest.main()
