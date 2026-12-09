"""Tests for the optional velocity of a team member."""
import contextlib
import io
import tempfile
import unittest
from datetime import datetime

from tests.helpers import js, write_toml

BASE = """
start_date = "2026-12-07"
velocity = 10.0
[team.alice]
mon = 8
tue = 8
wed = 8
thu = 8
fri = 8
{alice}
[team.bob]
mon = 8
tue = 8
wed = 8
thu = 8
fri = 8
{bob}
[statuses]
"To Do" = 0
"Done" = 100

[stories.T-1]
"""

NOW = datetime(2026, 12, 7, 0, 0)  # a Monday


def load(alice="", bob=""):
    with tempfile.TemporaryDirectory() as tmp:
        return js.load_gantt_config(write_toml(tmp, BASE.format(alice=alice, bob=bob)))


def story(key, points, assignee=None):
    return {"key": key, "fields": {
        "summary": key, "status": {"name": "To Do"}, "customfield_10016": points,
        "assignee": {"displayName": assignee} if assignee else None,
    }}


def schedule(config, story_data):
    with contextlib.redirect_stderr(io.StringIO()):
        scheduled = js.schedule_stories(config, story_data, list(story_data), {}, NOW)
    return {s["key"]: s for s in scheduled}


class MemberVelocityConfigTest(unittest.TestCase):
    def test_optional(self):
        config = load(bob="velocity = 8")
        self.assertIsNone(config.team["alice"].get("velocity"))
        self.assertEqual(config.team["bob"]["velocity"], 8)

    def test_must_be_positive_number(self):
        for value in ("0", "-1", '"8"', "true"):
            with self.subTest(value=value), self.assertRaises(SystemExit), \
                    contextlib.redirect_stderr(io.StringIO()):
                load(bob=f"velocity = {value}")


class MemberVelocityScheduleTest(unittest.TestCase):
    def test_assigned_story_uses_member_velocity(self):
        config = load(bob="velocity = 8")
        result = schedule(config, {"T-1": story("T-1", 2, "alice"), "T-2": story("T-2", 2, "bob")})
        self.assertEqual(result["T-1"]["total_hours"], 20)
        self.assertEqual(result["T-2"]["total_hours"], 16)
        self.assertEqual(result["T-2"]["end"], "2026-12-09")

    def test_auto_assign_picks_faster_member_with_own_hours(self):
        config = load(bob="velocity = 4")
        result = schedule(config, {"T-1": story("T-1", 2)})
        self.assertEqual(result["T-1"]["assignee"], "bob")
        self.assertEqual(result["T-1"]["total_hours"], 8)

    def test_original_estimate_is_not_scaled(self):
        config = load(bob="velocity = 4")
        issue = story("T-1", None, "bob")
        issue["fields"]["timeoriginalestimate"] = 12 * 3600
        self.assertEqual(schedule(config, {"T-1": issue})["T-1"]["total_hours"], 12)


if __name__ == "__main__":
    unittest.main()
