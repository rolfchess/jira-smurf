# Importing hours from Qics

`import_hours.py` copies the hours of a Qics (time registration) export into Jira as worklogs on
epics. One Qics row becomes one worklog on the epic of its budget.

```
python3 import_hours.py Production-2026-12-04.xlsx --config hours.toml
```

## hours.toml

Copy `hours.example.toml` to `hours.toml` and adjust it.

```toml
start_date = "2026-11-02"

[budgets]
"Treinkoppeling" = "GIVA3-194"
"LASS" = "GIVA3-189"
```

- `[budgets]` maps the name of a Qics budget to an epic key. Rows of a budget that is not listed,
  such as `Governance / Architecture`, are skipped and shown in the report.
- `start_date` is the cut-off date. Rows dated before it are never imported. The default is
  `2026-11-02`: hours before that date were registered in Jira in another way, and importing them
  would count them twice.

## Dry run and --apply

Without `--apply` the script only reads from Jira. It prints, per epic, how many worklogs it would
create, update, move to another epic, leave alone, or find missing in the export, the hours per ISO
week (`W46-2026: 72 h`), and the hours it skipped and why.

With `--apply` it writes the changes. Worklogs are created and updated with the remaining estimate
left alone (`adjustEstimate=leave`). If Jira refuses a change, the script stops; what was done
stays done, and running it again continues.

## The Qics #ID marker

Every worklog the script writes ends its comment with `Qics #<ID>`, such as
`Jan: Work (Dev) — Qics #373742`. This marker is how a later run finds its own worklogs again, so
running the script twice does not create duplicates. Worklogs without the marker are never read,
changed or deleted.

A row that changed in Qics (hours, date, text) updates its worklog. A row whose budget now maps to
another epic is deleted from the old epic and created on the new one.

## --delete-missing

A worklog that has the marker but whose Qics ID is not in the export is reported as missing.
Only worklogs dated within the first and last date of the imported rows count, so an export of
one period does not remove the other periods. `--apply --delete-missing` deletes them; the option
does nothing without `--apply`.
