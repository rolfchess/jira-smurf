# How scheduling works

The planner turns story points into hours, orders the work, and assigns it to available people.

## Estimates and order

The estimate of a story is `points × velocity`, or its Original estimate in hours from Jira. When a
story has both, `estimate_source` decides which one counts, as
[planning configuration](configuration.md#plan-settings) explains. Stories with neither use
`default_hours`, which can give other hours per issue type. Remaining hours are the estimate
multiplied by the status's remaining percentage.
With `progress_from_time_spent`, the remaining hours of an open story with hours logged in Jira are
the estimate minus those hours. Epic estimates are ignored; an epic spans its stories.

`issue_types` controls which work the planner pulls from epics and sprints. It includes only stories
by default. Time spent on bugs is already reflected in the team’s measured velocity. Add `"Bug"` or
`"Task"` to `issue_types` to schedule those issues explicitly. The same estimate rules apply to all
included issue types, except that an issue without an estimate uses the hours of its type when
`default_hours` lists the type, such as `default_hours.Bug = 8`.

Work is grouped before it is ordered:

1. done stories;
2. started stories;
3. stories in the active sprint;
4. all remaining stories.

Within those groups, the default order is configured epics, individual stories, then sprint stories.
With `use_backlog_order = true`, Jira rank determines story order, both for planning and for the
order of the stories within an epic in the chart. Epics are listed by the name of their Jira space
first, and by Jira rank within each space. With `group_by_space = false`, the epics are listed by
Jira rank only, without a header row per space.

A dependency must finish before the dependent story starts. Dependencies can come from `depends_on`
or from Jira link types listed in `dependency_links`. An open issue outside the plan that blocks a
planned story is added to the plan, so the story waits for it.

## External work

An issue with a value in `processing_time_field` is
[external work](configuration.md#groups-and-external-work), in an epic, a group or a sprint. It is
planned in weekdays, Monday to Friday, not in hours of the team. It never starts in a weekend:

- an open item starts when the work it waits for is done, at the earliest now and on the Start date of
  the item or of its epic or group, and ends its processing time later;
- a started item runs from the day it reached `work_starts_at` (or a status above 0%). While it is
  open, it does not end before now, so the work that waits for it moves along;
- a done item is placed on the days of its status history, as a done story is.

An external item is never given to a team member, also when it has a Jira assignee. Its bar has a
dashed outline and the Remaining column shows its days left, such as `14d`. Its tooltip shows only its
own Start date from Jira.

## Assignment

- A story with a Jira assignee stays with that person.
- An assignee outside `[team]` gets a separate row with eight hours on each day in `workdays` and
  only global holidays off.
- An unassigned story goes to the eligible member who can finish it first.
- With `auto_assign = false`, unassigned work is scheduled sequentially under “Unassigned,” with
  eight hours on each day in `workdays`.
- A member who leaves before completing a story is skipped when another member can finish it.
- A story assigned in Jira to someone with no working hours left in the plan, for example because
  they left the team, is planned as an unassigned story, and the run prints a warning.
- A done story keeps its Jira assignee and consumes no future capacity.

Automatically assigned stories receive an `AUTO` badge in the chart.

## Dates and status history

The planner works in parts of a day. A person's hours on a day are spread over that whole day, so
with eight hours a day, a story of 12 hours that starts on a Monday ends at noon on Tuesday, and the
next story of that person starts at that moment. Done stories and Start dates use whole days.

The earliest time the planner can schedule open work is when it generates the chart. The Today
marker shows that time. A story that has not started yet also waits for its Start date in Jira, or,
when it has none, for the Start date of its epic. The planner takes stories in order, so stories
ranked lower for the same person come after it, even when that person is free before the Start date.
A started or done story is not moved. The tooltip shows the Start date used.

Only the remaining hours of a started story are planned. The done part takes no capacity: it is
drawn before the planned start of the remaining work, so the progress fill of the bar ends where the
remaining work starts. For a story that is worked on now, that is the moment the chart is made. For
a second started story of the same person, it is the moment the first one is expected to be done.

When `implementation_status` is configured, time already spent at that status or later is deducted
from the remaining estimate, up to the moment the chart is made. Periods after a story moves back to
an earlier status do not count. When the progress of a story comes from its hours logged in Jira,
those hours are used and the days in the status are not deducted.

Done work is placed from Jira history. It starts when it first reaches a status above 0%, and ends
when it first reaches a status at 100%, such as `Deployed to Acceptance` before `Done`. When a story
left the 100% statuses and came back, it ends on its last return. `work_starts_at` does not change
these dates. If the history is incomplete, the story is placed at the plan's start.

The critical path is the chain of open stories that sets the end of the plan. It starts at the story
that ends last, and goes back through each story that decides when it starts. A story starts when it
does because of one of these reasons: the same person is busy with another story until then (shown
as "after A-1 (Alice)"), a story it depends on ends then ("blocked by B-1"), its Start date is
that day ("waits for its Start date 2027-01-06"), the plan starts then ("starts at the plan start"),
or the person was not working until then ("waits for Alice to be available"). A story without a
reason starts now. When two reasons end at the same moment, both count, so the path can branch.
The path stops at a story whose reason is not another story.

## Epics and Jira project types

An epic runs from its first story to its last. An empty epic is shown from its Jira Start date to
Due date without reserving team capacity; it is omitted when both dates are absent.

The tool supports both Jira project models: a team-managed story links to its epic through `parent`,
while a company-managed story commonly uses Epic Link (`customfield_10014`). Stories without an epic
appear in “(No Epic)” at the top of the chart.

Next: [use the generated chart](gantt-chart.md).
