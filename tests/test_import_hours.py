import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from datetime import date, datetime, timedelta
from unittest import mock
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


def qrow(id="1", started=datetime(2026, 11, 3, 9, 0, tzinfo=AMS), hours=2.0, budget="Treinkoppeling",
         description="Work", task="", employee="Jan"):
    return ih.QicsRow(id=id, employee=employee, started=started, hours=hours, budget=budget,
                      description=description, task=task)


def worklog_for(row, epic="GIVA3-194", wid=None, hours=None):
    return ih.Worklog(id=wid or "w" + row.id, epic=epic, started=row.started,
                      hours=row.hours if hours is None else hours,
                      comment=ih.comment_for(row), qics_id=row.id)


CONFIG = ih.HoursConfig(budgets={"Treinkoppeling": "GIVA3-194", "LASS": "GIVA3-189"}, start_date=date(2026, 11, 2))


class CommentForTest(unittest.TestCase):
    def test_comment_formats(self):
        self.assertEqual(ih.comment_for(qrow(id="7", task="Dev")), "Jan: Work (Dev) \u2014 Qics #7")
        self.assertEqual(ih.comment_for(qrow(id="7", description="")), "Jan \u2014 Qics #7")


class PlanSyncTest(unittest.TestCase):
    def test_new_rows_are_created(self):
        plan = ih.plan_sync([qrow("1"), qrow("2")], CONFIG, {})
        self.assertEqual(len(plan.create), 2)

    def test_second_run_creates_nothing(self):
        rows = [qrow("1"), qrow("2")]
        existing = {r.id: worklog_for(r) for r in rows}
        plan = ih.plan_sync(rows, CONFIG, existing)
        self.assertEqual(plan.create, [])
        self.assertEqual(len(plan.unchanged), 2)

    def test_changed_hours_are_updated(self):
        row = qrow("1", hours=2.0)
        plan = ih.plan_sync([row], CONFIG, {"1": worklog_for(row, hours=1.5)})
        self.assertEqual(len(plan.update), 1)
        self.assertEqual(plan.unchanged, [])

    def test_row_moved_to_other_epic_is_deleted_and_recreated(self):
        row = qrow("1", budget="LASS")
        config = ih.HoursConfig(budgets={"LASS": "GIVA3-184"}, start_date=date(2026, 11, 2))
        old = worklog_for(row, epic="GIVA3-194")
        plan = ih.plan_sync([row], config, {"1": old})
        self.assertEqual(len(plan.move), 1)
        self.assertEqual(plan.move[0][1], "GIVA3-184")
        with mock.patch.object(ih, "_jira_write") as write:
            ih.apply_sync(plan, delete_missing=False)
        self.assertEqual([c.args[:2] for c in write.call_args_list],
                         [("DELETE", "issue/GIVA3-194/worklog/w1"), ("POST", "issue/GIVA3-184/worklog")])

    def test_unmapped_budget_and_old_rows_are_skipped(self):
        rows = [qrow("1", budget="Governance / Architecture", hours=3),
                qrow("2", started=datetime(2026, 10, 30, 9, 0, tzinfo=AMS), hours=8)]
        plan = ih.plan_sync(rows, CONFIG, {})
        self.assertEqual(plan.skipped, {"budget Governance / Architecture": 3.0, "before 2026-11-02": 8.0})
        self.assertEqual(plan.create, [])

    def test_zero_hours_are_skipped(self):
        plan = ih.plan_sync([qrow("1", hours=0)], CONFIG, {})
        self.assertEqual(plan.skipped, {"0 or negative hours": 0.0})

    def test_missing_only_within_export_dates(self):
        rows = [qrow("1", started=datetime(2026, 11, 3, 9, 0, tzinfo=AMS)),
                qrow("2", started=datetime(2026, 11, 10, 9, 0, tzinfo=AMS))]
        inside = worklog_for(qrow("8", started=datetime(2026, 11, 5, 9, 0, tzinfo=AMS)))
        outside = worklog_for(qrow("9", started=datetime(2026, 11, 20, 9, 0, tzinfo=AMS)))
        existing = {r.id: worklog_for(r) for r in rows}
        existing.update({"8": inside, "9": outside})
        plan = ih.plan_sync(rows, CONFIG, existing)
        self.assertEqual(plan.missing, [inside])
        with mock.patch.object(ih, "_jira_write") as write:
            ih.apply_sync(plan, delete_missing=False)
        write.assert_not_called()
        with mock.patch.object(ih, "_jira_write") as write:
            ih.apply_sync(plan, delete_missing=True)
        self.assertEqual(write.call_args.args[:2], ("DELETE", "issue/GIVA3-194/worklog/w8"))


