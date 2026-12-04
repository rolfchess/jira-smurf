#!/usr/bin/env python3
"""Sync Qics (time registration) hours into Jira worklogs."""
import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import openpyxl

try:
    import tomllib
except ImportError:  # Python < 3.11
    import tomli as tomllib

TIMEZONE = ZoneInfo("Europe/Amsterdam")
DEFAULT_START_DATE = "2026-11-02"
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
