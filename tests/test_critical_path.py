"""Tests for the reasons behind the planned starts and the critical path."""
import contextlib
import io
import tempfile
import unittest
from datetime import datetime

from tests.helpers import js, write_toml

TOML = """
start_date = "2027-01-04"

[team]
Alice = {mon = 8, tue = 8, wed = 8, thu = 8, fri = 8}
Bob = {mon = 8, tue = 8, wed = 8, thu = 8, fri = 8}

[statuses]
"To Do" = 0
"Done" = 100

[stories.X-1]
"""


def schedule(*stories, deps=None, toml=TOML, done_dates=None):
    """Plan (key, assignee, hours[, start date[, status]]) stories and return the scheduled list."""
    with tempfile.TemporaryDirectory() as tmp:
        config = js.load_gantt_config(write_toml(tmp, toml))
    config.dependencies = deps or {}
    data = {}
    for story in stories:
        key, name, hours = story[:3]
        issue = {"fields": {"summary": key, "status": {"name": story[4] if len(story) > 4 else "To Do"},
                            "assignee": {"displayName": name} if name else None,
                            "timeoriginalestimate": hours * 3600}}
        if len(story) > 3 and story[3]:
            issue["_start_date"] = story[3]
        data[key] = issue
    return js.schedule_stories(config, data, [s[0] for s in stories], done_dates=done_dates,
                               now=datetime(2027, 1, 4))


def by_key(scheduled):
    return {s["key"]: s for s in scheduled}


