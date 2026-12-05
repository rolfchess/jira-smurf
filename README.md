[![jira-smurf turns your Jira Cloud project into an interactive Gantt chart](documentation/social-cards/social-preview.png)](https://github.com/rolfchess/jira-smurf)

`jira-smurf` is a command-line tool to provide a clear overview of your Jira Cloud project(s). It
can:

- export a project's stories as CSV or HTML;
- schedule stories across a team and create an interactive Gantt chart;
- compare plans over time; and
- calculate the team's historical hours per story point.

A preview of what a generated Gantt chart looks like can be viewed
[here](https://rolfchess.github.io/jira-smurf/demo/plannings/gantt.html). The same made-up project
also has an [HTML export](https://rolfchess.github.io/jira-smurf/demo/plannings/stories.html), a
[CSV export](demo/plannings/stories.csv) and the [velocity](demo/plannings/velocity.txt) of its team.

**Note:** We currently do not support on-premise Jira (yet), as it seems to offer different APIs.

## Compared with Jira apps

Several apps on the Atlassian Marketplace draw Gantt charts for Jira. The table compares
`jira-smurf` with the most installed of them and with Atlassian's own Plans and Timeline. Most of
those apps let you edit the plan in the chart. `jira-smurf` is made to answer when the work will be
done and what changed since the last plan: one page shows the plan per person, the progress inside
each bar, how far each story moved, the end-date trend and the budget of each epic.

|                                                               |  jira-smurf | [Jira Plans][plans] | [Jira Timeline][timeline] | [BigPicture][bigpicture] | [Structure Gantt][structure] | [WBS Gantt-Chart][wbs] | [TeamBoard ProScheduler][teamboard] |
| ------------------------------------------------------------- | :---------: | :-----------------: | :-----------------------: | :----------------------: | :--------------------------: | :--------------------: | :---------------------------------: |
| Gantt chart of epics and stories                              | ![yes][yes] |     ![yes][yes]     |        ![yes][yes]        |       ![yes][yes]        |         ![yes][yes]          |      ![yes][yes]       |             ![yes][yes]             |
| Free                                                          | ![yes][yes] |      ![no][no]      |        ![yes][yes]        |        ![no][no]         |          ![no][no]           |   ![partly][partly]    |          ![partly][partly]          |
| Open source                                                   | ![yes][yes] |      ![no][no]      |         ![no][no]         |        ![no][no]         |          ![no][no]           |       ![no][no]        |              ![no][no]              |
| Jira Cloud                                                    | ![yes][yes] |     ![yes][yes]     |        ![yes][yes]        |       ![yes][yes]        |         ![yes][yes]          |      ![yes][yes]       |             ![yes][yes]             |
| Jira Data Center (on-premise)                                 |  ![no][no]  |     ![yes][yes]     |        ![yes][yes]        |       ![yes][yes]        |         ![yes][yes]          |      ![yes][yes]       |             ![yes][yes]             |
| Runs inside Jira                                              |  ![no][no]  |     ![yes][yes]     |        ![yes][yes]        |       ![yes][yes]        |         ![yes][yes]          |      ![yes][yes]       |             ![yes][yes]             |
| Change dates by dragging bars                                 |  ![no][no]  |     ![yes][yes]     |        ![yes][yes]        |   ![unknown][unknown]    |         ![yes][yes]          |      ![yes][yes]       |         ![unknown][unknown]         |
| Plans stories across the team automatically                   | ![yes][yes] |  ![partly][partly]  |    ![unknown][unknown]    |    ![partly][partly]     |      ![partly][partly]       |  ![unknown][unknown]   |          ![partly][partly]          |
| Durations from story points and hours per point               | ![yes][yes] |  ![partly][partly]  |    ![unknown][unknown]    |    ![partly][partly]     |     ![unknown][unknown]      |  ![unknown][unknown]   |         ![unknown][unknown]         |
| Working hours per person and weekday, days off, holidays      | ![yes][yes] |      ![no][no]      |    ![unknown][unknown]    |       ![yes][yes]        |      ![partly][partly]       |   ![partly][partly]    |          ![partly][partly]          |
| Dependencies from Jira links move the plan                    | ![yes][yes] |     ![yes][yes]     |         ![no][no]         |       ![yes][yes]        |         ![yes][yes]          |      ![yes][yes]       |             ![yes][yes]             |
| Compare with any earlier plan: moved, new and removed stories | ![yes][yes] |      ![no][no]      |    ![unknown][unknown]    |    ![partly][partly]     |      ![partly][partly]       |   ![partly][partly]    |          ![partly][partly]          |
| Trend of the planned end date                                 | ![yes][yes] | ![unknown][unknown] |    ![unknown][unknown]    |   ![unknown][unknown]    |     ![unknown][unknown]      |  ![unknown][unknown]   |         ![unknown][unknown]         |
| Progress inside the bars                                      | ![yes][yes] | ![unknown][unknown] |     ![partly][partly]     |   ![unknown][unknown]    |     ![unknown][unknown]      |   ![partly][partly]    |         ![unknown][unknown]         |
| Due dates on the chart                                        | ![yes][yes] | ![unknown][unknown] |     ![partly][partly]     |   ![unknown][unknown]    |         ![yes][yes]          |      ![yes][yes]       |             ![yes][yes]             |
| Budget per epic: baseline, spent and expected total           | ![yes][yes] | ![unknown][unknown] |    ![unknown][unknown]    |    ![partly][partly]     |     ![unknown][unknown]      |  ![unknown][unknown]   |          ![partly][partly]          |
| Import hours from a time registration system                  | ![yes][yes] | ![unknown][unknown] |    ![unknown][unknown]    |   ![unknown][unknown]    |      ![partly][partly]       |  ![unknown][unknown]   |         ![unknown][unknown]         |
| Measured hours per story point                                | ![yes][yes] | ![unknown][unknown] |    ![unknown][unknown]    |   ![unknown][unknown]    |     ![unknown][unknown]      |  ![unknown][unknown]   |         ![unknown][unknown]         |
| Interactive chart for people without a Jira account           | ![yes][yes] |  ![partly][partly]  |     ![partly][partly]     |   ![unknown][unknown]    |      ![partly][partly]       |   ![partly][partly]    |         ![unknown][unknown]         |
| Export stories as CSV or a spreadsheet                        | ![yes][yes] |     ![yes][yes]     |    ![unknown][unknown]    |    ![partly][partly]     |     ![unknown][unknown]      |      ![yes][yes]       |         ![unknown][unknown]         |

![yes][yes]: yes, ![partly][partly]: partly, ![no][no]: no, ![unknown][unknown]: the vendor's listing
and documentation do not say. The table is based on
the Marketplace listings and the vendors' documentation on 5 December 2026. 

Some partial answers need a word of explanation:

- WBS Gantt-Chart and TeamBoard ProScheduler are free for up to 10 users.
- Jira Plans plans by sprint, in story points per sprint, and assumes a 40-hour week for everyone.
  BigPicture, Structure Gantt and TeamBoard ProScheduler move dates for dependencies and overloaded
  people, but do not plan unassigned work across the team.
- The other apps show a saved baseline as a grey bar behind each task. In BigPicture, comparing with
  saved versions needs the Enterprise edition.
- Jira Plans and Timeline export a picture of the chart, Structure Gantt a PDF or image file and WBS
  Gantt-Chart an Excel file, so those charts can no longer be filtered or zoomed. A `jira-smurf`
  chart is one HTML file that works in any browser.
- The [hours import](documentation/hours-import.md) writes worklogs to Jira and reads Qics exports;
  the Gantt chart itself only reads.

[yes]: documentation/icons/yes.svg
[no]: documentation/icons/no.svg
[partly]: documentation/icons/partly.svg
[unknown]: documentation/icons/unknown.svg
[plans]:
  https://support.atlassian.com/jira-software-cloud/docs/how-does-the-auto-scheduler-in-advanced-roadmaps-work/
[timeline]:
  https://support.atlassian.com/jira-software-cloud/docs/what-is-the-timeline-view-and-how-do-i-use-it/
[bigpicture]:
  https://marketplace.atlassian.com/apps/1212259/bigpicture-ppm-portfolio-project-management-for-jira
[structure]:
  https://marketplace.atlassian.com/apps/1217809/gantt-charts-for-structure-ppm-jira-roadmaps-tempo
[wbs]:
  https://marketplace.atlassian.com/apps/1211768/wbs-gantt-chart-for-jira-enterprise-project-management
[teamboard]:
  https://marketplace.atlassian.com/apps/1223423/project-management-resource-planning-gantt-chart-for-jira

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

Add your Jira details to `.env`. The Gantt chart only reads from Jira, so give it a read-only API
token: create it with scopes and select only the read scopes, as
[rights of the API token](documentation/getting-started.md#rights-of-the-api-token) explains. The
[hours import](documentation/hours-import.md#write-access-to-jira) is the exception: it needs a
token that may write worklogs.

Then let the tool generate a first `gantt.toml` from your Jira project, or copy the example and
adapt it:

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
- [A demo chart without Jira](demo/README.md)
- [Changes](CHANGES.md)

## License

[MIT](LICENSE)

You can also read readme and all documents [github pages](https://rolfchess.github.io/jira-smurf/).
