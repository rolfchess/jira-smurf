#!/usr/bin/env python3
"""Sync Qics (time registration) hours into Jira worklogs."""
import argparse
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import openpyxl
import requests

import jira_smurf

try:
    import tomllib
except ImportError:  # Python < 3.11
    import tomli as tomllib

TIMEZONE = ZoneInfo("Europe/Amsterdam")
DEFAULT_START_DATE = "2026-11-02"
JIRA_STARTED_FORMAT = "%Y-%m-%dT%H:%M:%S.000%z"
QICS_MARKER = re.compile(r"Qics #(\d+)\s*$")
QICS_JQL = 'worklogComment ~ "Qics"'
REQUIRED_COLUMNS = ["ID", "Employee name", "Date", "Start time", "Quantity", "Budget"]


@dataclass(frozen=True)
class QicsRow:
    """One time registration line from a Qics export."""
    id: str
    employee: str
    started: datetime
    hours: float
    budget: str
    description: str
    task: str


@dataclass
class HoursConfig:
    """Settings from hours.toml: budget-to-epic mapping and the import cut-off date."""
    budgets: dict
    start_date: date


def _text(value):
    """Return a cell value as a stripped string, empty for None."""
    return "" if value is None else str(value).strip()


def _id_text(value):
    """Return an ID cell as a string, without a trailing .0 for numbers."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return _text(value)


def _started(day, start):
    """Combine a Date cell and a Start time cell into a timezone-aware datetime (default 09:00)."""
    if isinstance(day, datetime):
        day = day.date()
    if isinstance(start, timedelta):
        clock = (datetime.min + start).time()
    elif isinstance(start, time):
        clock = start
    else:
        clock = time(9, 0)
    return datetime.combine(day, clock, tzinfo=TIMEZONE)


def read_qics_rows(path):
    """Read all time registration rows from a Qics xlsx export.

    Every sheet is scanned for the header row; the rows below it are read until
    the first row without an ID.
    """
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            rows = ws.iter_rows(values_only=True)
            for row in rows:
                cells = [_text(c) for c in row]
                if all(col in cells for col in REQUIRED_COLUMNS):
                    index = {name: cells.index(name) for name in cells if name}
                    return _read_rows_below(rows, index)
    finally:
        wb.close()
    print(f"Error: no sheet in {path} has the columns {', '.join(REQUIRED_COLUMNS)}", file=sys.stderr)
    sys.exit(1)


def _read_rows_below(rows, index):
    """Read data rows from an iterator positioned after the header row."""
    def cell(row, name):
        i = index.get(name)
        return row[i] if i is not None and i < len(row) else None

    result = []
    for row in rows:
        row_id = _id_text(cell(row, "ID"))
        if not row_id:
            break
        result.append(QicsRow(
            id=row_id,
            employee=_text(cell(row, "Employee name")),
            started=_started(cell(row, "Date"), cell(row, "Start time")),
            hours=float(cell(row, "Quantity") or 0),
            budget=_text(cell(row, "Budget")),
            description=_text(cell(row, "Description")),
            task=_text(cell(row, "Task")),
        ))
    return result


def load_hours_config(path="hours.toml"):
    """Parse and validate hours.toml."""
    try:
        with open(path, "rb") as f:
            raw = tomllib.load(f)
    except FileNotFoundError:
        print(f"Error: {path} not found. Copy hours.example.toml and adjust the [budgets] section.", file=sys.stderr)
        sys.exit(1)

    start_str = raw.get("start_date", DEFAULT_START_DATE)
    try:
        start = date.fromisoformat(start_str)
    except (ValueError, TypeError):
        print(f"Error: 'start_date' must be YYYY-MM-DD, got '{start_str}'", file=sys.stderr)
        sys.exit(1)

    raw_budgets = raw.get("budgets", {})
    if not isinstance(raw_budgets, dict):
        print(f"Error: [budgets] in {path} must be a table of \"Qics budget\" = \"EPIC-KEY\"", file=sys.stderr)
        sys.exit(1)
    budgets = {}
    for name, key in raw_budgets.items():
        if not isinstance(key, str) or not key.strip():
            print(f"Error: budget '{name}' in {path} needs an epic key, e.g. \"{name}\" = \"PROJ-123\"", file=sys.stderr)
            sys.exit(1)
        budgets[name] = key.strip().upper()
    return HoursConfig(budgets=budgets, start_date=start)


@dataclass
class Worklog:
    """A Jira worklog that carries a Qics marker in its comment."""
    id: str
    epic: str
    started: datetime
    hours: float
    comment: str
    qics_id: str


@dataclass
class SyncPlan:
    """What a sync would do: rows to create, update or move, and worklogs that stay or are missing.

    missing also holds the extra copies of a duplicated Qics ID; duplicates lists them as
    (kept worklog, extra worklog) for the report.
    """
    create: list = field(default_factory=list)      # (epic, row)
    update: list = field(default_factory=list)      # (worklog, row)
    move: list = field(default_factory=list)        # (old worklog, new epic, row)
    unchanged: list = field(default_factory=list)   # worklogs
    missing: list = field(default_factory=list)     # worklogs
    skipped: dict = field(default_factory=dict)     # reason -> total hours
    duplicates: list = field(default_factory=list)  # (kept worklog, extra worklog)


def comment_for(row):
    """Return the worklog comment for a Qics row; it ends with the Qics #ID marker."""
    if not row.description:
        return f"{row.employee} \u2014 Qics #{row.id}"
    task = f" ({row.task})" if row.task else ""
    return f"{row.employee}: {row.description}{task} \u2014 Qics #{row.id}"


