import os
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import openpyxl

from tests.helpers import write_toml
import import_hours as ih

AMS = ZoneInfo("Europe/Amsterdam")
HEADER = ["ID", "Employee name", "Date", "Start time", "Quantity", "Budget", "Description", "Task"]


def make_xlsx(tmpdir, rows, sheet="Export", title=False, extra_first_sheet=False):
    """Write rows to an xlsx file; return its path."""
    wb = openpyxl.Workbook()
    ws = wb.active
    if extra_first_sheet:
        ws.title = "Other"
        ws.append(["nothing here"])
        ws = wb.create_sheet(sheet)
    else:
        ws.title = sheet
    if title:
        ws.append(["Production"])
    for row in rows:
        ws.append(row)
    path = os.path.join(tmpdir, "qics.xlsx")
    wb.save(path)
    return path


def data_row(start=timedelta(hours=9)):
    return [373742, "Jan", datetime(2026, 11, 27), start, 2, "Treinkoppeling", "Work", None]


class ReadQicsRowsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_reads_rows(self):
        path = make_xlsx(self.tmp.name, [HEADER, data_row(), data_row()])
        rows = ih.read_qics_rows(path)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].id, "373742")
        self.assertEqual(rows[0].started, datetime(2026, 11, 27, 9, 0, tzinfo=AMS))
        self.assertEqual(rows[0].hours, 2.0)
        self.assertEqual(rows[0].budget, "Treinkoppeling")
        self.assertEqual(rows[0].task, "")

    def test_reads_header_below_title_row(self):
        path = make_xlsx(self.tmp.name, [HEADER, data_row()], title=True, extra_first_sheet=True)
        self.assertEqual(len(ih.read_qics_rows(path)), 1)

    def test_missing_column_is_an_error(self):
        header = [h for h in HEADER if h != "Budget"]
        path = make_xlsx(self.tmp.name, [header, data_row()[:5]])
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            ih.read_qics_rows(path)

    def test_empty_start_time_is_nine(self):
        path = make_xlsx(self.tmp.name, [HEADER, data_row(start=None)])
        self.assertEqual(ih.read_qics_rows(path)[0].started.hour, 9)


class HoursConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_load_hours_config(self):
        path = write_toml(self.tmp.name, '[budgets]\n"Treinkoppeling" = "giva3-194"\n')
        cfg = ih.load_hours_config(path)
        self.assertEqual(cfg.budgets, {"Treinkoppeling": "GIVA3-194"})
        self.assertEqual(cfg.start_date, date(2026, 11, 2))

    def test_bad_hours_config_is_an_error(self):
        path = write_toml(self.tmp.name, 'start_date = "next week"\n[budgets]\nA = "X-1"\n')
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            ih.load_hours_config(path)


if __name__ == "__main__":
    unittest.main()
