# Demo

The demo builds a Gantt chart from made-up Jira data, so you can try a change to the chart without
a Jira connection. It is also the source of the screenshot in the main README.

`demo.py` replaces the Jira calls of `jira_smurf.py` with the stories in the script, and runs the
planner on four days from 2 October to 13 November 2026. Those runs make the earlier plans for the
**Compare with plan** list and the trend chart. The settings are in `demo.toml`.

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