class ApplySyncTest(unittest.TestCase):
    def test_create_and_update_calls(self):
        new, changed = qrow("1"), qrow("2", hours=2.0)
        plan = ih.plan_sync([new, changed], CONFIG, {"2": worklog_for(changed, hours=1.0)})
        with mock.patch.object(ih, "_jira_write") as write:
            ih.apply_sync(plan, delete_missing=False)
        calls = {c.args[:2]: c.args[2] for c in write.call_args_list}
        body = calls[("POST", "issue/GIVA3-194/worklog")]
        self.assertEqual(body["timeSpentSeconds"], 7200)
        self.assertEqual(body["started"], "2026-11-03T09:00:00.000+0100")
        self.assertTrue(body["comment"]["content"][0]["content"][0]["text"].endswith("Qics #1"))
        self.assertIn(("PUT", "issue/GIVA3-194/worklog/w2"), calls)

    def test_http_error_stops_with_exit(self):
        plan = ih.plan_sync([qrow("1")], CONFIG, {})
        with mock.patch.object(ih, "_jira_write", side_effect=ih.requests.RequestException("boom")), \
                redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            ih.apply_sync(plan, delete_missing=False)


def adf(text):
    return {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}]}


def stamp(i):
    return {"id": i, "started": "2026-11-03T09:00:00.000+0100", "timeSpentSeconds": 3600}


class FetchTest(unittest.TestCase):
    def test_non_qics_worklogs_are_ignored(self):
        page = {"total": 4, "worklogs": [
            {**stamp("10"), "comment": adf("Calculaties W37-2026 Tiago")},
            {**stamp("11"), "comment": adf("Jan: Work \u2014 Qics #1")},
            {**stamp("13"), "comment": adf("See Qics #123 for the old booking")},
            stamp("12"),
        ]}
        with mock.patch.object(ih.jira_smurf, "jira_get", return_value=page) as get:
            found, duplicates = ih.fetch_qics_worklogs(["GIVA3-194"])
        self.assertEqual(duplicates, [])
        self.assertEqual(list(found), ["1"])
        self.assertEqual(found["1"].hours, 1.0)
        self.assertEqual(found["1"].epic, "GIVA3-194")
        self.assertEqual(found["1"].comment, "Jan: Work \u2014 Qics #1")
        self.assertEqual(get.call_args.args[0], "issue/GIVA3-194/worklog")

    def test_marker_only_counts_at_the_end(self):
        page = {"total": 1, "worklogs": [{**stamp("10"), "comment": adf("Jan: redo Qics #123 entry \u2014 Qics #7")}]}
        with mock.patch.object(ih.jira_smurf, "jira_get", return_value=page):
            found, _ = ih.fetch_qics_worklogs(["GIVA3-194"])
        self.assertEqual(list(found), ["7"])

    def test_duplicate_markers_are_collected(self):
        pages = {"issue/GIVA3-194/worklog": {"total": 1, "worklogs": [{**stamp("10"), "comment": adf("Jan \u2014 Qics #1")}]},
                 "issue/GIVA3-195/worklog": {"total": 1, "worklogs": [{**stamp("20"), "comment": adf("Jan \u2014 Qics #1")}]}}
        with mock.patch.object(ih.jira_smurf, "jira_get", side_effect=lambda path, params=None: pages[path]):
            found, duplicates = ih.fetch_qics_worklogs(["GIVA3-194", "GIVA3-195"])
        self.assertEqual(found["1"].id, "10")
        self.assertEqual([(kept.id, extra.id, extra.epic) for kept, extra in duplicates], [("10", "20", "GIVA3-195")])

    def test_find_qics_issue_keys_paginates(self):
        calls = []

        def handler(path, params=None):
            calls.append((path, dict(params)))
            if "nextPageToken" not in params:
                return {"issues": [{"key": "GIVA3-194"}], "nextPageToken": "t2"}
            return {"issues": [{"key": "GIVA3-35"}]}
        with mock.patch.object(ih.jira_smurf, "jira_get", side_effect=handler):
            keys = ih.find_qics_issue_keys()
        self.assertEqual(keys, ["GIVA3-194", "GIVA3-35"])
        self.assertEqual(calls[0][0], "search/jql")
        self.assertEqual(calls[0][1]["jql"], 'worklogComment ~ "Qics"')
        self.assertEqual(calls[1][1]["nextPageToken"], "t2")


