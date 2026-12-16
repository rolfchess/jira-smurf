# Planning configuration

The `gantt`, `serve`, and `velocity` commands read `gantt.toml` by default. Start with
[`gantt.example.toml`](../gantt.example.toml), which contains a complete example, or let the tool
write a first configuration from Jira.

## Generate a configuration from Jira

With the Jira details in `.env`, this command writes `gantt.toml` from the project in
`JIRA_PROJECT`:

```bash
python jira_smurf.py --generate-config
python jira_smurf.py --generate-config other.toml
```

If the destination file already exists, the command stops. Back up the existing file or choose a
different filename.

Review these entries before using the generated configuration:

- The team is everyone who was assigned to an issue of the project in the last 90 days, without
  inactive accounts and app accounts such as automation bots. Each member gets 8 hours on each day
  from Monday to Friday. Remove the people who are not in the team, add the ones who are missing,
  and change the hours of anyone who works part-time.
- The statuses are those of stories in the project. A status in the Jira category To Do is at 0%, a
  status in the category Done is at 100%, and every other status is at 50%. Set the percentages in
  between to match your workflow.
- The epics are those of the project that are not done, in Jira rank order, each with its name as a
  comment. Remove the epics you do not want to plan.
- A comment near the top names the Jira field “Story Points”, or “Story point estimate” when there
  is no such field. Set `JIRA_STORY_POINTS_FIELD` in `.env` to that ID. When neither field exists,
  use `python jira_smurf.py fields` to find it.
- A second comment names the sprint field of Jira Software, or a field named “Sprint”. Set
  `JIRA_SPRINT_FIELD` in `.env` to that ID. On many sites it is the default, `customfield_10020`.
- A commented-out `components` line lists the components of the project. Remove the `#` and keep
  the components whose stories you want to plan. When a custom field has “component” in its name, a
  comment names it, so you can set `JIRA_COMPONENTS_FIELD` in `.env` to its ID if your project uses
  that field and not the Components field of Jira.

The plan starts on the day you generate the file, with the default `velocity` of 8. Measure the real
value with the [`velocity` command](velocity.md). The generated file contains the basic settings.
The table below and `gantt.example.toml` show the other options.

## Plan settings

| Setting                    | Purpose                                                                                  |
| -------------------------- | ---------------------------------------------------------------------------------------- |
| `start_date`               | First planning day in `YYYY-MM-DD` format                                                |
| `workdays`                 | Working days of a normal week; defaults to `["mon", "tue", "wed", "thu", "fri"]`         |
| `default_hours`            | Estimate for an issue without points and without an Original estimate; defaults to 40    |
| `velocity`                 | Team hours per story point                                                               |
| `estimate_source`          | `"points"` or `"hours"`: the estimate a story with both uses; defaults to `"points"`     |
| `issue_types`              | Jira issue types that are planned and counted in the velocity; defaults to `["Story"]`   |
| `include_open_sprints`     | Include every story in the active sprint                                                 |
| `include_future_sprints`   | Include every story in future sprints                                                    |
| `use_backlog_order`        | Use Jira backlog order instead of configuration order                                    |
| `group_by_space`           | With `use_backlog_order`, group the epics under a row per Jira space; defaults to `true` |
| `work_starts_at`           | Status at which an open story counts as started, such as `"In Progress"`                 |
| `implementation_status`    | Optional status used for implementation-time badges                                      |
| `progress_from_time_spent` | Use the hours logged in Jira as the progress of an open story; defaults to `false`       |
| `dependency_links`         | Jira link types treated as dependencies; defaults to `["Blocks"]`; use `[]` to disable   |
| `group_types`              | Non-epic issue types in `[epics]` that are groups; defaults to `[]`, every non-epic type |
| `group_links`              | Jira link types that make an issue part of a group; defaults to `[]` (sub-tasks only)    |
| `processing_time_field`    | Number field that marks external work and holds its weekdays, such as `customfield_10444` |
| `auto_assign`              | Assign unowned stories to the earliest available member; `false` uses “Unassigned”       |
| `show_age`                 | Show the age of open stories in days in a badge; defaults to `true`                      |
| `budget_statuses`          | Jira statuses of the epics that get a budget chart; defaults to `["In Development"]`     |
| `exclude`                  | Project or issue keys omitted from the plan, such as `["ARCH", "APP-123"]`               |
| `components`               | Jira components whose stories are planned; defaults to `[]`, which plans every component |
| `holidays`                 | Dates on which the whole team is unavailable                                             |
| `workload_until`           | Last day of the available hours in the workload section, such as `"6 months"`            |

