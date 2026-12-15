"""Tests for the date filter of the Gantt chart."""
import contextlib
import io
import unittest

from tests.helpers import js


def render(visuals=None):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        js.write_gantt_html([], {}, visuals=visuals)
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


    def test_hidden_by_default(self):
        self.assertIn('<div id="date-filter" hidden', render())

    def test_shown_with_show_date_filter(self):
        html = render(dict(js.DEFAULT_VISUALS, show_date_filter=True))
        self.assertIn('<div id="date-filter" title=', html)

    def test_show_date_filter_must_be_true_or_false(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            js.parse_visuals({"show_date_filter": "yes"}, "test.toml")


if __name__ == "__main__":
    unittest.main()
