# Budget charts and Qics hours import — design

Date: 2026-12-04. Status: reviewed, waiting for Hugo's approval.

## Why

The project lead (Hugo) reports on the GIVA 3.0 development budget per epic. Today that report is the
spreadsheet `Rapportage_budget_GIVA_3_ontwikkeling_Ximedes_2026_11_30.xlsx`: its `Charts` sheet has one
line chart per epic (Baseline, Cumulative hours spent, EAC per ISO week), fed by hand from the `Calculaties`
sheet, a Qics time export (`Production` sheet) and the story estimates (`ETC` sheet).

The questions the charts answer:

1. **Is the EAC (estimate at completion) moving away from the baseline?**
2. **Is the cumulative effort spent gradually moving towards the EAC?**

The goal is to stop maintaining this by hand: the hours go into Jira, and jira-smurf draws the charts.

## What was already done in Jira (2026-12-04)

- Every epic in `gantt.toml` has its **Original estimate** set to the budget from the `Rapportage` sheet:
  SDS + Herijking for open epics, the SDS column for finished epics. This is the **baseline**.
- Stories carry their estimate in hours in **Story Points** (`customfield_10005`), with `velocity = 1.0`.
  Unstarted epics have a "Write SDS for …" story and a "Placeholder implementation for …" story whose
  points add up to the Original estimate.
- Hours before November 2026 are booked once, by hand, as worklogs on the epics: one per person per week
  from the `Calculaties` sheet (weeks 32–44, 1,699 h, comment marker `Calculaties W<week>-2026 <person>`;
  list in `plannings/worklogs-calculaties-2026-12-04.csv`). AIS (GIVA3-35, 370 h) and Timetable
  (GIVA3-64, 290 h) have one lump-sum worklog each from September. `import_hours.py` handles only
  Qics rows from November on and must leave other worklogs alone.

## Parts

### Part 1 — `import_hours.py`: Qics export → Jira worklogs on epics

A **separate script** in this repo (not a subcommand of `jira_smurf.py`). It may import shared helpers
(Jira login from `.env`, `jira_get`/`jira_post`) from `jira_smurf.py`.

**Input.** An `.xlsx` exported from Qics with the same columns as the `Production` sheet: a title row,
then a header row with at least `ID`, `Employee name`, `Date`, `Start time`, `Quantity`, `Budget`,
`Description`, `Task`. The sheet name and header row position may differ per export; the script finds
the header row by its column names.

**History starts in November 2026.** The epics exist as budgets in Qics only from November 2026. Hours
before that cannot be matched to an epic and are not imported: their rows have no mapped budget and are
skipped like any other unmapped budget. As a consequence, Spent for epics that started earlier (such as
VIS FMS) only counts hours from November on.

**Mapping.** A small TOML file (`hours.toml`, gitignored, with a checked-in `hours.example.toml`) maps a
Qics `Budget` name to an epic key:

```toml
[budgets]
"Vehicle Location Service" = "GIVA3-184"
"Treinkoppeling" = "GIVA3-194"
```

Rows whose budget is not mapped (such as "Governance / Architecture") are skipped and reported with
their total hours per budget.

**Governance is not booked.** Governance and architecture hours (including all hours of Hugo Witsel and
Kay Kreuning) are on the Qics budget "Governance / Architecture". It has no epic in `hours.toml`, so its
rows are skipped like any other unmapped budget. No per-employee setting is needed.

**Rows.** Every row is imported, whatever its `State`. One Qics row = one Jira worklog on the mapped epic:

- started = `Date` + `Start time` (Europe/Amsterdam), time spent = `Quantity` hours
- comment = employee name, Qics description and task, and a marker `Qics #<ID>`
- the author is whoever owns the API token (Hugo). This is accepted; the employee name is in the comment.

**Idempotent sync.** Before writing, the script reads the existing worklogs of every mapped epic and
indexes them by their `Qics #<ID>` marker.

- ID not in Jira → create
- ID in Jira with a different epic, hours, date or comment → update (or delete + create on the right epic)
- ID in Jira and unchanged → skip
- marker in Jira but not in the export, with a date inside the export's date range → report;
  delete only with `--delete-missing`

**Safety.** Dry run by default: print per epic how many worklogs would be created, updated, skipped and
deleted, with hours per ISO week. Write to Jira only with `--apply`. Worklogs are created without
adjusting the remaining estimate (`adjustEstimate=leave`). `notifyUsers=false` needs admin rights, so it
is not used.

**Dependency.** Reading `.xlsx` needs `openpyxl`; add it to `requirements.txt`.

### Part 2 — budget charts in the Gantt page

