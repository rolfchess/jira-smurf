# Budget Charts and Qics Hours Import Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Import Qics hours into Jira as worklogs on epics with a separate script, and draw a budget chart per epic (Baseline, Spent, EAC per ISO week) below the Gantt chart.

**Architecture:** `import_hours.py` is a new standalone script that reads a Qics `.xlsx`, maps each row's Budget to an epic and syncs one Jira worklog per Qics row, keyed by a `Qics #<ID>` marker in the comment. `jira_smurf.py` gets three settings (`show_trend`, `show_budget`, `budget_statuses`), reads each epic's status, Original estimate and worklogs, computes weekly Spent/ETC/EAC from data it already fetches, and renders inline-SVG small multiples in the page, next to the existing trend chart.

**Tech Stack:** Python 3 (stdlib `unittest`, `zoneinfo`), `requests`, `python-dotenv`, `openpyxl` (new, for `.xlsx`), inline SVG/CSS/JS in the generated page.

**Spec:** `docs/superpowers/specs/2026-12-04-budget-charts-design.md`

## Global Constraints

- Tests use stdlib `unittest` in `tests/`; run with `python3 -m unittest discover -s tests -v`. No pytest (not installed, not a dependency).
- Tests never call Jira: they replace `jira_get`/`jira_post`/HTTP helpers with fakes, like `demo/demo.py` does.
- New dependency: `openpyxl` in `requirements.txt`, used only by `import_hours.py`.
- `import_hours.py` writes to Jira only with `--apply`; deletes only with `--apply --delete-missing`.
- Worklogs are created and updated with `adjustEstimate=leave`; `notifyUsers=false` is not used (needs admin).
- Marker format, exactly: `Qics #<ID>`, at the end of the worklog comment. Worklogs without this marker are never touched.
- Qics rows dated before `2026-11-02` are never imported (hours up to week 44 are already in Jira from `Calculaties`); the cut-off is `start_date` in `hours.toml`, default `"2026-11-02"`.
- Settings: `[visuals] show_trend = true`, `[visuals] show_budget = true`, top-level `budget_statuses = ["In Development"]` (case-insensitive match on the epic's Jira status).
- Chart colors: Baseline `#52514e` dashed, Spent `#2a78d6`, EAC `#eb6834` (validated with the dataviz palette script); light theme only.
- The page stays self-contained: no new JavaScript library.
- Code style follows `jira_smurf.py`: docstrings in plain sentences, `print(..., file=sys.stderr)` for messages, `sys.exit(1)` on config errors with an `Error: ...` line.
- Work on branch `budget-charts`, not on `main`.

## Review Focus

1. A Qics export run twice, or a second export overlapping the first, must not create a second worklog for any row → covered in Task 2 (`test_second_run_creates_nothing`).
2. A Qics row whose Budget is renamed or remapped to another epic must end up on exactly one epic → Task 2 (`test_row_moved_to_other_epic_is_deleted_and_recreated`).
3. A story that has no points must not add 40 h to past ETC, and the run must name it → Task 4 (`test_unestimated_story_counts_zero_and_is_reported`).
4. Epic worklogs must not change story progress or the velocity command → Task 4 (`test_epic_worklogs_do_not_change_story_progress`).
5. An export with a title row above the header, or another sheet name, must still be read; one without the needed columns must stop with a clear error → Task 1 (`test_reads_header_below_title_row`, `test_missing_column_is_an_error`).

---

### Task 0: Branch and test scaffolding

**Files:**
- Create: `tests/__init__.py` (empty), `tests/helpers.py`

**Interfaces:**
- Produces: `tests/helpers.py` sets `JIRA_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN`, `JIRA_PROJECT`, `JIRA_STORY_POINTS_FIELD=customfield_10016` in `os.environ` before importing, then exposes `js` (the `jira_smurf` module) and `write_toml(tmpdir, text) -> str` (path of a written file).

- [ ] **Step 1:** `git checkout -b budget-charts`
- [ ] **Step 2:** Create `tests/__init__.py` and `tests/helpers.py` as above. The env values match `demo/demo.py` so `.env` on the machine does not leak into tests (set them with `os.environ.update` before `import jira_smurf`).
- [ ] **Step 3:** Run `python3 -m unittest discover -s tests -v`. Expected: `Ran 0 tests`, `OK`.
- [ ] **Step 4:** Commit: `git add tests && git commit -m "Add unittest scaffolding"`

---

### Task 1: Read the Qics export and the budget mapping

**Files:**
- Create: `import_hours.py`, `hours.example.toml`
- Modify: `requirements.txt` (add `openpyxl`), `.gitignore` (add `hours.toml`)
- Test: `tests/test_import_hours.py`

**Interfaces:**
- Produces:
  - `QicsRow` — a `@dataclass(frozen=True)` with `id: str, employee: str, started: datetime` (timezone-aware, Europe/Amsterdam), `hours: float, budget: str, description: str, task: str`.
  - `read_qics_rows(path: str) -> list[QicsRow]` — scans every sheet for the first row that contains the cells `ID`, `Employee name`, `Date`, `Start time`, `Quantity`, `Budget`; reads the rows below it until the first row without an `ID`. `Description` and `Task` are optional columns (`""` when absent or empty). `Start time` may be a `timedelta`, a `time` or empty (then 09:00). Exits with `Error: no sheet in <path> has the columns ID, Employee name, Date, Start time, Quantity, Budget` when none matches.
  - `HoursConfig` — dataclass `budgets: dict[str, str]` (Qics budget name → epic key, uppercase), `start_date: date`.
  - `load_hours_config(path: str) -> HoursConfig` — TOML with `[budgets]` and optional `start_date = "YYYY-MM-DD"` (default `2026-11-02`). Exits with an `Error:` line for a missing file, a non-table `[budgets]`, an empty value, or a bad date.

- [ ] **Step 1: Write the failing tests** in `tests/test_import_hours.py`, building small `.xlsx` files with `openpyxl` in a `tempfile.TemporaryDirectory`:
  - `test_reads_rows`: header in row 1, two rows → two `QicsRow`s; `id == "373742"` (an int cell becomes a string), `started == datetime(2026, 11, 27, 9, 0, tzinfo=ZoneInfo("Europe/Amsterdam"))` from `Date=2026-11-27` + `Start time=timedelta(hours=9)`, `hours == 2.0`, `budget == "Treinkoppeling"`.
  - `test_reads_header_below_title_row`: row 1 is `["Production"]`, header in row 2, on a sheet named `Export` that is not the first sheet → rows found.
  - `test_missing_column_is_an_error`: no `Budget` column → `SystemExit`.
  - `test_empty_start_time_is_nine`: `Start time` empty → `started.hour == 9`.
  - `test_load_hours_config`: `[budgets]\n"Treinkoppeling" = "giva3-194"` → `budgets == {"Treinkoppeling": "GIVA3-194"}`, `start_date == date(2026, 11, 2)`.
  - `test_bad_hours_config_is_an_error`: `start_date = "next week"` → `SystemExit`.
- [ ] **Step 2:** Run `python3 -m unittest tests.test_import_hours -v`. Expected: FAIL (`ModuleNotFoundError: import_hours`).
- [ ] **Step 3:** Implement `QicsRow`, `read_qics_rows`, `HoursConfig`, `load_hours_config` in `import_hours.py`. Load TOML like `jira_smurf.py` does (`tomllib`, `tomli` fallback). Add `openpyxl` to `requirements.txt`, `hours.toml` to `.gitignore`. Write `hours.example.toml` with the seven mappings from the spec (`Vehicle Location Service`→`GIVA3-184`, `Treinkoppeling`→`GIVA3-194`, `VIS CAF Adapter`→`GIVA3-181`, `Vehicle Monitoring Agent`→`GIVA3-188`, `LASS`→`GIVA3-189`, `VIS FMS`→`GIVA3-183`, `VIS MVB`→`GIVA3-180`), `start_date = "2026-11-02"`, and a comment that unmapped budgets such as "Governance / Architecture" are skipped.
- [ ] **Step 4:** Run `python3 -m unittest tests.test_import_hours -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `git add import_hours.py hours.example.toml requirements.txt .gitignore tests/test_import_hours.py && git commit -m "Read Qics exports and the budget mapping"`

---

### Task 2: Sync Qics rows to Jira worklogs

**Files:**
- Modify: `import_hours.py`
- Test: `tests/test_import_hours.py`

**Interfaces:**
- Consumes: `QicsRow`, `HoursConfig`, `read_qics_rows`, `load_hours_config` (Task 1); `jira_smurf.jira_get`, `jira_smurf.jira_api_url`, `jira_smurf.JIRA_EMAIL`, `jira_smurf.JIRA_API_TOKEN`.
- Produces:
  - `Worklog` — dataclass `id: str, epic: str, started: datetime, hours: float, comment: str, qics_id: str`.
  - `comment_for(row: QicsRow) -> str` — `f"{row.employee}: {row.description}" + (f" ({row.task})" if row.task else "") + f" — Qics #{row.id}"`; when `description` is empty, just `f"{row.employee} — Qics #{row.id}"`.
  - `fetch_qics_worklogs(epics: list[str]) -> dict[str, Worklog]` — all worklogs of those epics whose comment contains `Qics #(\d+)`, keyed by Qics ID; paginates `issue/{epic}/worklog` (`startAt`, `maxResults=1000`); flattens ADF comments to text.
  - `SyncPlan` — dataclass with lists `create: list[tuple[str, QicsRow]]`, `update: list[tuple[Worklog, QicsRow]]`, `move: list[tuple[Worklog, str, QicsRow]]` (old worklog, new epic, row), `unchanged: list[Worklog]`, `missing: list[Worklog]`, and `skipped: dict[str, float]` (reason such as `"budget Governance / Architecture"`, `"before 2026-11-02"`, `"0 or negative hours"` → total hours).
  - `plan_sync(rows: list[QicsRow], config: HoursConfig, existing: dict[str, Worklog]) -> SyncPlan` — pure. A row is unchanged when epic, `started`, `hours` (to the second) and comment all match. `missing` = existing Qics worklogs whose ID is not in `rows` and whose `started` date is within the min–max date of the imported rows.
  - `apply_sync(plan: SyncPlan, delete_missing: bool) -> None` — creates (`POST issue/{epic}/worklog?adjustEstimate=leave`), updates (`PUT issue/{epic}/worklog/{id}?adjustEstimate=leave`), moves (DELETE on the old epic, then POST on the new), and deletes `missing` only when `delete_missing`. Stops at the first HTTP error with `Error: ...` and exits 1; everything before it stays done, and a rerun continues.
  - `print_report(plan: SyncPlan, applied: bool) -> None` — per epic: counts of create/update/move/unchanged/missing, and hours per ISO week (`W46-2026: 72 h`) of the rows that end up on that epic; then the skipped totals; then `Dry run: nothing was written to Jira. Run again with --apply to write.` when not applied.
  - `main(argv: list[str]) -> None` — `python import_hours.py EXPORT.xlsx [--config hours.toml] [--apply] [--delete-missing]`; `--delete-missing` without `--apply` is an error.

- [ ] **Step 1: Write the failing tests** (pure `plan_sync` plus `apply_sync` against a fake HTTP layer that records calls):
  - `test_new_rows_are_created`: 2 mapped rows, `existing={}` → `len(plan.create) == 2`.
  - `test_second_run_creates_nothing`: `existing` holds worklogs built from the same rows with `comment_for` → `plan.create == []`, `len(plan.unchanged) == 2`.
  - `test_changed_hours_are_updated`: existing worklog with 1.5 h, row with 2.0 h → one `update`.
  - `test_row_moved_to_other_epic_is_deleted_and_recreated`: existing worklog on `GIVA3-194`, row's budget now maps to `GIVA3-184` → one `move` with new epic `GIVA3-184`; `apply_sync` sends DELETE on `GIVA3-194` then POST on `GIVA3-184`.
  - `test_unmapped_budget_and_old_rows_are_skipped`: a `Governance / Architecture` row (3 h) and a mapped row dated `2026-10-30` (8 h) → `plan.skipped == {"budget Governance / Architecture": 3.0, "before 2026-11-02": 8.0}`, nothing created.
  - `test_missing_only_within_export_dates`: existing Qics worklogs dated inside and outside the export's date range, absent from the export → only the inside one is in `plan.missing`; `apply_sync(plan, delete_missing=False)` sends no DELETE.
  - `test_non_qics_worklogs_are_ignored`: `fetch_qics_worklogs` with a fake `jira_get` returning a `Calculaties W37-2026 Tiago` worklog and a `Qics #1` worklog → only `"1"` returned.
  - `test_delete_missing_needs_apply`: `main(["x.xlsx", "--delete-missing"])` → `SystemExit`.
- [ ] **Step 2:** Run `python3 -m unittest tests.test_import_hours -v`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement the interfaces above in `import_hours.py`. Jira `started` format: `%Y-%m-%dT%H:%M:%S.000%z`; time spent as `timeSpentSeconds = round(hours * 3600)`; comment as ADF `{"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": ...}]}]}`. PUT and DELETE use `requests` with `jira_smurf.jira_api_url()` and the same auth as `jira_smurf.jira_post`.
- [ ] **Step 4:** Run `python3 -m unittest tests.test_import_hours -v`. Expected: PASS.
- [ ] **Step 5:** Manual dry run against Jira (read-only): `python3 import_hours.py Production-2026-12-04.xlsx --config hours.example.toml`. Expected: no writes; report lists the seven epics with `create` counts, and `budget Governance / Architecture` among the skipped. Do **not** run `--apply`; the first real import is done with Hugo after review.
- [ ] **Step 6:** Document the script: new `documentation/hours-import.md` (what it does, `hours.toml`, dry run vs `--apply`, `--delete-missing`, the `Qics #ID` marker, the 2 November cut-off and why), a link from `README.md`, and a line in `CHANGES.md` under Added.
- [ ] **Step 7:** Commit: `git add import_hours.py tests/test_import_hours.py documentation/hours-import.md README.md CHANGES.md && git commit -m "Sync Qics hours to Jira worklogs on epics"`

---

### Task 3: Settings and epic fields in jira_smurf.py

**Files:**
- Modify: `jira_smurf.py` (`DEFAULT_VISUALS` ~line 577, `parse_visuals` ~line 584, `GanttConfig` ~line 225, `load_gantt_config` ~line 321, `fetch_epics` ~line 1094), `gantt.example.toml`, `documentation/configuration.md`, `demo/demo.py` (`fetch_epics` stub)
- Test: `tests/test_config.py`

**Interfaces:**
- Produces:
  - `DEFAULT_VISUALS` gains `"show_trend": True, "show_budget": True`; both validated as booleans in `parse_visuals` (add them to the existing boolean loop).
  - `GanttConfig.budget_statuses: tuple` — lowercase status names; parsed from top-level `budget_statuses`, default `("in development",)`; a non-list or a non-text entry is an `Error: 'budget_statuses' must be a list of Jira status names such as ["In Development"], got ...`.
  - `fetch_epics` also returns per epic `"status": str` (Jira status name, `""` if none) and `"original_estimate": float | None` (hours, from `timeoriginalestimate` seconds / 3600). Add `status,timeoriginalestimate` to its `fields`.

- [ ] **Step 1: Write the failing tests** in `tests/test_config.py` (minimal valid config: `start_date`, one `[team]` member, `[statuses]`, one `[epics.X-1]`):
  - `test_visual_defaults`: no `[visuals]` → `config.visuals["show_trend"] is True and config.visuals["show_budget"] is True`.
  - `test_show_trend_must_be_bool`: `show_trend = "no"` → `SystemExit`.
  - `test_budget_statuses_default_and_custom`: default `("in development",)`; `budget_statuses = ["Actief", "In Development"]` → `("actief", "in development")`.
  - `test_budget_statuses_must_be_list`: `budget_statuses = "In Development"` → `SystemExit`.
  - `test_fetch_epics_reads_status_and_estimate`: fake `js.jira_get` returning one issue with `status.name = "In Development"`, `timeoriginalestimate = 1980000` → `status == "In Development"`, `original_estimate == 550.0`.
- [ ] **Step 2:** Run `python3 -m unittest tests.test_config -v`. Expected: FAIL.
- [ ] **Step 3:** Implement the interfaces above. Update `demo/demo.py`'s `fetch_epics` stub to return `status` (`"In Development"` for SHOP-2 and SHOP-4, `"Done"` for SHOP-1, `"To Do"` for the others) and `original_estimate` (pick values around the epic's total points × velocity, one of them below it so a chart goes over baseline). Document `show_trend`, `show_budget` in the `[visuals]` part of `documentation/configuration.md` and `gantt.example.toml`, and `budget_statuses` in the plan-settings table.
- [ ] **Step 4:** Run `python3 -m unittest discover -s tests -v` and `python3 demo/demo.py >/dev/null`. Expected: all PASS; demo exits 0.
- [ ] **Step 5:** Commit: `git commit -am "Add show_trend, show_budget, budget_statuses and epic status and estimate"` (plus `git add tests/test_config.py`).

