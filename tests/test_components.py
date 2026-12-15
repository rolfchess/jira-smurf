"""Checks the components filter and the planning of blockers from outside the plan."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import date
from unittest import mock

from tests.helpers import js, write_toml

BASE = """
start_date = "2026-01-05"
include_open_sprints = true
{extra}

[team]
alice = {{mon = 8, tue = 8, wed = 8, thu = 8, fri = 8}}

[statuses]
"To Do" = 0
"Done" = 100
"""


def issue(key, status="To Do", components=(), blocked_by=()):
    """Return a Jira issue as the search returns it, with its components and the keys that block it."""
    links = [{"type": {"name": "Blocks"}, "inwardIssue": {"key": k}} for k in blocked_by]
    return {"key": key, "fields": {"summary": f"Title of {key}", "status": {"name": status},
                                   "issuetype": {"name": "Story", "iconUrl": ""},
                                   "created": "2026-01-05T09:00:00.000+0100",
                                   "components": [{"name": name} for name in components],
                                   "issuelinks": links}}


def run(config_text, sprint, jira):
    """Run the gantt command on the given sprint stories, with jira as the issues to fetch by key.

    Returns the planned story keys and the error output.
    """
    def fetch_stories_by_keys(keys, warn_missing=True, start_date_field=None, extra_fields=()):
        return {key: jira[key] for key in keys if key in jira}

    err = io.StringIO()
    with tempfile.TemporaryDirectory() as tmp:
        history = os.path.join(tmp, "plannings")
        os.makedirs(history)
        with mock.patch.multiple(js, fetch_jira_fields=lambda: [], fetch_stories_by_keys=fetch_stories_by_keys,
                                 fetch_sprint_stories=lambda *args: sprint,
                                 fetch_all_status_changes=lambda issues: {i["key"]: [] for i in issues},
                                 find_epic_icon_url=lambda issues: "", fetch_icon_images=lambda urls: {}), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            js.run_gantt(write_toml(tmp, config_text), history)
        with open(os.path.join(history, f"plan-{date.today().isoformat()}.json")) as f:
            planned = [s["key"] for s in json.load(f)["stories"]]
    return planned, err.getvalue()


class ComponentsConfigTest(unittest.TestCase):
    def load(self, extra):
        with tempfile.TemporaryDirectory() as tmp:
            return js.load_gantt_config(write_toml(tmp, BASE.format(extra=extra)))

    def test_without_components_the_list_is_empty(self):
        self.assertEqual(self.load("").components, ())

    def test_names_are_lowercase_without_doubles(self):
        self.assertEqual(self.load('components = ["Checkout", " checkout", "Warehouse"]').components,
                         ("checkout", "warehouse"))

    def test_a_name_that_is_not_text_stops_the_run(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.load('components = "Checkout"')


class IssueComponentsTest(unittest.TestCase):
    def components(self, value):
        return js.issue_components({js.COMPONENTS_FIELD: value})

    def test_jira_components_field(self):
        self.assertEqual(self.components([{"name": "Checkout"}, {"name": "Warehouse"}]), ["Checkout", "Warehouse"])

    def test_custom_select_fields_and_text(self):
        self.assertEqual(self.components({"value": "Checkout"}), ["Checkout"])
        self.assertEqual(self.components([{"value": "Checkout"}]), ["Checkout"])
        self.assertEqual(self.components("Checkout"), ["Checkout"])

    def test_empty_field(self):
        self.assertEqual(self.components(None), [])

    def test_no_filter_without_components(self):
        self.assertTrue(js.has_component({}, ()))


class OutsideBlockersTest(unittest.TestCase):
    def test_only_blockers_outside_the_issues_of_the_given_link_types(self):
        issues = [issue("X-1", blocked_by=["X-2", "Y-1"]), issue("X-2")]
        issues[1]["fields"]["issuelinks"] = [{"type": {"name": "Relates"}, "inwardIssue": {"key": "Z-1"}}]
        self.assertEqual(js.outside_blockers(issues, ["blocks"]), {"Y-1"})


class RunGanttComponentsTest(unittest.TestCase):
    def test_without_components_every_sprint_story_is_planned(self):
        sprint = [issue("X-1", components=["Checkout"]), issue("X-2", components=["Payments"]), issue("X-3")]
        planned, _ = run(BASE.format(extra=""), sprint, {})
        self.assertEqual(sorted(planned), ["X-1", "X-2", "X-3"])

    def test_only_stories_of_the_components_are_planned(self):
        sprint = [issue("X-1", components=["Checkout"]), issue("X-2", components=["Payments"]), issue("X-3")]
        planned, _ = run(BASE.format(extra='components = ["checkout"]'), sprint, {})
        self.assertEqual(planned, ["X-1"])

    def test_an_unknown_component_gives_a_warning(self):
        planned, err = run(BASE.format(extra='components = ["Checkout", "Chekout"]'),
                           [issue("X-1", components=["Checkout"])], {})
        self.assertEqual(planned, ["X-1"])
        self.assertIn("chekout", err)

    def test_open_blockers_outside_the_plan_are_planned_whatever_their_component(self):
        sprint = [issue("X-1", components=["Checkout"], blocked_by=["Y-1", "Y-2"])]
        jira = {"Y-1": issue("Y-1", components=["Payments"], blocked_by=["Y-3"]),
                "Y-2": issue("Y-2", status="Done"), "Y-3": issue("Y-3")}
        planned, _ = run(BASE.format(extra='components = ["Checkout"]'), sprint, jira)
        self.assertEqual(sorted(planned), ["X-1", "Y-1", "Y-3"])

    def test_excluded_blockers_are_left_out(self):
        sprint = [issue("X-1", blocked_by=["Y-1"])]
        planned, _ = run(BASE.format(extra='exclude = ["Y"]'), sprint, {"Y-1": issue("Y-1")})
        self.assertEqual(planned, ["X-1"])


class ConfigTextComponentsTest(unittest.TestCase):
    def text(self, components=(), components_field=None):
        return js.config_text([], [], [], None, None, "2026-12-15", components, components_field)

    def test_suggests_the_components_of_the_project(self):
        text = self.text(["Checkout", "Payments"])
        self.assertIn('"Checkout", "Payments"', text)
        self.assertIn('# components = ["Checkout"]', text)

    def test_names_a_custom_components_field(self):
        self.assertIn("JIRA_COMPONENTS_FIELD=customfield_10050", self.text(components_field=("customfield_10050", "Product component")))

    def test_finds_a_custom_field_with_component_in_its_name(self):
        fields = [{"id": "components", "name": "Components", "custom": False},
                  {"id": "customfield_10050", "name": "Product component", "custom": True}]
        self.assertEqual(js.find_components_field(fields), ("customfield_10050", "Product component"))


if __name__ == "__main__":
    unittest.main()
