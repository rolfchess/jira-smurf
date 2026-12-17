"""Tests for the Export PDF button of the Gantt chart page.

The button runs in the browser, so these tests only check that the page has its parts. Printing the demo
chart with headless Chrome (--print-to-pdf) runs the same steps as the button.
"""
import contextlib
import io
import unittest

from tests.helpers import js


def page():
    """Return the HTML of a chart without stories."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        js.write_gantt_html([], {})
    return out.getvalue()


class PdfExportTest(unittest.TestCase):
    def test_page_has_the_button(self):
        self.assertIn('<button id="pdf-button" class="button icon-button" onclick="exportPdf()"', page())
        self.assertIn('aria-label="Export PDF"', page())

    def test_printing_prepares_and_restores_the_page(self):
        html = page()
        self.assertIn('window.addEventListener("beforeprint", preparePrint);', html)
        self.assertIn('window.addEventListener("afterprint", restoreAfterPrint);', html)
        # The page size follows the chart, so the PDF is one page
        self.assertIn('"@page { size: "', html)

    def test_controls_are_hidden_while_printing(self):
        self.assertIn(".printing #toolbar", page())


if __name__ == "__main__":
    unittest.main()
