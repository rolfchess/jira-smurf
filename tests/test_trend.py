"""Tests that the table of the trend section compares the latest run with a chosen earlier run."""
import html
import json
import re
import unittest

from tests.helpers import js


def snapshot(run, end):
    """Return a snapshot of one run with one story of the epic Checkout that ends on end."""
    return {"date": run, "stories": [{"epic": "Checkout", "start": "2026-10-01", "end": end}]}


SNAPSHOTS = [snapshot("2026-10-02", "2026-12-01"), snapshot("2026-10-16", "2026-12-08"),
             snapshot("2026-11-10", "2026-12-08")]


def rows(page):
    """Return {first cell: (row HTML, stored runs)} for the rows of the trend table in page."""
    found = {}
    for row in re.findall(r"<tr[^>]*data-runs=.*?</tr>", page):
        runs = json.loads(html.unescape(re.search(r'data-runs="([^"]*)"', row).group(1)))
        found[re.search(r"<td>(.*?)</td>", row).group(1)] = (row, runs)
    return found


class TrendTableTest(unittest.TestCase):
    def page(self, compare_date=None):
        return js.trend_html(SNAPSHOTS, {"Checkout": "#4e79a7"}, set(), compare_date)

    def test_without_a_compare_date_the_oldest_run_is_shown(self):
        page = self.page()
        self.assertIn('<th id="trend-compare-head">Planned end 2026-10-02</th>', page)
        self.assertIn("<td>2026-11-30</td><td>2026-12-07</td><td>+5 working days</td>", rows(page)["Checkout"][0])

    def test_the_compare_date_is_shown_first(self):
        page = self.page("2026-10-16")
        self.assertIn('<th id="trend-compare-head">Planned end 2026-10-16</th>', page)
        self.assertIn("<td>2026-12-07</td><td>2026-12-07</td><td>no change</td>", rows(page)["Checkout"][0])

    def test_every_run_is_stored_for_the_compare_button(self):
        page = self.page()
        self.assertIn('data-first-run="2026-10-02"', page)
        self.assertEqual(rows(page)["Checkout"][1], {
            "2026-10-02": ["2026-11-30", "+5 working days"],
            "2026-10-16": ["2026-12-07", "no change"],
            "2026-11-10": ["2026-12-07", "no change"],
        })
        self.assertEqual(rows(page)["Whole plan"][1]["2026-10-02"], ["2026-11-30", "+5 working days"])


if __name__ == "__main__":
    unittest.main()