class DuplicatePlanTest(unittest.TestCase):
    def test_extra_copy_is_missing_and_reported(self):
        row = qrow("1")
        kept, extra = worklog_for(row, wid="w1"), worklog_for(row, epic="GIVA3-195", wid="w9")
        plan = ih.plan_sync([row], CONFIG, {"1": kept}, [(kept, extra)])
        self.assertEqual(plan.unchanged, [kept])
        self.assertEqual(plan.missing, [extra])
        out = StringIO()
        with redirect_stdout(out):
            ih.print_report(plan, applied=False)
        self.assertIn("duplicate Qics #1 on GIVA3-194 and GIVA3-195", out.getvalue())
        with mock.patch.object(ih, "_jira_write") as write:
            ih.apply_sync(plan, delete_missing=False)
        write.assert_not_called()
        with mock.patch.object(ih, "_jira_write") as write:
            ih.apply_sync(plan, delete_missing=True)
        self.assertEqual(write.call_args.args[:2], ("DELETE", "issue/GIVA3-195/worklog/w9"))

    def test_copy_on_mapped_epic_is_kept(self):
        row = qrow("1")
        first, on_epic = worklog_for(row, epic="GIVA3-100", wid="w1"), worklog_for(row, wid="w9")
        plan = ih.plan_sync([row], CONFIG, {"1": first}, [(first, on_epic)])
        self.assertEqual((plan.move, plan.unchanged, plan.missing), ([], [on_epic], [first]))
        self.assertEqual(plan.duplicates, [(on_epic, first)])


class ReportTest(unittest.TestCase):
    def test_report_lists_weeks_and_dry_run_hint(self):
        plan = ih.plan_sync([qrow("1", hours=4), qrow("2", hours=3, budget="Governance / Architecture")], CONFIG, {})
        out = StringIO()
        with redirect_stdout(out):
            ih.print_report(plan, applied=False)
        text = out.getvalue()
        self.assertIn("GIVA3-194", text)
        self.assertIn("W45-2026: 4 h", text)
        self.assertIn("budget Governance / Architecture", text)
        self.assertIn("Dry run: nothing was written to Jira. Run again with --apply to write.", text)

    def missing_plan(self):
        rows = [qrow("1", started=datetime(2026, 11, 3, 9, 0, tzinfo=AMS)),
                qrow("2", started=datetime(2026, 11, 10, 9, 0, tzinfo=AMS))]
        existing = {r.id: worklog_for(r) for r in rows}
        existing["8"] = worklog_for(qrow("8", started=datetime(2026, 11, 5, 9, 0, tzinfo=AMS), hours=1.5))
        return ih.plan_sync(rows, CONFIG, existing)

    def report(self, plan, applied, delete_missing):
        out = StringIO()
        with redirect_stdout(out):
            ih.print_report(plan, applied=applied, delete_missing=delete_missing)
        return out.getvalue()

    def test_missing_is_kept_without_delete_missing(self):
        for applied in (False, True):
            text = self.report(self.missing_plan(), applied, False)
            self.assertIn("1 missing in the export (1.5 h): kept (still counted in Jira); "
                          "run with --apply --delete-missing to remove", text)
            self.assertNotIn("deleted", text)

    def test_missing_is_deleted_with_delete_missing(self):
        text = self.report(self.missing_plan(), True, True)
        self.assertIn("1 missing in the export (1.5 h): deleted", text)
        self.assertNotIn("kept", text)


class MainTest(unittest.TestCase):
    def patch(self, name, **kwargs):
        patcher = mock.patch.object(ih, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_delete_missing_needs_apply(self):
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            ih.main(["x.xlsx", "--delete-missing"])

    def test_dry_run_never_writes(self):
        self.patch("load_hours_config", return_value=CONFIG)
        self.patch("read_qics_rows", return_value=[qrow("1")])
        self.patch("find_qics_issue_keys", return_value=[])
        self.patch("fetch_qics_worklogs", return_value=({}, []))
        apply = self.patch("apply_sync")
        write = self.patch("_jira_write")
        with redirect_stdout(StringIO()):
            ih.main(["x.xlsx"])
        apply.assert_not_called()
        write.assert_not_called()

    def test_worklog_on_unmapped_epic_is_moved_not_created(self):
        config = ih.HoursConfig(budgets={"Treinkoppeling": "GIVA3-195"}, start_date=date(2026, 11, 2))
        self.patch("load_hours_config", return_value=config)
        self.patch("read_qics_rows", return_value=[qrow("1")])
        fetched = []

        def handler(path, params=None):
            if path == "search/jql":
                return {"issues": [{"key": "GIVA3-194"}]}
            fetched.append(path)
            if path == "issue/GIVA3-194/worklog":
                return {"total": 1, "worklogs": [{"id": "w1", "started": "2026-11-03T09:00:00.000+0100",
                                                  "timeSpentSeconds": 7200, "comment": adf("Jan: Work \u2014 Qics #1")}]}
            return {"total": 0, "worklogs": []}
        get = mock.patch.object(ih.jira_smurf, "jira_get", side_effect=handler)
        self.addCleanup(get.stop)
        get.start()
        write = self.patch("_jira_write")
        with redirect_stdout(StringIO()):
            ih.main(["x.xlsx", "--apply"])
        self.assertEqual(sorted(fetched), ["issue/GIVA3-194/worklog", "issue/GIVA3-195/worklog"])
        self.assertEqual([c.args[:2] for c in write.call_args_list],
                         [("DELETE", "issue/GIVA3-194/worklog/w1"), ("POST", "issue/GIVA3-195/worklog")])


if __name__ == "__main__":
    unittest.main()