---

### Task 4: Weekly budget series

**Files:**
- Modify: `jira_smurf.py` (new functions near `trend_html`, call sites in `run_gantt`), `demo/demo.py`
- Test: `tests/test_budget.py`

**Interfaces:**
- Consumes: `fetch_epics` fields from Task 3; `work_dates`, `get_story_points_numeric`, `fetch_all_status_changes`, `PARALLEL_CALLS` (existing).
- Produces:
  - `fetch_epic_worklog_hours(epic_keys: list[str]) -> dict[str, dict[date, float]]` — per epic, hours of **all** its worklogs (Qics, Calculaties and others) summed per Monday of the ISO week of `started[:10]`; paginated like Task 2; `PARALLEL_CALLS` at a time; on a request error prints a `Warning:` and returns `{}` for that epic.
  - `budget_series(epic: dict, stories: list[dict], done_days: dict[str, date], worklog_hours: dict[date, float], velocity: float, today: date) -> dict` — `epic` is a `fetch_epics` entry; `stories` are Jira issue dicts of that epic; `done_days` = story key → day it became done (from `work_dates(...)[1]`; a done story without one counts as done on its created day). Returns `{"key", "name", "status", "baseline": float | None, "weeks": [date, ...], "spent": [float, ...], "eac": [float | None, ...], "unestimated": [story key, ...]}`.
    - Weeks: Mondays from the earliest of (first worklog week, first story created week) up to the Monday of `today`'s week; `[]` when neither exists.
    - `spent[i]` = cumulative worklog hours up to and including week `i`.
    - ETC of week `i` (end = Sunday of that week) = sum of `points × velocity` of stories created on or before that Sunday and not done on or before it; a story without points adds 0 and its key goes into `unestimated` (only if it is not done).
    - `eac[i] = spent[i] + etc[i]`, or `None` for weeks before the first week in which a story with points exists.
  - `run_gantt` builds `budget = [budget_series(...) for each key in config.epics]` (skipping keys missing from `epics_info`), fetching status changes for **all** stories of those epics (extend the existing `fetch_all_status_changes` call; do not fetch twice), and prints `Warning: N open stories of charted epics have no estimate, so the budget charts count them as 0 hours: KEY, KEY, ...` for epics whose status is in `config.budget_statuses`. It passes `budget` to `write_gantt_html` as a new keyword `budget=()` (rendered in Task 5). Skip all of this when `config.visuals["show_budget"]` is false.

