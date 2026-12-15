"""Tests for the date filter of the Gantt chart."""
import contextlib
import io
import unittest

from tests.helpers import js


def render():
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        js.write_gantt_html([], {})
    return out.getvalue()


class DateFilterTest(unittest.TestCase):
    def test_toolbar_has_the_date_inputs(self):
        html = render()
        self.assertIn('id="date-from"', html)
        self.assertIn('id="date-to"', html)
        self.assertIn('onclick="clearDateFilter()"', html)

    def test_done_checkbox_still_applies_within_the_dates(self):
        html = render()
        self.assertIn("if (hideDone && task.progress >= 1) return false;\n  return !isDateFiltering() || isInDateRange(task);", html)


if __name__ == "__main__":
    unittest.main()
