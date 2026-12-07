# Workload per developer — design

## Why

The planner queues each developer's stories one after another, so nobody is ever planned above
their capacity: too much work shows up as later end dates, which the chart already shows. What the
chart does not show is a developer with **free hours**: time with nothing planned while they wait
for a Start date or a dependency, or after their last story. The user wants to spot those
underbooked developers, next to the stories that are planned at the same time.

## Goals

- Per developer, on the Gantt chart's own timeline: normal hours against work and time off, so
  free hours stand out.
- Count the plan as it stands, **including stories the planner assigned (AUTO)**. Free hours are
  therefore real gaps in the plan, not "work not yet assigned in Jira". (User's choice.)
- Vacation and holidays are booked time, but of a different kind than work, and are drawn
  differently. (User's choice.)

## Non-goals

- Showing overbooking: by construction the plan never books above capacity.
- Changing how the planner schedules or assigns work.
- A separate chart with its own time axis.

## Approaches

1. **One row per developer at the bottom of the Gantt chart, sharing its timeline, shown and hidden
   with a Workload button. — chosen by the user.** Scrolls and zooms with the chart, so a week sits
   under the same week of the stories. Most JavaScript work.
2. A "Workload per developer" section below the chart, like the budget charts, with its own weekly
   axis. Simpler, but it doesn't line up with the Gantt dates or zoom with it. The user first picked
   this, then asked for the Gantt chart's timeline, which is approach 1.
3. Developer rows with their story bars packed in; gaps are idle time. Rejected: a half-booked week
   under a long bar looks full, so partial underbooking hides.

## Design

- **Data (Python).** For each member, per **day**: the normal hours, the hours of work and the hours
  off. Work comes from the scheduled open stories: spread each story's remaining hours over its
  planned days the same way `plan_work` does (each day's hours over the whole day). Done stories and
  the done part of started stories take no capacity, so they don't count. A new pure function, e.g.
  `workload_days(scheduled, team, holidays, workdays, now)`, returns
  `{member: {"YYYY-MM-DD": [normal, work, off]}}`; it is unit-tested without Jira. The result is
  embedded in the page as JSON, as the days off marks are.
- **Three kinds of hours.** The full height of a column is the member's normal hours: their weekday
  hours on each day in `workdays` while they are `in_team`. It is split into:
  - **work**: booked hours of open stories;
  - **time off**: the normal hours of the member's `days_off` and of the team `holidays`;
  - **free**: the rest, normal − time off − work.
- **Range.** From the moment the chart is made (the day it is made counts only from that moment on)
  to the end of the last open story of the plan. Before the Today line nothing is drawn. *(my call)*
- **Who.** The members in `[team]` who have normal hours in that range. Assignees outside `[team]`
  and "Unassigned" are left out: they have no real capacity. *(my call)*
- **Rows.** Below the last story, a header row "Workload" and one row per developer, labelled with
  their name and color mark in the Story column; the other grid columns stay empty, except that the
  Points/hours column may show the free hours in the range. *(my call)* The rows are not stories:
  search, collapse/expand, Show done stories and the info popup ignore them, and they have no Jira
  link.
- **Columns in a row.** The JavaScript adds the daily values up per column of the current zoom:
  day, ISO week, month or quarter, so the columns line up with the date header. Each column is a
  stacked bar filling the row height: work in solid blue at the bottom, time off in grey with
  diagonal hatching (booked, but not work, also in print), free in orange on top, so free time
  stands out. Hovering a column shows e.g. `Alice Baker, W51-2026: 20 h work, 8 h off, 4 h free of
  32 h`. A column without normal hours (outside `in_team`, or past the plan) stays empty. A small
  legend next to the Workload header names the three kinds.
- **Turning it on.** A **Workload** button in the toolbar shows and hides the rows; they are hidden
  when the chart opens. *(my call)* The name buttons above the chart also filter the workload rows
  to the selected members. Fit All, Today and scrolling need nothing extra, because the rows share
  the chart's timeline.
- **Library constraint.** The chart uses the free edition of dhtmlx Gantt 9; its resource panel and
  histogram are paid-only. Draw the rows with what the free edition offers, for example extra rows
  with a custom task layer (`gantt.addTaskLayer`) or an overlay that reads the timeline's date-to-x
  mapping (`gantt.posFromDate`), redrawn on zoom, scroll and filter.
- **Setting.** `show_workload = true` in `[visuals]`; `false` leaves out the rows and the button.
- **Docs.** `documentation/gantt-chart.md` gets a "Workload per developer" section,
  `gantt.example.toml` and `documentation/configuration.md` the new setting, `CHANGES.md` an entry,
  and the demo chart is regenerated.

## Left to the builder

- How exactly to draw the rows with dhtmlx (task layer, overlay or another way), as long as they
  scroll and zoom with the timeline.
- Exact colors (reuse the budget palette: blue `#2a78d6`, orange `#eb6834`), hatching and row height.
- Rounding of the hours in hover texts.

## Revision (2026-12-07, after the first build)

The user found that the workload rows inside the chart looked like an epic, and asked for a view
like the Budget section, without a button, that can be opened and closed. Chosen: a **"Workload per
developer" section directly under the chart**, a `<details>` element closed at first, that still
follows the chart's timeline. Its names column is as wide as the grid, its bars use the chart's
`posFromDate` and are shifted with the chart's horizontal scroll (`onGanttScroll`), and they are
redrawn on every render (zoom, filters). The Workload button and the rows inside the chart are gone;
the name buttons still filter the rows, and Export PDF prints the section while it is open.
Rejected: restyling the rows inside the chart as a section header (still part of the story list).
