[![jira-smurf turns your Jira Cloud project into an interactive Gantt chart](documentation/social-cards/social-preview.png)](https://rolfchess.github.io/jira-smurf/)

`jira-smurf` is a command-line tool for planning and reporting on Jira Cloud projects. Use it to:

- Export a project's stories as CSV or HTML.
- Schedule work across a team and create an interactive Gantt chart.
- Compare plans over time.
- Calculate the team's historical hours per story point.

**Try the demo:**
[Interactive Gantt chart](https://rolfchess.github.io/jira-smurf/demo/plannings/gantt.html) ·
[HTML export](https://rolfchess.github.io/jira-smurf/demo/plannings/stories.html) ·
[CSV export](demo/plannings/stories.csv) · [Velocity report](demo/plannings/velocity.txt)

`jira-smurf` supports Jira Cloud, and also Jira Data Center and Jira Server, which a company runs on its
own servers. See [Jira Data Center](documentation/getting-started.md#jira-data-center) for the settings.

## Compared with Jira apps

Several apps on the Atlassian Marketplace draw Gantt charts for Jira. This table compares
`jira-smurf` with popular Marketplace apps and Atlassian's Plans and Timeline. Most of these apps
let you edit the plan in the chart. With `jira-smurf`, one page shows who’s doing the work, each
story’s progress, and how far its dates moved since an earlier plan. The sections below the timeline
show the workload of each team member against their available hours, the projected end date over
time, and the budget for each epic.

|                                                               |      jira-smurf     | [Jira Plans][plans] | [Jira Timeline][timeline] | [BigPicture][bigpicture] | [Structure Gantt][structure] | [WBS Gantt-Chart][wbs] | [TeamBoard ProScheduler][teamboard] |
| ------------------------------------------------------------- | :-----------------: | :-----------------: | :-----------------------: | :----------------------: | :--------------------------: | :--------------------: | :---------------------------------: |
| Gantt chart of epics and stories                              |     ![yes][yes]     |     ![yes][yes]     |        ![yes][yes]        |       ![yes][yes]        |         ![yes][yes]          |      ![yes][yes]       |             ![yes][yes]             |
| Plans across several spaces                                   |     ![yes][yes]     |     ![yes][yes]     |         ![no][no]         |       ![yes][yes]        |         ![yes][yes]          |      ![yes][yes]       |             ![yes][yes]             |
| Free                                                          |     ![yes][yes]     |      ![no][no]      |     ![partly][partly]     |    ![partly][partly]     |          ![no][no]           |   ![partly][partly]    |          ![partly][partly]          |
| Open source                                                   |     ![yes][yes]     |      ![no][no]      |         ![no][no]         |        ![no][no]         |          ![no][no]           |       ![no][no]        |              ![no][no]              |
| Jira Cloud                                                    |     ![yes][yes]     |     ![yes][yes]     |        ![yes][yes]        |       ![yes][yes]        |         ![yes][yes]          |      ![yes][yes]       |             ![yes][yes]             |
| Jira Data Center (on-premise)                                 |     ![yes][yes]     |     ![yes][yes]     |     ![partly][partly]     |       ![yes][yes]        |         ![yes][yes]          |      ![yes][yes]       |             ![yes][yes]             |
| Runs inside Jira                                              |      ![no][no]      |     ![yes][yes]     |        ![yes][yes]        |       ![yes][yes]        |         ![yes][yes]          |      ![yes][yes]       |             ![yes][yes]             |
| Change dates by dragging bars                                 |      ![no][no]      |     ![yes][yes]     |        ![yes][yes]        |       ![yes][yes]        |         ![yes][yes]          |      ![yes][yes]       |             ![yes][yes]             |
| Plans stories across the team automatically                   |     ![yes][yes]     |  ![partly][partly]  |    ![unknown][unknown]    |   ![unknown][unknown]    |      ![partly][partly]       |  ![unknown][unknown]   |              ![no][no]              |
| Durations from story points, with measured hours per point    |     ![yes][yes]     |  ![partly][partly]  |    ![unknown][unknown]    |    ![partly][partly]     |      ![partly][partly]       |  ![unknown][unknown]   |         ![unknown][unknown]         |
| Hours per story point per person                              |     ![yes][yes]     |      ![no][no]      |    ![unknown][unknown]    |   ![unknown][unknown]    |     ![unknown][unknown]      |  ![unknown][unknown]   |         ![unknown][unknown]         |
| Working hours per person and weekday, days off, holidays      |     ![yes][yes]     |      ![no][no]      |    ![unknown][unknown]    |       ![yes][yes]        |         ![yes][yes]          |   ![partly][partly]    |             ![yes][yes]             |
| Workload and available hours per person                       |     ![yes][yes]     |  ![partly][partly]  |    ![unknown][unknown]    |       ![yes][yes]        |         ![yes][yes]          |   ![partly][partly]    |             ![yes][yes]             |
| Dependencies from Jira links move the plan                    |     ![yes][yes]     |     ![yes][yes]     |         ![no][no]         |       ![yes][yes]        |         ![yes][yes]          |      ![yes][yes]       |             ![yes][yes]             |
| Highlight the critical path                                   |     ![yes][yes]     |  ![partly][partly]  |    ![unknown][unknown]    |       ![yes][yes]        |         ![yes][yes]          |      ![yes][yes]       |             ![yes][yes]             |
| Compare with any earlier plan: moved, new and removed stories |     ![yes][yes]     | ![unknown][unknown] |    ![unknown][unknown]    |    ![partly][partly]     |      ![partly][partly]       |   ![partly][partly]    |          ![partly][partly]          |
| Trend of the planned end date                                 |     ![yes][yes]     | ![unknown][unknown] |    ![unknown][unknown]    |   ![unknown][unknown]    |     ![unknown][unknown]      |  ![unknown][unknown]   |         ![unknown][unknown]         |
| Progress inside the bars                                      |     ![yes][yes]     | ![unknown][unknown] |     ![partly][partly]     |       ![yes][yes]        |         ![yes][yes]          |   ![partly][partly]    |             ![yes][yes]             |
| Due dates on the chart                                        |     ![yes][yes]     |  ![partly][partly]  |     ![partly][partly]     |    ![partly][partly]     |         ![yes][yes]          |      ![yes][yes]       |             ![yes][yes]             |
| Budget per epic: baseline, spent and expected total           |     ![yes][yes]     | ![unknown][unknown] |    ![unknown][unknown]    |    ![partly][partly]     |     ![unknown][unknown]      |  ![unknown][unknown]   |          ![partly][partly]          |
| Import hours from a time registration system                  |     ![yes][yes]     | ![unknown][unknown] |    ![unknown][unknown]    |   ![unknown][unknown]    |      ![partly][partly]       |  ![unknown][unknown]   |         ![unknown][unknown]         |
| Interactive chart for people without a Jira account           |     ![yes][yes]     |  ![partly][partly]  |     ![partly][partly]     |   ![unknown][unknown]    |     ![unknown][unknown]      |   ![partly][partly]    |         ![unknown][unknown]         |
| Export stories as CSV or a spreadsheet                        |     ![yes][yes]     |     ![yes][yes]     |    ![unknown][unknown]    |    ![partly][partly]     |         ![yes][yes]          |      ![yes][yes]       |             ![yes][yes]             |
| Export the chart as a PDF                                     |     ![yes][yes]     |      ![no][no]      |         ![no][no]         |    ![partly][partly]     |         ![yes][yes]          |       ![no][no]        |             ![yes][yes]             |
| Saves the view settings between runs                          |     ![yes][yes]     |     ![yes][yes]     |     ![partly][partly]     |    ![partly][partly]     |     ![unknown][unknown]      |      ![yes][yes]       |             ![yes][yes]             |

![yes][yes]: yes, ![partly][partly]: partly, ![no][no]: no, ![unknown][unknown]: the vendor's
listing and documentation do not say. The table is based on the Marketplace listings and the
vendors' documentation on 16 December 2026.

Details behind the comparison:

- The Free plan of Jira, BigPicture on Jira Cloud, WBS Gantt-Chart and TeamBoard ProScheduler are
  free for up to 10 users.
- Jira Timeline shows the work of one space only. Jira Plans can plan across spaces, but only with a
  paid Premium or Enterprise plan. BigPicture, WBS Gantt-Chart and TeamBoard ProScheduler plan across
  spaces for free up to 10 users, and WBS Gantt-Chart shows each space as its own group of rows. So `jira-smurf`
  is the only tool here that plans across spaces for free, whatever the size of the team.
- Jira Plans plans by sprint, in story points per sprint, and gives every team member an equal share
  of the team's capacity. Structure Gantt can delay tasks so that nobody is overloaded, but it does
  not assign work. BigPicture and TeamBoard ProScheduler move dates only for dependencies, so you
  move work away from an overloaded person yourself.
- BigPicture, Structure Gantt, WBS Gantt-Chart and TeamBoard ProScheduler show the workload of each
  person against their capacity; WBS Gantt-Chart shows it as a percentage, not in hours. Of these,
  only Structure Gantt plans with it, and only when you run its resource leveling. Jira Plans plans
  with capacity per team and sprint, not per person. `jira-smurf` plans each story with the
  available hours of each person, and the **Workload per team member** section shows the result.
- The critical path is the chain of stories that decides when the plan is finished: when one of them
  is late, the whole plan is late. Jira Plans can show the issues that one issue depends on, but you
  have to pick that issue yourself, because Plans does not work out the critical path for you. In
  `jira-smurf`, the critical path also takes the workload of each person into account. When Alice
  has to finish one story before she can start the next, both stories can be on the critical path,
  even if they do not depend on each other in Jira. Point at a story on the path to see why it
  starts when it does.
- The other apps show a saved baseline as a grey bar behind each task. In BigPicture, comparing with
  saved versions needs the Enterprise edition.
- Jira Plans and Timeline export an image of the chart, and WBS Gantt-Chart an Excel file.
  Structure Gantt and TeamBoard ProScheduler export a PDF, and BigPicture only with the paid
  BigTemplate app. The **Export PDF** button of `jira-smurf` saves the whole chart as one PDF page
  through the print dialog of the browser. None of these files can be filtered or zoomed, but a
  `jira-smurf` chart is also one HTML file that works in any browser.
- The [hours import](documentation/hours-import.md) writes worklogs to Jira and reads Qics exports;
  the Gantt chart itself only reads.

<!-- prettier-ignore-start -->

[yes]: documentation/icons/yes.svg
[no]: documentation/icons/no.svg
[partly]: documentation/icons/partly.svg
[unknown]: documentation/icons/unknown.svg
[plans]: https://support.atlassian.com/jira-software-cloud/docs/how-does-the-auto-scheduler-in-advanced-roadmaps-work/
[timeline]: https://support.atlassian.com/jira-software-cloud/docs/what-is-the-roadmap/
[bigpicture]: https://marketplace.atlassian.com/apps/1212259/bigpicture-ppm-portfolio-project-management-for-jira
[structure]: https://marketplace.atlassian.com/apps/1217809/gantt-charts-for-structure-ppm-jira-roadmaps-tempo
[wbs]: https://marketplace.atlassian.com/apps/1211768/wbs-gantt-chart-for-jira-enterprise-project-management
[teamboard]: https://marketplace.atlassian.com/apps/1223423/project-management-resource-planning-gantt-chart-for-jira

<!-- prettier-ignore-end -->

## Quick start

You need Python 3.9 or newer. Clone this repository if you haven't already done so:

```bash
git clone https://github.com/rolfchess/jira-smurf.git
cd jira-smurf
```

Then install the dependencies and create the `.env` file:

```bash
pip install -r requirements.txt
cp .env.example .env
```

Add your Jira details to `.env`. Use a scoped, read-only API token for planning and exports. The
[token setup instructions](documentation/getting-started.md#rights-of-the-api-token) explain which
scopes to select. [Importing hours](documentation/hours-import.md#write-access-to-jira) requires
permission to write worklogs.

Generate an initial `gantt.toml` from your Jira project, or copy and adapt the example:

```bash
python jira_smurf.py --generate-config     # or: cp gantt.example.toml gantt.toml
```

Check the team, statuses and epics in `gantt.toml`, then try:

```bash
python jira_smurf.py csv -o stories.csv
python jira_smurf.py gantt -o gantt.html
python jira_smurf.py serve --history plannings
```

The local server opens the chart at `http://localhost:8000/` and adds a **Refresh from Jira**
button. Stop it with Ctrl+C.

## Documentation

- [Installation and commands](documentation/getting-started.md)
- [Planning configuration](documentation/configuration.md)
- [How scheduling works](documentation/planning.md)
- [Using the Gantt chart](documentation/gantt-chart.md)
- [Plan history and trends](documentation/history.md)
- [Measuring velocity](documentation/velocity.md)
- [Sharing a chart with Google Drive](documentation/sharing.md)
- [Importing hours from Qics](documentation/hours-import.md)
- [Generate the demo files without Jira](demo/README.md)
- [Styling the Gantt chart page and the HTML export](documentation/page-styles.md), for developers
- [Changes](CHANGES.md)

## License

[MIT](LICENSE)

The README and documentation are also available on
[GitHub Pages](https://rolfchess.github.io/jira-smurf/).