def _adf_text(node):
    """Flatten an Atlassian Document Format comment to plain text."""
    if not isinstance(node, dict):
        return ""
    if node.get("type") == "text":
        return node.get("text", "")
    parts = [_adf_text(child) for child in node.get("content", [])]
    return "\n".join(parts) if node.get("type") == "doc" else "".join(parts)


def find_qics_issue_keys():
    """Return the keys of all issues with a worklog whose comment mentions Qics.

    These include epics that are no longer in [budgets], so worklogs of a remapped budget are found.
    """
    keys = []
    next_page_token = None
    while True:
        params = {"jql": QICS_JQL, "fields": "key", "maxResults": jira_smurf.PAGE_SIZE}
        if next_page_token:
            params["nextPageToken"] = next_page_token
        data = jira_smurf.jira_get("search/jql", params)
        keys.extend(issue["key"] for issue in data.get("issues", []))
        next_page_token = data.get("nextPageToken")
        if not next_page_token:
            break
    return keys


def fetch_qics_worklogs(epics):
    """Fetch the worklogs of the issues whose comment ends with a Qics #ID marker.

    Returns ({Qics ID: worklog}, duplicates). When two worklogs carry the same Qics ID, the first
    one found is kept and duplicates lists (kept worklog, extra worklog) for every other copy.
    """
    found = {}
    duplicates = []
    for epic in epics:
        start_at = 0
        while True:
            page = jira_smurf.jira_get(f"issue/{epic}/worklog", {"startAt": start_at, "maxResults": 1000})
            worklogs = page.get("worklogs", [])
            for w in worklogs:
                comment = _adf_text(w.get("comment"))
                match = QICS_MARKER.search(comment)
                if match:
                    worklog = Worklog(
                        id=str(w["id"]), epic=epic,
                        started=datetime.strptime(w["started"], JIRA_STARTED_FORMAT),
                        hours=w["timeSpentSeconds"] / 3600, comment=comment, qics_id=match.group(1))
                    if worklog.qics_id in found:
                        duplicates.append((found[worklog.qics_id], worklog))
                    else:
                        found[worklog.qics_id] = worklog
            start_at += len(worklogs)
            if not worklogs or start_at >= page.get("total", 0):
                break
    return found, duplicates