def render(scheduled, visuals=None):
    """Return the HTML of a chart of the scheduled stories."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        js.write_gantt_html(scheduled, {"to do": 0.0, "done": 1.0}, visuals=visuals)
    return out.getvalue()


class CriticalReasonsTest(unittest.TestCase):
    def test_member_queue_is_a_reason(self):
        s = by_key(schedule(("A-1", "Alice", 16), ("A-2", "Alice", 8)))
        self.assertEqual(s["A-1"]["critical_reasons"], [])
        self.assertEqual(s["A-2"]["critical_reasons"], [{"kind": "member", "key": "A-1"}])

    def test_dependency_is_a_reason(self):
        s = by_key(schedule(("B-1", "Bob", 16), ("A-1", "Alice", 8), deps={"A-1": ["B-1"]}))
        self.assertEqual(s["A-1"]["critical_reasons"], [{"kind": "dependency", "key": "B-1"}])

    def test_ties_give_both_reasons(self):
        s = by_key(schedule(("A-1", "Alice", 8), ("B-1", "Bob", 8), ("A-2", "Alice", 8), deps={"A-2": ["B-1"]}))
        self.assertCountEqual(s["A-2"]["critical_reasons"],
                              [{"kind": "member", "key": "A-1"}, {"kind": "dependency", "key": "B-1"}])

    def test_a_weekend_between_does_not_break_the_reason(self):
        s = by_key(schedule(("A-1", "Alice", 40), ("A-2", "Alice", 8)))
        self.assertEqual(s["A-2"]["start"], "2027-01-11")
        self.assertEqual(s["A-2"]["critical_reasons"], [{"kind": "member", "key": "A-1"}])

    def test_start_date_is_a_reason(self):
        s = by_key(schedule(("A-1", "Alice", 8, "2027-01-06")))
        self.assertEqual(s["A-1"]["critical_reasons"], [{"kind": "start_date", "key": "2027-01-06"}])

    def test_done_stories_have_no_reasons(self):
        s = by_key(schedule(("A-1", "Alice", 8, None, "Done"), ("A-2", "Alice", 8)))
        self.assertEqual(s["A-1"]["critical_reasons"], [])
        self.assertEqual(s["A-2"]["critical_reasons"], [])

    def test_done_dependency_is_not_a_reason(self):
        s = by_key(schedule(("A-1", "Alice", 8, None, "Done"), ("A-2", "Bob", 8), deps={"A-2": ["A-1"]}))
        self.assertNotIn("dependency", [r["kind"] for r in s["A-2"]["critical_reasons"]])

    def test_member_off_at_the_start_is_available_later(self):
        toml = TOML.replace("Alice = {mon", 'Alice = {days_off = ["2027-01-04"], mon')
        s = by_key(schedule(("A-1", "Alice", 8), toml=toml))
        self.assertEqual(s["A-1"]["start"], "2027-01-05")
        self.assertEqual(s["A-1"]["critical_reasons"], [{"kind": "available", "key": ""}])

    def test_future_plan_start_is_a_reason(self):
        toml = TOML.replace("2027-01-04", "2027-01-11")
        s = by_key(schedule(("A-1", "Alice", 8), toml=toml))
        self.assertEqual(s["A-1"]["critical_reasons"], [{"kind": "plan_start", "key": ""}])


class CriticalPathTest(unittest.TestCase):
    def test_path_walks_back_from_the_last_story(self):
        sched = schedule(("A-1", "Alice", 16), ("A-2", "Alice", 8), ("B-1", "Bob", 8))
        self.assertEqual(js.critical_path(sched), {"A-1", "A-2"})

    def test_path_follows_dependencies_and_ties(self):
        sched = schedule(("A-1", "Alice", 8), ("B-1", "Bob", 8), ("A-2", "Alice", 8), deps={"A-2": ["B-1"]})
        self.assertEqual(js.critical_path(sched), {"A-1", "B-1", "A-2"})

    def test_two_stories_ending_last_both_start_a_path(self):
        sched = schedule(("A-1", "Alice", 8), ("B-1", "Bob", 8))
        self.assertEqual(js.critical_path(sched), {"A-1", "B-1"})

    def test_no_open_work_gives_no_path(self):
        self.assertEqual(js.critical_path([]), set())


class CriticalPageTest(unittest.TestCase):
    def test_setting_has_a_default_and_must_be_a_color(self):
        self.assertEqual(js.parse_visuals({}, "x.toml")["critical_path_color"], "#1a1a1a")
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            js.parse_visuals({"critical_path_color": "red; }"}, "x.toml")

    def test_page_has_the_checkbox_and_the_path(self):
        page = render(schedule(("A-1", "Alice", 16), ("A-2", "Alice", 8), ("B-1", "Bob", 8)),
                      visuals=js.parse_visuals({"critical_path_color": "#123456"}, "x.toml"))
        self.assertIn('<input type="checkbox" id="show-critical" aria-label="Critical path" onchange="toggleCritical()">', page)
        self.assertIn("outline: 3px solid #123456", page)
        self.assertIn('"critical_reasons": [\n      "after A-1 (Alice)"\n    ]', page)
        self.assertEqual(page.count('"critical": true'), 2)

    def test_reason_texts(self):
        page = render(schedule(("B-1", "Bob", 16), ("A-1", "Alice", 8), deps={"A-1": ["B-1"]}))
        self.assertIn('"critical_reasons": [\n      "blocked by B-1"\n    ]', page)
        page = render(schedule(("A-1", "Alice", 8, "2027-01-06")))
        self.assertIn('"critical_reasons": [\n      "waits for its Start date 2027-01-06"\n    ]', page)
        page = render(schedule(("A-1", "Alice", 8)))
        self.assertIn('"critical_reasons": [\n      "starts now"\n    ]', page)
        toml = TOML.replace("Alice = {mon", 'Alice = {days_off = ["2027-01-04"], mon')
        page = render(schedule(("A-1", "Alice", 8), toml=toml))
        self.assertIn('"waits for Alice to be available"', page)
        page = render(schedule(("A-1", "Alice", 8), toml=TOML.replace("2027-01-04", "2027-01-11")))
        self.assertIn('"starts at the plan start"', page)

    def test_stories_and_their_epics_get_the_critical_classes(self):
        page = render(schedule(("A-1", "Alice", 8)))
        self.assertIn('"is_story": true', page)
        self.assertIn("showCritical && (task.is_story ? task.critical : task.is_epic && hasCriticalStory(task))", page)
        self.assertIn(".gantt_task_line.critical-dim.search-dim { opacity: 0.15; }", page)


if __name__ == "__main__":
    unittest.main()
