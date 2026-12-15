"""Tests for the days a done story is placed on, from its status history."""
import unittest
from datetime import date

from tests.helpers import js

STATUSES = {"to do": 0.0, "refinement": 0.01, "ready for development": 0.05, "implementation": 0.2,
            "code review": 0.6, "deployed to acceptance": 1.0, "accepted": 1.0, "done": 1.0}


def d(day):
    return date.fromisoformat(day)


class WorkDatesTest(unittest.TestCase):
    def test_starts_above_zero_and_ends_at_first_done_status(self):
        # The history of a story that went back to Ready for Development and was accepted after deploy
        changes = [(d("2026-11-16"), "Refinement"), (d("2026-11-16"), "Implementation"),
                   (d("2026-11-17"), "Ready for Development"), (d("2026-12-03"), "Implementation"),
                   (d("2026-12-03"), "Code Review"), (d("2026-12-07"), "Deployed to Acceptance"),
                   (d("2026-12-08"), "Accepted"), (d("2026-12-10"), "Done")]
        self.assertEqual(js.work_dates(changes, STATUSES), (d("2026-11-16"), d("2026-12-07")))

    def test_a_reopened_story_ends_on_its_last_return_to_done(self):
        changes = [(d("2026-12-01"), "Implementation"), (d("2026-12-02"), "Done"),
                   (d("2026-12-04"), "Implementation"), (d("2026-12-08"), "Deployed to Acceptance"),
                   (d("2026-12-09"), "Done")]
        self.assertEqual(js.work_dates(changes, STATUSES), (d("2026-12-01"), d("2026-12-08")))

    def test_straight_to_done_starts_and_ends_that_day(self):
        self.assertEqual(js.work_dates([(d("2026-12-05"), "Done")], STATUSES), (d("2026-12-05"), d("2026-12-05")))

    def test_no_done_status_gives_none(self):
        self.assertIsNone(js.work_dates([(d("2026-12-05"), "Implementation")], STATUSES))


if __name__ == "__main__":
    unittest.main()
