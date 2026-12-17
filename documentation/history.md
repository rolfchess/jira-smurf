# Plan history and trends

Use `--history DIR` to store each plan as `DIR/plan-YYYY-MM-DD.json`. A later run on the same day
replaces that day's snapshot.

```bash
python jira_smurf.py gantt -o gantt.html --history plannings
```

With `--history`, a done story that was in an earlier plan stays in the chart, even when the
configuration no longer finds it. For example, a bug from the open sprint stays in the chart after
the sprint closes, and you see it when you turn on **Show done stories**. The chart fetches all these
stories from Jira in one search, so a long history does not make a run much slower. A story from an
earlier plan that is still open is not planned again, because nothing in the configuration asks for
it, so a comparison lists it as no longer in the plan.

## Comparing with an earlier plan

With snapshots from before today, the toolbar has a **Compare with plan** button, with two bars
shifted against each other as its icon. Click it for a list with **None** and every earlier
snapshot, newest first. Select a snapshot to see what changed since that plan; the button turns blue
and shows the date of that snapshot. Select **None** to hide the comparison. The chart keeps your choice in its address, as `?compare=2026-11-18` or
`?compare=none`, so a reload, a refresh from Jira, or a link you share shows the same comparison. A
date without a snapshot uses the latest snapshot before it.

Without `compare` in the address and without an earlier choice saved in the browser, the chart
starts at **None**. Use `--since` to make it start with the latest snapshot before today selected
instead. This only sets the starting choice: the button can still pick any other snapshot. To
choose a cutoff date, pass it after `--since`. The chart selects the latest snapshot on or before
that date:

```bash
python jira_smurf.py gantt -o gantt.html --history plannings --since
python jira_smurf.py gantt -o gantt.html --history plannings --since 2026-10-01
```

When no snapshot exists on or before the requested date, the oldest snapshot is used. A warning
identifies any date substitution. The `serve` command takes the same `--history` and `--since`
options.

## Reading changes

While a plan is compared:

- a thin striped line under each bar shows its dates in that plan, in the dark shade of the bar
  color. Stories, epics and space rows have one; the tooltip gives the dates and how many working
  days the end moved;
- yellow rows and `NEW` identify new stories;
- tooltips show estimate changes;
- the Moved column shows the change in working days, rounded to whole days by default. Set
  `moved_rounding` in `[visuals]` to round to another step, such as `0.1` for one decimal. The
  column is blank when a move rounds to zero. The tooltip shows the change to one decimal. For a
  story completed since the selected plan, the Moved column shows how early or late it finished. Its
  tooltip also compares the working days it took with its estimate;
- the line of an epic or space covers the same stories as its bar: with done stories hidden, only
  its open stories. An epic without stories is not planned, so it does not count in the line or the
  Moved value of its space;
- a yellow outline marks an open story that the compared plan said would be done by now, and the
  tooltip says "Planned to be done by now". If the story is later than its due date (the red diamond
  marker), it gets the red blinking outline instead.
- a final gray group lists the stories that were open in that plan and are no longer in the current
  plan, with their dates and status in that plan.

The **Changes since the plan of** section below the chart attributes changes in the plan end to new
stories, changed estimates, removed work, and late stories. Like the other sections below the chart,
it opens and closes when you click its title.

With at least two snapshots, the **Planned end date per run** section under the chart plots each
epic's planned end at every run. The section is closed at first: click its title to open or close
it. A rising line means the expected end moved later. Under the chart, a table lists the same epics
with their planned end in the snapshot chosen with **Compare with plan**, their planned end now, and
how many working days it moved. With **None** chosen, the table compares with the oldest snapshot. When the chart groups the epics by Jira space, the
table has the same space header rows, and the last row, for the whole plan, is in bold.
