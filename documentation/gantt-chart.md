# Using the Gantt chart

Open the [demo chart](https://rolfchess.github.io/jira-smurf/demo/plannings/gantt.html) to try
what this page describes. It is made from made-up Jira data.

The chart supports zooming, searching, and filtering by team member. Select several members—or
“Unassigned”—to combine their work. Done stories are hidden initially; use the toolbar to show them.
The Story-column buttons collapse or expand every epic; the space rows stay open. Click an epic or
a space in the Story column to collapse or expand only that one.

The Day, Week, Month and Quarter buttons set the scale of the chart. A filter then keeps that scale
and the dates in view. Scroll to see stories outside them. Until you pick a scale, a filter fits the
chart to the stories that are shown. After Fit All, it does the same. In every scale, the timeline
has 300 pixels of room after the last bar, so you can read the text next to it, and Fit All keeps
that room in view.

The row under the mouse is darker across the whole chart, and a thin vertical line follows the mouse
over the timeline, so you can read off the date. A red line, labelled with its date such as
`Dec-01`, marks the moment the chart was made, where open work starts. The **Today** button left of
the search box scrolls the timeline back to it and puts it at a quarter of the view from the left,
so most of the view shows the work ahead. Point at a bar, or at a title in the Story column, to see
the dates and changes of that story under its row. Click a bar to open its Jira issue. Issue icons
are embedded in the page so they work without a Jira login; an emoji is used when an icon cannot be
downloaded.

## What the chart shows

- The dark part of a bar is the work already done, and the light part is the work still to do. The
  dark part of a started story ends where its remaining work is planned to start: the moment the
  chart is made for the story a person works on now, and later for a story that waits for that
  person's earlier work. The done part takes no time from anyone, so it can overlap other bars of
  the same person.
- Story-point badges are green, or orange when implementation has exceeded the estimate.
- Open stories show their age in days, unless `show_age = false`.
- With `implementation_status`, an `impl 3/2d` badge means three working days spent against a
  two-day estimate. Hover for dates and the difference.
- Due dates appear as red diamonds. Point at a diamond to see its date. Unfinished work ending after
  its due date gets the overdue outline set by `past_due_color` and `past_due_blink` in `[visuals]`.
- Epic rows show the total points of their visible stories.
- With `use_backlog_order` and `group_by_space`, the default, and epics in more than one Jira space,
  each space has a header row with its name and avatar above its epics. The row shows the total
  points of its visible stories, and a thin grey line in the timeline from the first start to the
  last end of its epics.
- Days outside `workdays`, such as weekends, and holidays are shaded in day and week view, in the
  timeline and in the date header.
- The date header marks holidays and days off. In day and week view a holiday has a red flag, and a
  team member who is off has a round mark with their initials, in their color. Several members off
  on one day overlap, with at most three marks and then `+N`. An absence of five working days or
  more is one bar in the member's color across all its days, with the initials on its first day and
  on each Monday. You can change that number of days with `days_off_bar_from` in `[visuals]`. In
  month and quarter view each week or month shows a flag, with the number of holidays when there are
  more, and the marks of the members who are off in it. Hover over a mark or bar to see the names
  and dates. When you select team members with the name buttons above the chart, only their days off
  are marked. A day off outside the member's `in_team` periods is not marked, because the member has
  no work planned on that day. Choose another mark for holidays, or none, with `holiday_icon`, and
  turn off the marks and bars of days off with `enable_vacation_banners = false`, both in
  `[visuals]`.
- Colors remain when printing or saving as PDF.

The Sprint column shows a story's latest sprint number. The Status column shows its current Jira
status. `[columns]` in the configuration renames these columns and the Points column, or hides
them. Search also matches epic badges. A search also shows the stories it finds that a filter
hides, such as done stories, until you clear the search box. The rows it finds have a frame in the
color of the search box, violet by default, and the number of matches shows under the search box.

## Budget per epic

Below the Gantt chart, and below the trend chart, the **Budget per epic** section has a small line
chart for each epic. The title shows the epic name and key. The line under it shows the current
Baseline, Spent and EAC in hours. The x axis has the ISO weeks, from the first week with booked hours up to the current week, and the
y axis the hours, from 0. An epic without booked hours has no chart yet.

- **Baseline** (dark dashed line) is the original estimate of the epic in Jira.
- **Spent** (blue line) is the total of the worklogs on the epic, up to each week. The hours come
  from the worklogs of the epic itself, for example the ones `import_hours.py` makes from Qics.
- **EAC** (orange line) is Spent plus the work left at the end of that week: the estimates in hours
  of the stories that were not done yet, the same estimates that the plan uses. It starts in the
  week of the first story with an estimate. Open stories without points or an Original estimate
  count as 0 and are listed in a warning when the chart is made.

A dotted vertical line marks the current week. Hover over a week to see its three values.

Only epics whose Jira status is in `budget_statuses` show a chart, by default `In Development`.
Check **Show done stories** to show the charts of all epics. Turn the section off with
`show_budget = false` in `[visuals]`, and the trend chart with `show_trend = false`.

## Refreshing in the browser

```bash
python jira_smurf.py serve --history plannings
```

`serve` opens `http://localhost:8000/` and adds a **Refresh from Jira** button. Each refresh fetches
Jira data again and rereads `gantt.toml`. With `--history`, it also stores the refreshed plan and
chart. When a refresh fails, one red line under the button shows the error; hover over it to read
the whole message, and close it with the ×.

The server binds only to `127.0.0.1`, because the chart contains Jira data. A chart opened directly
from a file, or from another web server, has no refresh button.

See [plan history and trends](history.md) or [share a chart through Google Drive](sharing.md).
