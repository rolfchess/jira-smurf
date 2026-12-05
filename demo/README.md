# Demo

The demo builds a Gantt chart from made-up Jira data, so you can try a change to the chart without
a Jira connection. It is also the source of the demo files that the main README links to.

`demo.py` replaces the Jira calls of `jira_smurf.py` with the stories in the script, and runs the
planner on five days from 2 October to 13 November 2026. Those runs make the earlier plans for the
**Compare with plan** list and the trend chart. The chart of 13 November is compared with the plan
of 10 November. Between those two plans, three stories are added and one is removed, SHOP-25 gets
more points, SHOP-26 is blocked, and SHOP-62 gets fewer points, so it and the stories after it end
earlier than planned. The settings are in `demo.toml`.

Three stories also have an Original estimate in hours, the time tracking field of Jira. SHOP-16 and
SHOP-34 have no points, so the plan uses their Original estimate. SHOP-42 has points as well, and
those count, because `demo.toml` keeps the default `estimate_source = "points"`. Because the demo
team works without sprints, `[columns]` in `demo.toml` shows an Hours column instead of the Sprint
column, both in the chart and in the exports.

After the plans, `demo.py` runs the other commands on the same stories, on 13 November. It writes
the CSV export to `stories.csv`, the HTML export to `stories.html` and the output of the velocity
command to `velocity.txt`. These exports have every story of the project, also those of the epic
"Product pages", which was finished before the plans. That epic is not in `demo.toml`, so it is not
in the chart, but its stories count for the velocity of the eight weeks before 13 November.

The chart and these three files in `demo/plannings` are committed, so that the README can link to
them and GitHub Pages can show the HTML files. When a change to `jira_smurf.py` changes one of them,
run `demo.py` and commit the new files with it.

To build the chart and open it:

```sh
python3 demo/demo.py
open demo/plannings/gantt.html
```

The chart is the plan of 13 November 2026 at 10:00, and the today marker and the **Today** button
show that moment. The plan comparison still uses the real current day.