- [ ] **Step 1: Write the failing tests** in `tests/test_budget.py` with hand-built issue dicts (fields `created`, `status.name`, `customfield_10016`):
  - `test_spent_is_cumulative_per_week`: worklogs `{Mon W45: 10, Mon W47: 5}`, `today` in W47 → weeks W45..W47, `spent == [10, 10, 15]`.
  - `test_etc_drops_when_story_is_done`: worklogs `{Mon W45: 4, Mon W46: 8}`, stories A (8 pts, created Mon W45, done Wed W46) and B (16 pts, created Mon W45, open), velocity 1, `today` in W47 → `spent == [4, 12, 12]`, `eac == [28, 28, 28]` (ETC 24, 16, 16).
  - `test_eac_starts_at_first_estimated_story`: worklogs from W44, first story with points created W46 → `eac[0:2] == [None, None]`.
  - `test_unestimated_story_counts_zero_and_is_reported`: open story without points → contributes 0, its key in `unestimated`; a done story without points is not in `unestimated`.
  - `test_epic_without_data_has_no_weeks`: no worklogs, no stories → `weeks == []`.
  - `test_epic_worklogs_do_not_change_story_progress`: `story_progress` of a story with `aggregatetimespent=None` is unchanged when its epic has worklogs (guards that epic time is never read as story time; `story_progress` reads only the story's own fields).
- [ ] **Step 2:** Run `python3 -m unittest tests.test_budget -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `fetch_epic_worklog_hours` and `budget_series` in `jira_smurf.py`, and the `run_gantt` wiring. In `demo/demo.py`, stub `js.fetch_epic_worklog_hours` with made-up weekly hours for each demo epic, consistent with its stories' dates.
- [ ] **Step 4:** Run `python3 -m unittest discover -s tests -v` and `python3 demo/demo.py >/dev/null`. Expected: PASS; demo exits 0.
- [ ] **Step 5:** Commit: `git commit -am "Compute weekly Spent, ETC and EAC per epic"` (plus `git add tests/test_budget.py`).

---

### Task 5: Budget charts in the page

**Files:**
- Modify: `jira_smurf.py` (new `budget_html` near `trend_html`; `write_gantt_html` signature ~line 1922, the `{trend}` placement ~line 2669, CSS block, `applyFilters` ~line 3374), `documentation/gantt-chart.md`, `CHANGES.md`, `README.md` screenshot only if the demo screenshot changes
- Test: `tests/test_budget.py`

**Interfaces:**
- Consumes: the `budget` list from Task 4; `config.budget_statuses`; `visuals["show_trend"]`, `visuals["show_budget"]`.
- Produces:
  - `budget_html(series: list[dict], active_statuses: tuple) -> str` — `""` when no series has weeks. Otherwise `<div id="budget"><h3>Budget per epic</h3>` + a legend (Baseline dashed, Spent, EAC) + `<div class="budget-grid">` with one `<div class="budget-card" data-active="1|0">` per series with weeks; `data-active="1"` when `series["status"].lower()` is in `active_statuses`. Each card: title `name` + muted `key`, a line `Baseline 550 h · Spent 107 h · EAC 411 h` (Baseline `–` when `None`), and an inline SVG (viewBox about 300×170): y axis from 0 to 1.1 × max(baseline, max EAC, max spent) with 4–5 gridlines, x labels `W45`, dashed baseline line, Spent and EAC polylines with 3px dots (EAC skips `None` weeks), a dotted vertical line at the last week, and per week an invisible full-height `<rect>` with `<title>W47-2026: Baseline 550 h, Spent 72 h, EAC 400 h</title>` for the hover.
  - `below_chart_html(trend: str, budget: str, visuals: dict) -> str` — trend (when `visuals["show_trend"]`) followed by budget (when `visuals["show_budget"]`); replaces `{trend}` in the page template.
  - `write_gantt_html(..., budget=(), budget_statuses=("in development",))` — builds `budget_html(budget, budget_statuses)` and places it with `below_chart_html`.
  - JS: in `applyFilters`, after `hideDone` is set: every `.budget-card` is shown when `!hideDone` or `data-active == "1"`; the `#budget` block is hidden when no card is visible.
  - CSS: `.budget-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 14px; }` and card styling matching `#trend` (same background and border colors).

- [ ] **Step 1: Write the failing tests** in `tests/test_budget.py`:
  - `test_budget_html_marks_active_cards`: two series, statuses `"In Development"` and `"Done"`, `active_statuses=("in development",)` → one `data-active="1"` and one `data-active="0"`.
  - `test_budget_html_empty_without_weeks`: series with `weeks == []` only → `""`.
  - `test_budget_html_skips_missing_eac_points`: `eac == [None, 30.0]` → the `points` attribute of the EAC polyline holds one coordinate pair, and the first week's `<title>` contains `EAC –`.
  - `test_budget_html_escapes_names`: epic name `A & <B>` → `A &amp; &lt;B&gt;` in the output.
  - `test_below_chart_follows_settings`: `below_chart_html("<div id=\"trend\"></div>", "<div id=\"budget\"></div>", visuals)` returns both in that order with the defaults, only the budget block with `show_trend = False`, only the trend block with `show_budget = False`.
- [ ] **Step 2:** Run `python3 -m unittest tests.test_budget -v`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement `budget_html`, `below_chart_html`, the `write_gantt_html` parameters, CSS and the `applyFilters` change; pass `budget` and `config.budget_statuses` from `run_gantt`. Escape names with `html.escape`.
- [ ] **Step 4:** Run `python3 -m unittest discover -s tests -v`. Expected: PASS.
- [ ] **Step 5:** Visual check: `python3 demo/demo.py && open demo/plannings/gantt.html`. Expected: below the trend chart a "Budget per epic" grid with the two In Development demo epics; checking "Show done stories" shows all demo epics; hovering a week shows its three values; no console errors. Take a screenshot if Playwright is available, otherwise ask Hugo to look.
- [ ] **Step 6:** Real-data check (read-only): `python3 jira_smurf.py gantt` with Hugo's `gantt.toml`. Expected: charts for GIVA3-184 and GIVA3-183; Spent per week for GIVA3-184 equals the Calculaties worklogs (W43: 24, W44: 16 → cumulative 24, 40) plus nothing after W44 until the Qics import is applied; the warning lists the open stories without points.
- [ ] **Step 7:** Docs: describe the budget section in `documentation/gantt-chart.md` (what the three lines mean, the Show done stories behavior, `budget_statuses`, `show_trend`, `show_budget`, where Spent comes from), and add `CHANGES.md` lines under Added.
- [ ] **Step 8:** Commit: `git commit -am "Draw budget charts per epic below the Gantt chart"`

---

### Task 6: First real import with Hugo

**Files:** none (operational)

- [ ] **Step 1:** Hugo copies `hours.example.toml` to `hours.toml` and checks the mapping.
- [ ] **Step 2:** Dry run on his newest export: `python3 import_hours.py <export>.xlsx`. Review the report with Hugo.
- [ ] **Step 3:** With Hugo's explicit go-ahead, apply for one epic first: a `hours.toml` copy with only `GIVA3-184`, `--apply`, then read its worklogs back and compare hours per week with the export.
- [ ] **Step 4:** With Hugo's go-ahead, `--apply` with the full mapping; then a second dry run must report `0 create, 0 update, 0 move`.
- [ ] **Step 5:** Refresh the chart and compare Spent per epic and week with the Qics rows.
