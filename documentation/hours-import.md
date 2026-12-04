# Importing hours from Qics

`import_hours.py` copies the hours of a Qics (time registration) export into Jira as worklogs on
epics. One Qics row becomes one worklog on the epic of its budget.

```
python3 import_hours.py Production-2026-12-04.xlsx --config hours.toml
```

The script reads xlsx files with `openpyxl`, which is new in `requirements.txt`: an existing install
must run `pip install -r requirements.txt` again first.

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
running the script twice does not create duplicates. Only a marker at the very end of the comment
counts. Worklogs without the marker are never changed or deleted.

The script looks for the marker on the epics in `[budgets]` and on every issue that Jira finds with
`worklogComment ~ "Qics"`, so it also finds the worklogs on an epic that a budget no longer maps to.

A row that changed in Qics (hours, date, text) updates its worklog. A row whose budget now maps to
another epic is deleted from the old epic and created on the new one.

When two worklogs carry the same Qics ID, the report lists them as `duplicate Qics #ID on KEY and
KEY`. One copy is kept (the one on the epic the row maps to, if there is one) and the other copies
are treated as missing.

## --delete-missing

A worklog that has the marker but whose Qics ID is not in the export is reported as missing, with
its hours. Only worklogs dated within the first and last date of the imported rows count, so an
export of one period does not remove the other periods. This also means that a row deleted in Qics
whose date lies outside the first–last date of the export is not reported as missing.

Missing worklogs are kept, and still count in Jira, unless you run with `--apply --delete-missing`,
which deletes them. `--delete-missing` without `--apply` stops with an error.
