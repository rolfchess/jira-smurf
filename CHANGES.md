# Changes

The tool has no version numbers yet. This file lists what changed each week, newest first.

## Week of 2026-12-14

### Added

- The Gantt title links to the project via **powered by jira-smurf**.
- Jira Data Center and Server work too, with a personal access token or a username and password. [Jira Data Center](documentation/getting-started.md#jira-data-center)
- Filter stories across epics, groups, sprints and earlier plans with `components`. Set `JIRA_COMPONENTS_FIELD` to use a custom Jira field. [Components](documentation/configuration.md#components)
- `--generate-config` suggests available Jira components.
- Non-epic entries in `[epics]` group their subtasks. Use `group_links` to add linked issues and `group_types` to limit eligible types.
- `group_end_marker`, `due_marker` and `end_marker` per entry choose the marks at bar ends and due dates.
- The browser remembers the zoom, filters, critical path, compared plan and team members per Jira project.
- `[[badges]]` mark stories, tasks and bugs too. Use `issue_types` to limit a badge to some issue types.
- `processing_time_field` schedules external work in weekdays, ordered by blocking links. Dashed bars mark work excluded from team capacity, velocity and budgets.
- Set hours per story point for planning and auto-assignment with `velocity` in `[team."Name"]`.
- `show_date_filter` enables **From**/**to** filtering at every scale and works with the team member and done-story filters.
- `workload_until` extends available-hours reporting to a date or relative period.
- `show_capacity_table` adds available hours by day, week or month, plus a total.

### Changed

- **Today**, **Show done stories**, **Critical path** and **Export PDF** are icon buttons, with their names in the tooltips.
- **Compare with plan** is one button with an icon and the date of the compared plan, and a list of plans.
- **Changes since the plan of** is a section that opens and closes, like the other sections below the chart.
- The browser remembers which sections below the chart are open.
- The workload section is called **Workload per team member**.
- The table of **Planned end date per run** compares with the plan chosen in **Compare with plan**.
- **Collapse all** and **Expand all** are icon buttons at the left of the Story header, above the arrows of the rows.
- The date filter is the **Filtered** zoom button, with a list of saved date ranges. The PDF and its file name show the date range.
- The zoom buttons form one control. **Today** sits left of them, and **Export PDF** right of the search box.
- The Gantt page shares chart typography and control styles, with a wrapping toolbar. [Page styles](documentation/page-styles.md)
- Budget charts render at 540 × 220 px and the trend chart stays 900 px wide. Axis labels match the Gantt header.
- HTML exports share Gantt styles and include the project and date in the page title.
- Chart rows and bars reach the borders, with overlay scrollbars and no trailing workload gap.
- Done bars start at the first status above 0%. Bars and budgets end at the first 100% status or the last return to 100% after reopening.
- `work_starts_at` now applies only to open stories.
- Open blockers linked through `dependency_links` are scheduled even when omitted from the configuration.
- Zoom keeps the date at the left edge in view.
- Invalid `default_hours` issue types trigger a warning with the current `issue_types` and a fix.
- The Gantt and workload sections share the same mouse date marker.
- **Critical path** outlines the epics of critical stories.
- Budget charts show only completed weeks.

### Fixed

- Fixed a demo crash when sample epics have no components.
- Jira connection failures show a short message naming the server in both the CLI and **Refresh from Jira**.

## Week of 2026-12-07

### Added

- **Critical path** outlines work that determines the plan end, fades other work and explains start dates in tooltips. Set the outline with `critical_path_color`.
- **Export PDF** prints the entire current view and supporting sections on one page.
- **Workload per developer** shows planned work, time off and available time in a collapsible, scrollable timeline.
- Workload bars mark weekends and days off in day and week views, and use `days_off_bar_from` for absences in month and quarter views.
- Configure workload visibility with `show_workload` and colors with `workload_work_color`, `workload_off_color` and `workload_available_color`.
- **Budget per epic** is collapsible and starts open.
- **Planned end date per run** collapses its chart and table together and starts closed.
- `--history` keeps done stories from earlier plans even when absent from the configuration.
- `default_hours` accepts per-issue-type estimates, with `default_hours.default` or 40 hours as the fallback.
- Misplaced top-level TOML settings trigger an error that names the setting.

### Changed

- Sections around the Gantt chart share its styles, including the trend table.

### Fixed

- Baseline comparisons include done stories from earlier runs even when absent from the configuration.

## Week of 2026-11-30

### Changed

- Started stories schedule only remaining work, from today onward. Completed work is shown separately and uses no capacity.
- The next story can start as soon as the previous one finishes, even partway through a workday.
- **Moved** defaults to whole working days. Set a different increment with `moved_rounding`.
- Open work is scheduled from chart generation time, and **Today** scrolls to the dated marker for that time.

### Added

- HTML exports use `[status_colors]` from `gantt.toml` or the file passed with `-c`.
- Epic budget charts show weekly Baseline, Spent and EAC hours. `budget_statuses` filters epics, and **Show done stories** includes them all.
- `show_trend` and `show_budget` control chart visibility.
- `import_hours.py` imports Qics hours from 2 November 2026 onward as epic worklogs. Use `--apply` to write to Jira.
- `[columns]` configures chart and export columns, order and titles. Chart options include assignee, due date, planned dates and remaining hours.
- Jira Original estimate is the fallback when points are missing. Set `estimate_source = "hours"` to prefer it.
- The `show_age` setting hides the age badge of open stories with `show_age = false`.
- Scoped read-only tokens with `read:jira-work` use the Atlassian gateway.
- Pointing at the red diamond of a due date shows the date, such as "Due 2026-12-09".
- The demo builds a chart and regenerates the README screenshot from sample data without Jira.
- `progress_from_time_spent` uses logged Jira hours for open-story progress and shows them against the estimate.
- `--generate-config` creates a starter `gantt.toml` with the team, statuses, open epics and Jira field mappings, preserving existing files.

### Fixed

- **Refresh from Jira** appears only on charts hosted by `serve`.

### Removed

- CSV and HTML exports include every story. Setting the retired `JIRA_EXCLUDE_STATUSES` or `JIRA_HIGHLIGHT_RULES` variables triggers a warning.

## Week of 2026-11-23

### Added

- The **Today** button, left of the search box, scrolls the timeline to the current day.
- **Compare with plan** selects an earlier plan and stores it in the URL as `?compare=YYYY-MM-DD`.
- The date header marks holidays and time off, with absences of five working days or more shown as one bar.
- With `use_backlog_order`, Jira space headers appear above epics and in the trend table, which bolds the plan total.
- **Moved** shows how early or late a story finished compared with the selected plan.
- Clicking an epic in the Story column collapses or expands it.
- Added `workdays`, `group_by_space` and the visual settings `days_off_bar_from`, `holiday_icon` and `enable_vacation_banners`.
- `issue_types` adds planning for bugs, tasks and other Jira issue types. The default is stories only.

### Changed

- An open story waits for its Start date in Jira, or for the Start date of its epic.
- With `use_backlog_order`, epics sort by space and rank, and stories sort by rank within each epic.
- The timeline has 300 pixels of room after the last bar, so the text next to it can be read.
- `--since` sets the initial comparison plan. The **Show changes since …** checkbox was removed.
- `velocity` reports finished issues without points by issue type.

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

- Runs fetch status history in one Jira call and fetch stories and icons four at a time.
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

- `[[badges]]` adds searchable epic badges based on Jira field values.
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
- The blinking red outline for overdue work was removed and restored the following week.

## Week of 2026-10-26

### Added

- The first version adds CSV and HTML story exports and Gantt planning.
- The plan takes days off, holidays, `in_team` periods and `auto_assign` into account.
- Dependencies come from `depends_on` and from Jira links, and the chart draws them as arrows.
- `--history` saves plans, `--since` compares them and the trend chart shows epic end dates.
- Done stories are placed on the days they were worked on, from their Jira history.
- `use_backlog_order` plans in Jira backlog order, with started and sprint stories first.
- Due dates show as red diamonds, and work that ends later has a blinking red outline.
- An epic without stories shows from its Start date to its Due date.
- The Gantt chart has status colors, Jira issue icons, Points and Sprint columns, a team member filter and bulk expand/collapse controls.
- The `velocity` command measures the hours per story point.
- `generate-gantt.sh` uses the Python of `.venv` when there is one.
- The documentation explains velocity and how to share a chart from Google Drive.
