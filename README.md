[![jira-smurf turns your Jira Cloud project into an interactive Gantt chart](documentation/social-cards/social-preview.png)](https://github.com/rolfchess/jira-smurf)

`jira-smurf` is a command-line tool to provide a clear overview of your Jira Cloud project(s). It can:

- export a project's stories as CSV or HTML;
- schedule stories across a team and create an interactive Gantt chart;
- compare plans over time; and
- calculate the team's historical hours per story point.

A preview of what a generated Gantt chart looks like can be viewed 
[here](https://rolfchess.github.io/jira-smurf/demo/plannings/gantt.html).

**Note:** We currently do not support on-premise Jira (yet), as it seems to offer different APIs.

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
[hours import](documentation/hours-import.md#write-access-to-jira) is the exception: it needs a token
that may write worklogs.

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
- [A demo chart without Jira, and the screenshot above](demo/README.md)
- [Changes](CHANGES.md)

## License

[MIT](LICENSE)

You can also read readme and all documents [github pages](https://rolfchess.github.io/jira-smurf/).