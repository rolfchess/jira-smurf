"""Checks that a done story of an earlier plan stays in the chart when the configuration no longer finds it."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

from tests.helpers import js, write_toml

CONFIG = """
start_date = "2026-01-05"

[team]
alice = {mon = 8, tue = 8, wed = 8, thu = 8, fri = 8}

[statuses]
"To Do" = 0
"Done" = 100

[stories.X-1]
"""


def issue(key, status, issue_type="Story"):
    """Return a Jira issue as the search returns it."""
    return {"key": key, "fields": {"summary": f"Title of {key}", "status": {"name": status},
                                   "issuetype": {"name": issue_type, "iconUrl": ""},
                                   "created": "2026-01-05T09:00:00.000+0100"}}


def snapshot_story(key, status, progress):
    """Return a story as a plan snapshot stores it."""
    return {"key": key, "title": f"Title of {key}", "epic": "", "epic_key": "", "issue_type": "Bug",
            "issue_type_icon_url": "", "status": status, "progress": progress, "total_hours": 8,
            "remaining_hours": 8, "start": "2026-01-05", "end": "2026-01-06"}


class EarlierStoryKeysTest(unittest.TestCase):
    def test_keys_of_earlier_snapshots_not_in_the_plan(self):
        snapshots = [
            {"date": "2026-01-05", "stories": [snapshot_story("X-1", "To Do", 0), snapshot_story("X-2", "To Do", 0)]},
            {"date": "2026-01-06", "stories": [snapshot_story("X-2", "Done", 1), snapshot_story("X-3", "To Do", 0)]},
            {"date": "2026-01-07", "stories": [snapshot_story("X-4", "To Do", 0)]},
        ]
        self.assertEqual(js.earlier_story_keys(snapshots, {"X-1"}, date(2026, 1, 7)), ["X-2", "X-3"])


class RunGanttKeepsDoneStoriesTest(unittest.TestCase):
    def test_done_story_of_an_earlier_plan_stays_and_open_one_is_removed(self):
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        jira = {"X-1": issue("X-1", "To Do"), "X-2": issue("X-2", "Done", "Bug"), "X-3": issue("X-3", "To Do")}
        searches = []

        def fetch_stories_by_keys(keys, warn_missing=True, start_date_field=None, extra_fields=()):
            searches.append(list(keys))
            return {key: jira[key] for key in keys if key in jira}

        with tempfile.TemporaryDirectory() as tmp:
            history = os.path.join(tmp, "plannings")
            os.makedirs(history)
            with open(os.path.join(history, f"plan-{yesterday}.json"), "w") as f:
                json.dump({"date": yesterday, "stories": [snapshot_story("X-1", "To Do", 0),
                                                          snapshot_story("X-2", "To Do", 0),
                                                          snapshot_story("X-3", "To Do", 0)]}, f)
            out = io.StringIO()
            with mock.patch.multiple(js, fetch_jira_fields=lambda: [], fetch_stories_by_keys=fetch_stories_by_keys,
                                     fetch_all_status_changes=lambda issues: {i["key"]: [] for i in issues},
                                     fetch_icon_images=lambda urls: {}), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                js.run_gantt(write_toml(tmp, CONFIG), history)
            with open(os.path.join(history, f"plan-{date.today().isoformat()}.json")) as f:
                planned = [s["key"] for s in json.load(f)["stories"]]

        self.assertEqual(planned, ["X-1", "X-2"])
        self.assertIn(["X-2", "X-3"], searches)