def plan_sync(rows, config, existing, duplicates=()):
    """Compare Qics rows with the existing Qics worklogs and return what has to change.

    duplicates is the list from fetch_qics_worklogs; the extra copies count as missing. When a copy
    is already on the epic its row maps to, that copy is kept instead of the first one found.
    """
    plan = SyncPlan()
    existing = dict(existing)
    extras = defaultdict(list)
    for kept, extra in duplicates:
        extras[kept.qics_id].append(extra)
    imported = []

    def skip(reason, row):
        plan.skipped[reason] = plan.skipped.get(reason, 0.0) + row.hours

    for row in rows:
        if row.started.date() < config.start_date:
            skip(f"before {config.start_date.isoformat()}", row)
        elif row.hours <= 0:
            skip("0 or negative hours", row)
        elif row.budget not in config.budgets:
            skip(f"budget {row.budget}", row)
        else:
            imported.append(row)

    for row in imported:
        epic = config.budgets[row.budget]
        old = existing.get(row.id)
        if old is not None and old.epic != epic:
            on_epic = next((w for w in extras[row.id] if w.epic == epic), None)
            if on_epic is not None:
                extras[row.id] = [old if w is on_epic else w for w in extras[row.id]]
                existing[row.id] = old = on_epic
        if old is None:
            plan.create.append((epic, row))
        elif old.epic != epic:
            plan.move.append((old, epic, row))
        elif (old.started == row.started and round(old.hours * 3600) == round(row.hours * 3600)
              and old.comment == comment_for(row)):
            plan.unchanged.append(old)
        else:
            plan.update.append((old, row))

    if imported:
        first = min(r.started.date() for r in imported)
        last = max(r.started.date() for r in imported)
        ids = {r.id for r in imported}
        for qics_id, w in existing.items():
            if qics_id not in ids and first <= w.started.astimezone(TIMEZONE).date() <= last:
                plan.missing.append(w)
    for qics_id, copies in extras.items():
        for extra in copies:
            plan.duplicates.append((existing[qics_id], extra))
            plan.missing.append(extra)
    return plan


def _jira_write(method, path, body=None, params=None):
    """Send a POST, PUT or DELETE request to the Jira REST API."""
    url = f"{jira_smurf.jira_api_url()}/rest/api/3/{path}"
    resp = requests.request(method, url, json=body, params=params,
                            auth=(jira_smurf.JIRA_EMAIL, jira_smurf.JIRA_API_TOKEN), timeout=60)
    resp.raise_for_status()


def _worklog_body(row):
    """Return the Jira request body for a Qics row."""
    return {
        "started": row.started.strftime(JIRA_STARTED_FORMAT),
        "timeSpentSeconds": round(row.hours * 3600),
        "comment": {"type": "doc", "version": 1, "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": comment_for(row)}]}]},
    }


def apply_sync(plan, delete_missing):
    """Write the plan to Jira, stopping at the first error; a rerun continues where this stopped."""
    leave = {"adjustEstimate": "leave"}
    try:
        for epic, row in plan.create:
            _jira_write("POST", f"issue/{epic}/worklog", _worklog_body(row), leave)
        for old, row in plan.update:
            _jira_write("PUT", f"issue/{old.epic}/worklog/{old.id}", _worklog_body(row), leave)
        for old, epic, row in plan.move:
            _jira_write("DELETE", f"issue/{old.epic}/worklog/{old.id}", None, leave)
            _jira_write("POST", f"issue/{epic}/worklog", _worklog_body(row), leave)
        if delete_missing:
            for w in plan.missing:
                _jira_write("DELETE", f"issue/{w.epic}/worklog/{w.id}", None, leave)
    except requests.RequestException as e:
        print(f"Error: Jira refused a worklog change: {e}. Everything before it is done; run again to continue.",
              file=sys.stderr)
        sys.exit(1)


