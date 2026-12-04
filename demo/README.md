# Demo

The demo builds a Gantt chart from made-up Jira data, so you can try a change to the chart without
a Jira connection. It is also the source of the screenshot and of the demo chart that the main
README links to.

`demo.py` replaces the Jira calls of `jira_smurf.py` with the stories in the script, and runs the
planner on five days from 2 October to 13 November 2026. Those runs make the earlier plans for the
**Compare with plan** list and the trend chart. The chart of 13 November is compared with the plan
of 10 November. Between those two plans, three stories are added and one is removed, SHOP-25 gets
more points, SHOP-26 is blocked, and SHOP-62 gets fewer points, so it and the stories after it end
earlier than planned. The settings are in `demo.toml`.

The chart in `demo/plannings/gantt.html` is committed, so that GitHub Pages can show it. When a
change to `jira_smurf.py` changes the chart, run `demo.py` and commit the new chart with it.

To build the chart and open it:

```sh
python3 demo/demo.py
open demo/plannings/gantt.html
```

The chart is the plan of 13 November 2026 at 10:00, and the today marker and the **Today** button
show that moment. The plan comparison still uses the real current day.

To make the README screenshot again, install Playwright once and run the screenshot script. It
builds the chart, sets the browser clock to 13 November 2026, and saves
`documentation/example-gantt.png`.

```sh
pip install playwright
playwright install chromium
python3 demo/screenshot.py
```
