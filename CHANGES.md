# Changes

The tool has no version numbers yet. This file lists what changed each week, newest first.

## Week of 2026-12-14

### Added

- The title line of the Gantt chart has a **powered by jira-smurf** link to the website of the project.
- The `components` setting plans only the stories of some Jira components, such as
  `components = ["Checkout", "Warehouse"]`, so one Jira project can have a chart per component or
  per set of components. It applies to the stories of epics, groups, sprints and earlier plans.
  Without it, every story is planned. `JIRA_COMPONENTS_FIELD` in `.env` sets a custom field to use
  in place of the Components field of Jira, and `--generate-config` suggests the components of the
  project. See [Components](documentation/configuration.md#components).
- Groups: every entry in `[epics]` that is not an epic, such as a spike or an issue of a custom group
  type, gets its sub-tasks of any issue type as its work items, as an epic gets its child issues.
  `group_links` adds the issues linked to it with those link types, and `group_types` limits the
  groups to some issue types. `show_group_end_marker = true` in `[visuals]` draws a dark diamond at
  the end of the bar of a group, on the day its work is done.
- External work: an issue with a value in `processing_time_field` takes that many weekdays,
  Monday to Friday, under the assignee “External”, without hours of the team. Its bar has a dashed
  outline, and it is left out of the velocity and the budget charts. Blocks links set the order.
- A team member can have their own `velocity` in `[team."Name"]`, in hours per story point. Their
  stories, and the stories auto-assign considers for them, count points at that velocity.
- A **From**/**to** date filter in the Gantt chart toolbar shows only the stories planned or done
  in those dates; check **Show done stories** to include the done ones. The timeline shows only
  those dates, in every scale, and the filter combines with the team member filter. It shows with
  `show_date_filter = true` in `[visuals]`, and is off by default.
- `workload_until` sets the last day of the available hours in the workload section, as a date such
  as `"2027-06-30"` or a period such as `"6 months"`. The hours then count past the end of the plan,
  and the label names the date.
- `show_capacity_table = true` in `[visuals]` adds a table of the available hours per day, week or
  month to the workload section, in the scale of the chart, with a total row.

### Changed

- The Gantt chart page uses the font sizes, bold weight and grey of the chart everywhere. The
  toolbar has the text size of the chart and goes on to a second line when the window is too
  narrow, and all buttons, fields and badges share one look. [Styling the Gantt chart
  page](documentation/page-styles.md) explains which CSS variables and classes to use for a new part
  of the page.
- The **Budget per epic** charts are drawn at the size they are shown, 540 by 220 pixels, so their
  text, lines and dots have the size of the rest of the page. Before, each chart was stretched to
  the width of its card, which made its text two to three times as large as the page text. The
  trend chart keeps its width of 900 pixels, also when the section is wider. The axis labels of
  both charts have the size and grey of the dates in the header of the Gantt chart.
- The HTML export has the look of the Gantt chart: its font, text size and colors, grey column
  titles and a line under each row, as in the grid of the chart. It shares its CSS classes with the chart
  page, and its page title names the project and the date.
- The bars and row lines of the Gantt chart run up to its right and bottom border, as in the
  workload section, and the scrollbars show over the edge of the chart. Before, the chart kept an
  empty strip for them, and the workload section showed an empty strip at the end of the timeline.
- A done story's bar now starts at its first status above 0% and ends at its first status at 100%,
  such as `Deployed to Acceptance`, not at the last one such as `Done`. A story that left the 100%
  statuses ends on its last return to them. `work_starts_at` now only decides when an open story
  counts as started. The budget charts count a done story on that earlier day too.
- An open issue that blocks a planned story through a link in `dependency_links` is now planned too,
  even when the configuration does not list it. Before, such a link was ignored, so the story could
  start before the issue it waits for was done.
- A zoom button keeps the date at the left edge of the chart in place. Before, the date in the middle
  stayed, so zooming in from Quarter could show an empty part of the timeline far after the work.
- The warning for an issue type in `default_hours` that is not in `issue_types` shows the current
  `issue_types` and says how to fix it.
- The vertical line under the mouse also shows over the **Workload per developer** bars, at the same
  date. Moving the mouse over the workload bars moves the line in the chart too.
- With **Critical path** checked, the epics of the stories on the critical path have the same
  outline as those stories.
- The **Budget per epic** charts end with the week before the current one. The hours of a week are
  imported after it ends, so the current week showed Spent as a flat line.

### Fixed

- `python3 demo/demo.py` stopped with a `KeyError` on `components`, because the sample epics of the
  demo have no components. The demo runs again.
- When Jira could not be reached, for example because the network connection was down, the script
  stopped with a long Python traceback. It now prints one line that names the server, such as
  "Cannot reach example.atlassian.net. Check your network or VPN and try again." The refresh button
  of `serve` shows the same line.

## Week of 2026-12-07

### Added

- A **Critical path** checkbox on the Gantt chart outlines the stories that set the end of the plan
  and fades the others, and the epics and spaces without such a story. Their tooltip says why each starts when it does. The outline color is
  `critical_path_color` in `[visuals]`.
- An **Export PDF** button on the Gantt chart saves the whole chart in the current view as one PDF
  page, with the budget charts and the other sections below it. It uses the print dialog of the
  browser, so it needs no extra software.
- A **Workload per developer** section under the Gantt chart shows a bar per team member along the
  timeline: their planned work, interrupted by time off and by available time, so you can see who is
  underbooked and when. In day and week view, weekends and days off are grey, as in the chart, and
  the bars stop for them. In month and quarter view, only an absence of `days_off_bar_from` working
  days or more is grey. Swiping left or right over the bars scrolls the timeline. Click its title to open or close it. `show_workload = false` in `[visuals]` leaves
  it out, and `workload_work_color`, `workload_off_color` and `workload_available_color` set its
  colors.
- The **Budget per epic** section opens and closes in the same way: click its title. It is open at
  first.
- The **Planned end date per run** section also opens and closes as one, with its chart and its
  table. It is closed at first. The table no longer has its own **Show as table** title.
- When using `--history`, a done story of an earlier plan stays in the chart, even when it was never 
  part of the configuration. If it was once on the Gantt, we will keep track of it.
- `default_hours` can be a single number or a table, so that each issue type can have it's own default
  estimate. `default_hours.default` sets the hours of the other types, or else 40.
- A setting such as `holidays` below a `[section]` line in `gantt.toml` stops the run with an error
  that names it. Before, TOML read it as part of that section, and the setting was lost without a
  warning.

### Changed

- The sections above and below the Gantt chart use the font, text sizes, colors and lines of the
  chart. The table under the trend chart has the header and the row lines of the grid of the chart.

### Fixed

- When comparing to an earlier baseline, Done stories that were part of that plan but no longer part 
  of the config were not shown. Jira smurf now shows all Done stories that were part of earlier runs.

## Week of 2026-11-30

### Changed

- Only the remaining work of a started story is planned, and never before today. The done part takes
  no time from anyone and is drawn just before the remaining work.
- The planner works in parts of a day: a story can end during a day, and the next story of that
  person starts at that moment. The hours left on the last day of a story are no longer lost.
- The Moved column shows whole working days. The `moved_rounding` setting in `[visuals]` sets
  another step, such as `0.1` for one decimal.
- Open work is planned from the moment the chart is made, not from the start of the day. The today
  marker shows that moment, with its date as label, such as `Dec-01`, and the **Today** button
  scrolls to it.

### Added

- The HTML export gives each row the color of its status from `[status_colors]`, as the Gantt chart
  does. It reads `gantt.toml`, or the file given with `-c`.
- Budget charts below the Gantt chart: a line chart per epic with the Baseline, Spent and EAC in
  hours per week. Epics with a status in `budget_statuses` show a chart, and **Show done stories**
  shows all of them. The `[visuals]` settings `show_trend` and `show_budget` turn the trend chart
  and the budget charts off.
- `import_hours.py` copies the hours of a Qics export to Jira worklogs on epics. It makes a dry run
  unless `--apply` is given. Rows before 2 November 2026 are never imported.
- The `[columns]` table sets the columns of the chart and of the exports, their order and their
  titles. The chart can also show the assignee, the due date, the planned dates and the hours left.
- A story without points uses its Original estimate from Jira. When both estimates are set,
  `estimate_source = "hours"` uses the Original estimate. The default, `"points"`, uses story
  points.
- The `show_age` setting hides the age badge of open stories with `show_age = false`.
- A read-only API token with the scope `read:jira-work` works. The tool sends its calls through the
  Atlassian gateway when the token has scopes. The getting started page explains how to make one.
- Pointing at the red diamond of a due date shows the date, such as "Due 2026-12-09".
- The `demo` folder builds a chart from made-up Jira data, without a Jira connection, and makes the
  README screenshot again with one command.
- The `progress_from_time_spent` setting uses the hours logged in Jira as the progress of an open
  story. The tooltip shows those hours against the estimate.
- `--generate-config` writes a first `gantt.toml` from Jira, with the team, the statuses, the open
  epics, the story points field and the sprint field. It never overwrites an existing file.

### Fixed

- A chart on another web server than `serve`, such as a Google Apps Script web app, no longer shows
  the **Refresh from Jira** button, which did not work there.

### Removed

- The `csv` and `html` exports always have every story, because a hidden story is easy to miss.
  `JIRA_EXCLUDE_STATUSES` no longer leaves statuses out, and `JIRA_HIGHLIGHT_RULES` no longer colors
  rows. A run warns when either variable is still set.

## Week of 2026-11-23

### Added

- The **Today** button, left of the search box, scrolls the timeline to the current day.
- The **Compare with plan** list compares the chart with any earlier plan. The chart URL stores your
  selection as `?compare=YYYY-MM-DD`.
- The date header marks holidays and the days off of team members. An absence of five working days
  or more is one bar.
- Each Jira space has a header row above its epics, with `use_backlog_order`. The table under the
  trend chart has the same rows, and its row for the whole plan is bold.
- For a story that is done since the compared plan, the Moved column shows how much earlier or later
  it finished.
- Clicking an epic in the Story column collapses or expands it.
- New settings: `workdays`, `group_by_space`, and in `[visuals]` `days_off_bar_from`, `holiday_icon`
  and `enable_vacation_banners`.
- The `issue_types` setting plans other Jira issue types too, such as bugs and tasks. The default is
  only stories, because bugs are normally part of the overhead in the velocity.

### Changed

- An open story waits for its Start date in Jira, or for the Start date of its epic.
- With `use_backlog_order`, the epics are sorted by Jira space and then by rank, and the stories of
  an epic follow the Jira rank.
- The timeline has 300 pixels of room after the last bar, so the text next to it can be read.
- `--since` only picks the plan to compare with when the chart opens. The **Show changes since …**
  checkbox is gone.
- The `velocity` output names the type of the finished issues without points, such as "2 finished
  bugs".

### Fixed

- The vertical line under the mouse stays under the mouse after you scroll the Day or Week view.
- Fit All marks its own button, not the button of the scale it picked.
- With done stories hidden, the plan of an epic no longer looks later than it is.
- An epic without stories no longer makes its space look much later in the Moved column.

## Week of 2026-11-16

### Added

- A search also shows the stories that a filter hides, such as done stories.
- The rows that a search finds have a frame in the search color, set with `search_color`.
- `behind_baseline_blink` makes the outline of a story behind the baseline blink.
- The output of `velocity` has a Stories column.

### Changed

- A run is much faster: the status history comes from Jira in one call, and the stories and icons
  are fetched 4 at a time.
- The whole row under the mouse is darker.
- The info popup shows only over a bar or a title, just under the row.
- The baseline bar has the dark shade of the bar color.
- The search count is under the search box, so the box no longer moves.
- A failed refresh shows as one red line under the button, with a × to close it.
- The points in the output of `velocity` have one decimal.

### Fixed

- The date next to a bar is its last day, not the day after.
- Only a click on a bar opens the story in Jira, not a click on the text next to it.

## Week of 2026-11-09

### Added

- `[[badges]]` mark the epics where a Jira field has a value, such as a "Paid Feature" checkbox. The
  search finds epics by their badges.
- The `exclude` setting leaves stories or whole projects out of the chart.
- The `[visuals]` section, with `past_due_blink`, `past_due_color` and `behind_baseline_color`.
- `gantt.example.toml` has the holidays of 2028.

### Changed

- The `impl` badge counts only the days in the implementation status or a later one.
- A story assigned to someone outside the team stays with that person, on their own row.
- Stories without an epic are at the top of the chart.
- A story behind the baseline has a yellow outline, not a red one.
- The search is faster, because it waits until you stop typing.
- A filter keeps the scale you picked and the dates in view.
- A printed chart keeps its bar colors and row backgrounds.
- The tool warns when it cannot read the list of Jira fields.

### Fixed

- The blinking red outline on work that ends after its due date is back.

## Week of 2026-11-02

### Added

- The `serve` command shows the chart on this computer, with a **Refresh from Jira** button.
- The `implementation_status` setting adds an `impl` badge to stories in implementation.
- Open stories show their age in a badge.

### Changed

- The Points column shows story points as badges, and epic rows have a blue-grey background.
- The Story point estimate field is used when a story has no story points.
- `use_backlog_order` also orders the epic rows.

### Removed

- The Rank column, the Sprint filter, and the `order_epics_by_rank` and `assign_by_epic` settings.
- The blinking red outline on work past its due date was removed by mistake. It came back the next
  week.

## Week of 2026-10-26

### Added

- The first version exports the stories of a project as CSV or as an HTML table, and plans them in a
  Gantt chart.
- The plan takes days off, holidays, `in_team` periods and `auto_assign` into account.
- Dependencies come from `depends_on` and from Jira links, and the chart draws them as arrows.
- `--history` stores each plan, `--since` compares with an earlier one, and a trend chart shows the
  end dates of the epics.
- Done stories are placed on the days they were worked on, from their Jira history.
- `use_backlog_order` plans in Jira backlog order, with started and sprint stories first.
- Due dates show as red diamonds, and work that ends later has a blinking red outline.
- An epic without stories shows from its Start date to its Due date.
- The chart has row colors per status, Jira issue type icons, Points and Sprint columns, a team
  member filter, and Collapse all and Expand all buttons.
- The `velocity` command measures the hours per story point.
- `generate-gantt.sh` uses the Python of `.venv` when there is one.
- The documentation explains velocity and how to share a chart from Google Drive.