def print_report(plan, applied, delete_missing=False):
    """Print per epic what is done, the missing worklogs, the hours per week, duplicates and skipped totals."""
    epics = defaultdict(lambda: {"create": 0, "update": 0, "move": 0, "unchanged": 0, "missing": 0,
                                 "missing_hours": 0.0})
    weeks = defaultdict(lambda: defaultdict(float))

    def week_hours(epic, started, hours):
        iso = started.astimezone(TIMEZONE).isocalendar()
        weeks[epic][f"W{iso.week:02d}-{iso.year}"] += hours

    for epic, row in plan.create:
        epics[epic]["create"] += 1
        week_hours(epic, row.started, row.hours)
    for old, row in plan.update:
        epics[old.epic]["update"] += 1
        week_hours(old.epic, row.started, row.hours)
    for old, epic, row in plan.move:
        epics[epic]["move"] += 1
        week_hours(epic, row.started, row.hours)
    for w in plan.unchanged:
        epics[w.epic]["unchanged"] += 1
        week_hours(w.epic, w.started, w.hours)
    for w in plan.missing:
        epics[w.epic]["missing"] += 1
        epics[w.epic]["missing_hours"] += w.hours

    verb = "Done" if applied else "Planned"
    if applied and delete_missing:
        missing_fate = "deleted"
    else:
        missing_fate = "kept (still counted in Jira); run with --apply --delete-missing to remove"
    for epic in sorted(epics):
        c = epics[epic]
        print(f"{epic}: {verb} {c['create']} create, {c['update']} update, {c['move']} move, "
              f"{c['unchanged']} unchanged")
        if c["missing"]:
            print(f"  {c['missing']} missing in the export ({c['missing_hours']:g} h): {missing_fate}")
        for week in sorted(weeks[epic], key=lambda k: (k[-4:], k[:3])):
            print(f"  {week}: {weeks[epic][week]:g} h")
    if plan.duplicates:
        print("Duplicates (the extra copy counts as missing):")
        for kept, extra in plan.duplicates:
            print(f"  duplicate Qics #{kept.qics_id} on {kept.epic} and {extra.epic}")
    if plan.skipped:
        print("Skipped:")
        for reason, hours in plan.skipped.items():
            print(f"  {reason}: {hours:g} h")
    if not applied:
        print("Dry run: nothing was written to Jira. Run again with --apply to write.")


def main(argv):
    """Read a Qics export and show, or with --apply write, the worklog changes on the epics."""
    parser = argparse.ArgumentParser(description="Sync Qics hours to Jira worklogs on epics.")
    parser.add_argument("export", help="Qics xlsx export")
    parser.add_argument("--config", default="hours.toml", help="hours.toml (default: hours.toml)")
    parser.add_argument("--apply", action="store_true", help="write to Jira; without it nothing is changed")
    parser.add_argument("--delete-missing", action="store_true",
                        help="with --apply: delete worklogs that are no longer in the export")
    args = parser.parse_args(argv)
    if args.delete_missing and not args.apply:
        print("Error: --delete-missing only works together with --apply", file=sys.stderr)
        sys.exit(1)

    config = load_hours_config(args.config)
    rows = read_qics_rows(args.export)
    try:
        keys = sorted(set(config.budgets.values()) | set(find_qics_issue_keys()))
        existing, duplicates = fetch_qics_worklogs(keys)
    except requests.RequestException as e:
        print(f"Error: could not read worklogs from Jira: {e}", file=sys.stderr)
        sys.exit(1)
    plan = plan_sync(rows, config, existing, duplicates)
    if args.apply:
        apply_sync(plan, args.delete_missing)
    print_report(plan, applied=args.apply, delete_missing=args.delete_missing)


if __name__ == "__main__":
    main(sys.argv[1:])