`workload_until` sets the last day of the available hours in the
[workload section](gantt-chart.md#workload-per-team-member), so those hours do not depend on how far the
plan runs. It is a date such as `"2027-06-30"`, or a period from the day the chart is made: a number of
`days`, `weeks`, `months` or `years`, such as `"6 months"` or `"12 weeks"`. A period ends the day before
the same date one period later, so `"1 year"` from 16 December 2026 ends on 15 December 2027. Without
the setting, the available hours run to the end of the plan.

`workdays` lists the working days of a normal week, with the keys `mon` to `sun`. A `start_date`
that is not a workday moves to the next workday. Stories under “Unassigned” and stories of assignees
outside `[team]` are planned with eight hours on each workday. The Moved column and the `impl` badge
count only workdays, and the chart shades the other days grey. The hours of each member in `[team]`
still decide on which days that member works.

A story can have story points, an Original estimate in hours (the time tracking field of Jira), or
both. Points count as `points × velocity` hours, and the Original estimate counts as its hours. The
planner uses whichever estimate is available and falls back to `default_hours` when neither is set.
When both are set, `estimate_source` controls which one the planner uses. The default `"points"`
uses story points. Set it to `"hours"` to use Jira’s Original estimate.

A number in `default_hours`, such as `default_hours = 40`, is the estimate of every issue type. An
issue of another type is often much smaller than a story, however, so `default_hours` can also give
the hours per Jira issue type. Write one line per type, and `default` for the types you do not list:

```toml
default_hours.default = 40
default_hours.Bug = 8
default_hours."Investigate potential issue" = 4
```

Without `default`, the types you do not list use 40 hours. Put quotes around a type name with
spaces. The names and `default` match whatever their capitals. With only a few types, one line works
too: `default_hours = {default = 40, "Bug" = 8}`. Such a table must fit on one line in TOML, and you
cannot write `default_hours = 40` together with lines such as `default_hours.Bug = 8`, because TOML
does not allow a setting to be both a number and a table. A type in `default_hours` must also be in
`issue_types`, because the plan only fetches those types from epics and sprints; a run warns when
one is missing.

You can also write the hours per type as a `[default_hours]` section, but then it must come after
all the settings at the top of the file. TOML puts every line after a `[section]` line into that
section, so a setting such as `holidays` below it would become an issue type. The tool stops with an
error that names the setting when that happens, for this and every other section.

`issue_types` lists the Jira issue types that the plan takes from epics and sprints, and that the
`velocity` command counts. The default is `["Story"]`, because bugs are normally part of the
overhead: the time a team spends on them is in the hours that `velocity` measures, so the plan
already allows for it. Add `"Bug"` or `"Task"` when the team estimates that work and wants to see it
in the plan, such as `issue_types = ["Story", "Bug", "Task"]`. Measure the velocity again after the
change, because those issues then count as planned work and no longer as overhead. Bugs and tasks
use the same estimate rules as stories, except that an issue without an estimate uses the hours of
its type when `default_hours` lists the type. An issue listed under `[stories]` is always planned,
whatever its type, so a bug listed there while `"Bug"` is not in `issue_types` is planned on top of
the overhead that the velocity already includes.

## Team availability

Create one `[team."Display Name"]` table per member. The name must match Jira. Set working hours
with `mon` through `sun`. A day that is left out has no working hours, so a normal week only needs
`mon` through `fri`.

```toml
[team."Alice Baker"]
mon = 8
tue = 8
wed = 8
thu = 8
fri = 6
days_off = ["2026-02-16", "2026-07-20 to 2026-08-07"]
in_team = ["to 2026-06-30", "2026-09-01 to"]
auto_assign = false
velocity = 6.0
```

- `days_off` accepts dates or inclusive date ranges. The chart marks them in its date header, on the
  working days of the member only: not on holidays, days with 0 hours or days outside `in_team`.
- `in_team` accepts membership periods with an optional open start or end. Without it, membership
  has no date limit.
- Member-level `auto_assign = false` prevents automatic assignment to that person. It has no effect
  when top-level `auto_assign` is false.
- Member-level `velocity` is the hours per story point of that person when it differs from the team
  `velocity`. The stories of that member, and the stories that auto-assign considers giving to them,
  count their points at this velocity. Without it, the member uses the team `velocity`. The Original
  estimate in hours and `default_hours` do not change, and the budget charts and the `velocity`
  command use the team `velocity`.

## Statuses, colors, and visuals

Map every relevant Jira status to progress from 0 to 100. A story at 100 is done. A status that is
missing from `[statuses]` counts as 0, and the run prints a warning that names it.

Some teams track progress by the hours they log in Jira and not by status. For them, set
`progress_from_time_spent = true`. The progress of an open story is then its time spent divided by
its estimate in hours (`points × velocity`), so a one-point story with a velocity of 8 and 4 hours
logged is 50% done. The time spent includes the hours logged on sub-tasks. A story without logged
hours uses the progress of its status, and so does a story with as many hours as its estimate or
more, because its hours no longer say how much work is left. The status still decides when a story
is done, and a story with hours logged counts as started, whatever its status. The tooltip of such a
story shows its hours logged against its estimate.

```toml
[statuses]
"To Do" = 0
"In Progress" = 20
"Code Review" = 80
"Done" = 100

[status_colors]
"Blocked" = "#ffcccc"

[visuals]
past_due_blink = false
past_due_color = "#d62728"
behind_baseline_blink = true
behind_baseline_color = "#f2c200"
search_color = "#9c27b0"
critical_path_color = "#1a1a1a"
days_off_bar_from = 5
holiday_icon = "flag"
enable_vacation_banners = true
moved_rounding = 1
show_trend = true
show_budget = true
show_workload = true
show_capacity_table = false
show_date_filter = false
group_end_marker = "none"
due_marker = "red_diamond"
workload_work_color = "#59a14f"
workload_off_color = "#f0f0f0"
workload_available_color = "#e15759"
```

`[status_colors]` gives the rows of a status a background color, both in the Gantt chart and in the
table of `python jira_smurf.py html`. Rows of other statuses have no color.

All `[visuals]` settings are optional. `past_due_blink` and `past_due_color` set the outline of a
story or epic that ends after its due date: blinking and red by default. `behind_baseline_blink` and
`behind_baseline_color` set the outline of a story that should have finished by now in the compared
plan: still and yellow by default. `search_color` is the color of the search box while it has text,
and of the frame around the rows it finds: violet by default. `critical_path_color` is the color of the
outline of the stories on the critical path: near black by default. `days_off_bar_from` is the number of
working days off in a row from which an absence is one bar in the date header, instead of a mark on
each day: 5 by default. With 1, every day off is a bar. In the month and quarter views, time off
of that many working days or more also stays grey in the workload section. `holiday_icon` sets the red mark on each
holiday in the date header: `"flag"`, the default, `"star"`, `"calendar"` for a small calendar page,
`"dot"`, `"text"` for the letters HOL, or `"none"` for no mark. Holidays stay grey in the chart
either way. With `enable_vacation_banners = false`, the date header shows no marks or bars for days
off; the planning still uses the days off. The date header takes up less vertical space when it has
no markers to display. `moved_rounding` is the step in working days to which the Moved column
rounds: 1 by default, so the column shows whole days. Use `0.5` for half days or `0.1` for one
decimal. `show_trend` and `show_budget` turn the trend chart and the budget charts below the Gantt
chart on or off: both are `true` by default. `show_workload = false` leaves out the
[workload section](gantt-chart.md#workload-per-team-member) under the chart: `true` by default.
`show_capacity_table = true` adds a table of the available hours per day, week or month to that
section. It is `false` by default, so the section has no table.
`show_date_filter = true` adds the [Filtered](gantt-chart.md) button to the zoom buttons of the
chart, which shows the stories of a date range. The default is `false`, so the chart has no date filter. `due_marker` sets the mark of a due
date in the timeline: `"red_diamond"` by default. `group_end_marker` sets a mark at the end of the
bar of each [group](#groups-and-external-work), on the day its last work item is done: `"none"` by
default, so groups have no mark. Both take a mark that is a color and a shape, such as
`"red_diamond"` or `"blue_flag"`, or `"none"` for no mark.

| Shape      | What it looks like                                             |
| ---------- | -------------------------------------------------------------- |
| `diamond`  | A diamond with a white edge, the mark of due dates by default  |
| `flag`     | A flag on a dark pole                                          |
| `star`     | A star                                                         |
| `dot`      | A round dot with a white edge                                  |
| `triangle` | A triangle that points down at the day                         |
| `line`     | A line across the row, like a finish line                      |

Each shape comes in `black` (dark grey), `red`, `green`, `yellow` and `blue`, so `"green_star"` and
`"black_line"` are marks too. A thin dark edge keeps the yellow marks visible on a light row.

An entry under `[epics]` or `[stories]` can set its own mark at the end of its bar with
`end_marker`, as in [Work to include](#work-to-include). The setting `show_group_end_marker` of an
earlier version is ignored.
`workload_work_color`, `workload_off_color` and `workload_available_color` are the CSS colors of the
work, time off and available parts of its bars: by default the green and red of the bars in the
chart, and grey. The grey of time off
is that of the weekends in the chart.

## Columns

The optional `[columns]` table sets which columns the chart and the exports show, in which order,
and with which titles.

```toml
[columns]
gantt = ["status", "hours", "assignee"]
export = ["epic", "story_id", "title", "hours", "status", "assignee"]
titles = { hours = "Estimate" }
```

`gantt` lists the columns after the Story column of the chart, in the order they appear. A column
that is not listed is hidden. The default is `["status", "points", "sprint"]`. The Story column is
always first, and the Moved column appears only while the chart is compared with an earlier plan.
The chart can show these columns:

| Column      | Shows                                                                       |
| ----------- | --------------------------------------------------------------------------- |
| `status`    | The Jira status of the story                                                |
| `points`    | The story points; an epic or space row shows the total of its stories       |
| `hours`     | The Original estimate in hours; an epic or space row shows the total        |
| `sprint`    | The number of the sprint, with its full name when you point at it           |
| `assignee`  | The person who works on the story in the plan                               |
| `due`       | The due date of the story or epic in Jira                                   |
| `start`     | The planned first day of the work                                           |
| `end`       | The planned last day of the work                                            |
| `remaining` | The hours of work left; a question mark means part of it is `default_hours` |

`export` lists the columns of the CSV and HTML exports in the same way. They can show `epic`,
`sprint`, `story_id`, `title`, `points`, `hours`, `status` and `assignee`, and the default is all of
them except `hours`, in the order `epic`, `sprint`, `story_id`, `title`, `points`, `status`,
`assignee`. The exports read `gantt.toml`, or the file given with `-c`.

`titles` gives any column another title, in the chart and in the exports. Besides the columns above,
it can rename `story` and `moved` in the chart. A column that is not in `titles` keeps its own
title, such as "Points" or "Story ID". A new title also changes the header of the CSV export, so a
script that reads that file by column title needs the new title too.

Earlier versions set titles with `status`, `points` and `sprint` in `[columns]`, and hid a column
with `false`. Those settings still work, and the run prints the `gantt` and `titles` lines that
replace them.

## Badges

Each `[[badges]]` table marks the rows whose Jira field has a value, with a small label before the
name. You can add as many tables as you need, one for each field. A row that matches several badges
shows all of them.

```toml
[[badges]]
field = "customfield_10410"
label = "Paid"
color = "#d9a520"
stripe = true
values = ["Yes", "Partly"]

[[badges]]
field = "customfield_10520"
label = "Legal"
color = "#4e79a7"
issue_types = ["Epic", "Story"]
```

Only `field` is required. Without `label`, the badge displays the field value. `color` is a CSS
color, amber by default, and `stripe = true` also draws a stripe in that color on the left of the
row. When several badges of a row have a stripe, the stripes are drawn side by side.
`issue_types` limits the badge to rows of those Jira issue types, case-insensitive; without it,
every row can get the badge: epics, groups, stories, tasks, bugs and the other issue types.
Without `values`, any value except “No”, “False”, or zero matches. With `values`, matching
is case-insensitive. Cascading select fields appear as `Parent > Child` and can also match on the
parent value alone.

Find a custom field ID in its Jira settings URL (`id=10410` means `customfield_10410`) or through
Jira's `/rest/api/3/field` endpoint.

## Work to include

List whole epics and individual stories by key:

```toml
[epics.APP-100]
[epics.APP-200]

[stories.APP-310]
[stories.APP-320]
depends_on = ["APP-310"]
end_marker = "green_line"
```

`end_marker` puts a mark at the end of the bar of that epic, group or story, with the marks of
`due_marker` in [`[visuals]`](#statuses-colors-and-visuals). For a group it replaces
`group_end_marker`, and `"none"` leaves the group without a mark. `depends_on` makes a story wait for the listed stories. Jira issue links named in `dependency_links`
work the same way. An open issue that blocks a planned story through such a link is planned too,
even when it is not in `[epics]`, `[stories]` or a sprint, or has another component. List its key or
project in `exclude` to leave it out.

## Components

A Jira component is a part of a project, such as a feature area or a module. To make a chart of
only some components of a project, list them in `components`, such as
`components = ["Checkout", "Warehouse"]`. The stories from `[epics]`, the work items of groups, and
the stories from sprints and earlier plans are then only planned when they have at least one of
these components. An epic without stories only shows when the epic itself has one of them.
Component names are not case-sensitive, and a name that no story has gives a warning. Without
`components`, or with an empty list, every story is planned.

Some stories are always planned, whatever their component. These are the stories under `[stories]`,
the stories in `depends_on`, and the issues that block an open story through a link type in
`dependency_links`. So when a story waits for an issue of another component, that issue shows in
the chart, and you can see whether it fits.

With `components`, the chart has no **Budget per epic** charts, because the hours logged on an
epic also cover its stories in the other components.

By default the filter uses the Components field of Jira. When your components are in a custom
field, set `JIRA_COMPONENTS_FIELD` in `.env` to the ID of that field, such as `customfield_10050`.
A select list, a list of options and a text field all work.

## Groups and external work

An issue that is not an epic, such as a spike, a documentation issue or an issue of a custom group
type that your Jira site has, can group work
too. Add it to `[epics]`: every entry that is not an epic is a group. Its work items are its sub-tasks,
whatever `issue_types` says, and the issues linked to it with a link type in `group_links`, in either
direction. A group gets a row as an epic does, with the icon of its issue type. With `group_end_marker` in
`[visuals]`, such as `"black_diamond"`, its bar also ends in a mark on the day its last item is done. To make only some issue types groups, list
them in `group_types`, such as `group_types = ["Spike"]`.

Work outside the team, such as a supplier onboarding a customer, is external work. Any issue with a
value in `processing_time_field` is external: it takes that number of weekdays, Monday to Friday.
Weekends are skipped, but holidays and the days off of the team are not, as the work is done by
others. Without a value, an issue is team work, also in a group.

```toml
group_links = ["Polaris datapoint work item link"]
processing_time_field = "customfield_10444"  # "Processing time (days)"

[epics.APP-400]  # an issue of a custom group type with three linked work items
```

The planner shows external work with the assignee “External”. It takes no hours of the team and is
left out of the velocity and the budget charts. A group has no budget chart. Use `dependency_links`,
such as Blocks, to make items run one after another, or to make team stories wait for them. See
[planning](planning.md#external-work) for how external work is scheduled.

Next: [learn how the planner schedules this work](planning.md).
