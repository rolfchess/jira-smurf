# Using the Gantt chart

Open the [demo chart](https://rolfchess.github.io/jira-smurf/demo/plannings/gantt.html) to try these
controls with sample Jira data.

The title line of the chart ends with a **powered by jira-smurf** link to this project, so someone who
receives the chart as a file can find where it comes from.

The chart supports zooming, searching, and filtering by team member. Select several members—or
“Unassigned”—to combine their work. Done stories are hidden initially; use the toolbar to show them. With `--history`, done stories of
earlier plans stay in the chart, as [plan history](history.md) explains.

Four toolbar buttons show an icon instead of a name; point at one to see its name. **Today** is a
red line with an arrow on each side, **Show done stories** a checkmark, **Critical path** a line
between two points, and **Export PDF** a download arrow. Show done stories and Critical path turn
on and off with a click, and they are blue while they are on.

With `show_date_filter = true` in `[visuals]`, the zoom buttons have a **Filtered** button between
Quarter and Fit All. It shows only the stories with time in a date range: the stories planned in it
and, with **Show done stories** on, the stories done in it. Click **Filtered** to open the list of
your date ranges, and click a range to show it. At the bottom of the list, pick a From date, a to
date or both, and click **Add** or press Enter to save a new range and show it. A range without a
From or a to date has no start or no end, and dates in the wrong order are swapped. Click × next to
a range to delete it. Escape or a click outside the list closes it and leaves the chart as it was.
The tooltip of the Filtered button names the range that is shown.

While a range is shown, the timeline runs from its From date to its To date and fills the width of
the chart, at the scale that fits; bars that run past the dates are cut at them. The text after such a bar, with the assignee, the age and implementation badges and the end
date, then shows at the end of the timeline, over the bar. The epic and space rows, their totals
and the counts on the team member buttons follow the dates, and the dates combine with the team
member filter. Click another zoom button to show all dates again at that scale.

The browser remembers the scale, **Show done stories**, the date ranges and the one shown, **Critical path**,
the plan to compare with, the selected team members, and which sections below the chart are open, and sets them again when you open the chart
next time. It saves them in its local storage, separately for each Jira project, so they also work
for a chart opened as a file. A `?compare=` in the address goes before the saved plan, and a saved
plan or team member that is no longer in the chart is ignored. The search text is not saved.

The Story-column buttons collapse or expand every epic; the space rows stay open. Click an epic or a
space in the Story column to collapse or expand only that one.

Select Day, Week, Month or Quarter to set the chart scale. The date at the left edge of the view
stays at the left edge, so the work you were looking at stays in sight. Filtering then keeps that
scale and the dates in view. Scroll to see work outside the visible dates. Before you select a
scale, or after you select Fit All, filtering fits the chart to the visible stories. In every scale,
the timeline has 300 pixels of room after the last bar, so you can read the text next to it, and Fit
All keeps that room in view.

The row under the mouse is darker across the whole chart, and a thin vertical line follows the mouse
over the timeline, so you can read off the date. The same line shows at that date over the workload
bars, and moving the mouse over those bars moves both lines. A red line, labelled with its date such
as `Dec-01`, marks the moment the chart was made, where open work starts. The **Today** button, the red line with arrows left
of the zoom buttons, scrolls the timeline back to it and puts it at a quarter of the view from the
left, so most of the view shows the work ahead. Point at a bar, or at a title in the Story column,
to see the dates and changes of that story under its row. Click a bar to open its Jira issue. Issue
icons are embedded in the page so they work without a Jira login; an emoji is used when an icon
cannot be downloaded.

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
- Due dates appear as red diamonds, or as the mark set by `due_marker` in `[visuals]`. Point at the
  mark to see its date. Unfinished work ending after its due date gets the overdue outline set by
  `past_due_color` and `past_due_blink` in `[visuals]`.
- Epic rows show the total points of their visible stories.
- A [group](configuration.md#groups-and-external-work) has a row as an epic does, with the icon of
  its Jira issue type. With `group_end_marker` in `[visuals]`, its bar ends in a mark, such as a dark
  diamond, on the day its last work item is done.
- An epic, group or story with `end_marker` in its entry of the configuration has that mark at the
  end of its bar. Point at the mark to see the day.
- External work, planned in weekdays from `processing_time_field`, has a bar with a dashed outline
  under the assignee “External”.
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
- **Export PDF**, the download arrow at the right of the toolbar, saves the whole chart as one PDF page: all the rows
  that are shown and the whole timeline, in the current view (day, week, month or quarter), with the
  sections below the chart, such as the budget charts. Filters, selected team members and open or
  closed epics are kept. The browser opens its print dialog: pick **Save as PDF** as the printer and
  save. The proposed file name has the view in it, such as `Gantt Chart — 2026-12-07 (week view)`.
  The toolbar is left out, and colors are kept. While a date range is shown with **Filtered**, a
  line under the title names it, such as "Filtered for the period 1 Dec 2026 to 31 Dec 2026", and the
  proposed file name ends in the range, such as `(Filtered 1 Dec 2026 to 31 Dec 2026)`. Printing the page in another way, such as with
  Cmd+P or Ctrl+P, gives the same page. A chart larger than 19,000 pixels in either direction is
  scaled down to fit, because PDF readers may not open larger pages.

Turn on **Critical path** to outline the stories that set the end of the plan, and the epics they
belong to, and fade all other stories. The bars of epics and spaces without a story on the critical path fade too, and so do the
rows of all of these in the columns on the left. The tooltip of such a story says why it starts when
it does, with or without the check. The color of the outline is `critical_path_color` in
`[visuals]`.

The Sprint column shows a story's latest sprint number. The Status column shows its current Jira
status. `[columns]` in the configuration renames these columns and the Points column, or hides them.
Search also matches epic badges. A search also shows the stories it finds that a filter hides, such
as done stories, until you clear the search box. The rows it finds have a frame in the color of the
search box, violet by default, and the number of matches shows under the search box.

## Workload per team member

Directly under the Gantt chart, the **Workload per team member** section has a row for each member of
`[team]`. Click its title to open or close it; it is closed when the chart opens. Use it to find team
members with available time in the plan.

Each row is one bar along the timeline, like the bars of the stories above it. It follows the
chart: when you scroll sideways or pick another view, it moves with it, so each part is under the
same dates as the stories. The bar has three kinds of parts:

- **work**, in green: the open stories planned for the member, including the stories the planner
  assigned (`AUTO`). Done work does not count;
- **time off**, in grey as the weekends: the member's days off and the holidays;
- **available**, in red: time the member works but has nothing planned, for example while a
  story waits for its Start date or for another story, or after their last story.

So available time shows as an interruption in the green bar, at the moment it happens. As in the
plan, a member's hours of a day are spread over the whole day: a story that ends at noon leaves the
rest of that day available. In a scale of days, where the chart shows weekends and holidays in grey,
the days off, holidays and days the member does not work are grey in the section too, and the bar
stops for them. In the other scales, the chart does not show those days, so the bar runs on without
a break. Only time off of `days_off_bar_from` working days or more, 5 by default, stays grey there,
as it is long enough to be a bar in the date header too. The bar starts at the Today line and ends
with the last open story of the plan, or on the `workload_until` date when that is later. Hover over a
part to see its kind, dates and hours, such as `Alice Baker: available, 22 Dec – 24 Dec, 20 h`. Next
to each name are the member's available hours from now to the end of the plan. With
[`workload_until`](configuration.md#plan-settings), such as `"6 months"` or `"2027-06-30"`, they count
to that date instead, also past the end of the plan, and the label names it: `788 h available until
12 May 2027`. The name buttons above the chart also select the rows of the section, and Export PDF
prints the section while it is open.

With `show_capacity_table = true` in `[visuals]`, a table under the bars shows the available hours of
each member per column of the timeline: per day in the Day and Week views, per week in the Month
view, and per month in the Quarter view. A total row adds up the members that are shown. The table
scrolls with the chart, and each number belongs to its own day, week or month, so zooming and
scrolling do not change it. Columns before now are empty, the current column counts from now, and the
table ends on the `workload_until` date, or at the end of the plan without it. With `workload_until`
after the end of the plan, the timeline of the chart runs to that date, so the table can show it. The plan never gives a member more work
than their hours, so too much work shows as later end dates in the chart, not in this section. Leave
out the section with `show_workload = false` in `[visuals]`, and choose other colors with
`workload_work_color`, `workload_off_color` and `workload_available_color`.

## Budget per epic

Below the Gantt chart, and below the trend chart, the **Budget per epic** section has a small line
chart for each epic. The title shows the epic name and key. Below the title are the latest values
for Baseline, Spent and EAC (estimate at completion), in hours. The horizontal axis runs from the
first ISO week with logged hours to the week before the current one: the hours of a week are
imported after it ends, so the current week would show Spent as a flat line. The vertical axis starts
at zero hours. An epic needs hours logged before the current week to have a chart.

- **Baseline** (dark dashed line) is the original estimate of the epic in Jira.
- **Spent** (blue line) is the total of the worklogs on the epic, up to each week. The hours come
  from the worklogs of the epic itself, for example the ones `import_hours.py` makes from Qics.
- **EAC** (orange line) is Spent plus the work left at the end of that week: the estimates in hours
  of the stories that were not done yet, the same estimates that the plan uses. It starts in the
  week of the first story with an estimate. Open stories without points or an Original estimate
  count as 0 and are listed in a warning when the chart is made.

A dotted vertical line marks the last week in the chart. Hover over a week to see its three values. The
section is open at first; click its title to close or open it, as the workload section.

Only epics whose Jira status is in `budget_statuses` show a chart, by default `In Development`.
Turn on **Show done stories** to show the charts of all epics. Turn the section off with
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
