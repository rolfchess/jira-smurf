# Demo

The demo uses sample Jira data to generate an interactive Gantt chart, two story exports, and a
velocity report. You can open the generated files without a Jira account.

- [Interactive Gantt chart](https://rolfchess.github.io/jira-smurf/demo/plannings/gantt.html)
- [HTML story export](https://rolfchess.github.io/jira-smurf/demo/plannings/stories.html)
- [CSV story export](plannings/stories.csv)
- [Velocity report](plannings/velocity.txt)

## Generate the demo files

From the repository root, run:

```sh
python3 demo/demo.py
```

Open `demo/plannings/gantt.html` in your browser. The script recreates `demo/plannings/` and
writes the four demo files and the plan snapshots there. If a change to `jira_smurf.py` affects
the demo output, rerun the script and commit the updated demo files with your change.

## What the demo shows

`demo.py` supplies sample stories in place of Jira API responses. It runs the planner for five
dates between 2 October and 13 November 2026 to populate the **Compare with plan** menu and the
trend chart. The final chart shows the plan at 10:00 on 13 November and opens with 10 November
selected for comparison. Between those plans, three stories are added and one is removed. SHOP-25
gains points, SHOP-26 is blocked, and SHOP-62 loses points, so it and the stories scheduled after
it finish earlier. The chart's date marker and **Today** button use the time of the final plan.
The comparison uses the actual current date.

The settings are in [`demo.toml`](demo.toml). SHOP-16 and SHOP-34 have no story points, so the
planner uses their Original estimate from Jira. SHOP-42 has both estimates, so the default
`estimate_source = "points"` uses its story points. The demo team works without sprints, so
`[columns]` shows Hours in place of Sprint in the chart and exports.

The **Workload per team member** section counts the available hours for six months from the day of
the plan, with `workload_until = "6 months"`. It also has the table of available hours per day,
week or month, which `show_capacity_table = true` in `[visuals]` turns on.

The script also runs the export and velocity commands as of 13 November. The exports include
every story, including those from the completed **Product pages** epic. That epic is omitted
from the chart because it is outside the configured plan. Its completed stories still count
toward velocity for the eight-week reporting period.