**Placement.** Below the Gantt chart, where "Planned end date per run" (the milestone trend chart and
its table) is shown now. Two settings under `[visuals]` in `gantt.toml`:

- `show_trend = true` (default) — `false` hides the trend chart and its table
- `show_budget = true` (default) — `false` hides the budget charts

When both are on, trend first, budget below it.

**Which epics.** A new top-level setting `budget_statuses`, a list of Jira epic status names, default
`["In Development"]`. By default only epics in `gantt.toml` whose current status is in that list get a
chart. (Today that is Vehicle Location Service and VIS FMS.)

**"Show done stories" shows all epics.** When the existing "Show done stories" checkbox of the page is
checked, the budget section shows a chart for every epic in `gantt.toml`, not only those in
`budget_statuses`. So the page carries the chart data of all epics, and the checkbox toggles which ones
are visible, without a new run.

**The chart (option A from the mockup, chosen by Hugo).** A grid of small line charts, one per epic,
each titled with the epic name and key and a line with the current Baseline, Spent and EAC in hours.
X axis: ISO weeks. Y axis: hours, starting at 0. Three lines:

| Line | Style | Value per week |
|---|---|---|
| Baseline | dashed, neutral | the epic's Original estimate (`timeoriginalestimate`) as it is now, a flat line |
| Spent (cumulative) | solid, blue | sum of the epic's worklog hours with a start date up to the end of that week |
| EAC | solid, orange | Spent of that week + ETC of that week |

**ETC of a week** = the sum of the current estimates (Story Points × velocity) of the epic's stories
that existed at the end of that week and were not Done at the end of that week. *(Builder's call, agreed
direction from Hugo: a story without points counts as 0 here, not as `default_hours`, and the run prints a
warning listing those stories of charted epics. Hugo will add the missing estimates of earlier epics
later.)*

**Where EAC starts.** *(Builder's call.)* The EAC line starts in the first week in which the epic has at
least one story with an estimate. Before that there is no EAC point, rather than a dip to Spent. Done = the status maps to progress 100 in `[statuses]`. The moment a story became Done
comes from its Jira changelog (the tool already reads changelogs). This rule matches the `ETC` sheet, so
history appears at once, without waiting for chart runs.

A dotted vertical line marks the current week. Hovering a week shows the three values for that week.
The page has no dark theme, so the charts use light colors like the trend chart *(builder's call)*. The
lines are told apart by color and by legend/dash style, not by color alone.

The budget charts do not need saved runs, so they appear even when the trend chart does not (fewer than
two snapshots).

**Worklogs on epics must not count as story progress.** `progress_from_time_spent` uses time logged on
stories; epic worklogs must not change story progress.

**Offline.** The page stays self-contained: inline SVG drawn like the existing trend chart, no new
JavaScript library.

### Part 3 — docs and checks

- README and `documentation/` describe `import_hours.py`, `hours.toml`, `show_trend`, `show_budget`
  and `budget_statuses`; `gantt.example.toml`, `hours.example.toml` and `CHANGES.md` updated.
- The demo (`demo/demo.py`) gets made-up worklogs so the budget charts show without Jira.
- Check against the source *(builder's call)*: Spent per epic and week must equal the sum of the Qics
  `Quantity` of the imported rows (mapped budget) for that epic and week. The hand-typed
  weeks in `Calculaties` are not the reference.
- The first real import runs on one epic first, after Hugo confirms.

## Non-goals

- No straight-line EAC forecast (the older formula some spreadsheet charts use). EAC is always Spent + ETC.
- The gantt tool does not read the Qics file; Jira is the only source for the charts.
- No logging of hours on stories; only on epics.
- No import of hours before November 2026, and no opening balance for hours spent before then.
- No changes to the Remaining estimate field in Jira.
- The baseline is not historical: a changed Original estimate redraws the whole flat line.

## Anti-goals

- Importing hours twice (double counting) — the `Qics #ID` marker exists to prevent it.
- Writing to Jira without an explicit `--apply`.
- Epic worklogs leaking into story progress or the velocity measurement.

## Left to the builder

Decided by the builder in review (marked above): stories without points count 0 in ETC with a warning;
EAC starts at the first estimated story; light colors only; Spent checked against Qics rows;
`budget_statuses` at top level.

- Function and module layout, how worklogs are fetched (per epic, paginated).
- Exact chart size, number of columns in the grid, tooltip styling.
- The x axis range: decided by Hugo after the first import — from the first week with booked hours (worklogs)
  up to the current week; an epic without booked hours has no chart. (Was: first worklog or created story
  up to the current week.)
