# Installation and commands

## Requirements

- Python 3.9 or newer
- A Jira Cloud account and API token

Install the dependencies and create local configuration files:

```bash
pip install -r requirements.txt
cp .env.example .env
cp gantt.example.toml gantt.toml
```

Both local files are ignored by Git. Keep your API token in `.env`, never in source control.

Instead of copying the example, you can write a first `gantt.toml` from Jira once `.env` is filled
in, with `python jira_smurf.py --generate-config`. It never overwrites an existing file. See
[generate a configuration from Jira](configuration.md#generate-a-configuration-from-jira).

## Jira connection

Set these values in `.env`:

| Variable                  | Purpose                                                                                        |
| ------------------------- | ---------------------------------------------------------------------------------------------- |
| `JIRA_URL`                | Jira Cloud URL, such as `https://yourorg.atlassian.net`                                        |
| `JIRA_EMAIL`              | Atlassian account email                                                                        |
| `JIRA_API_TOKEN`          | Token from [Atlassian API tokens](https://id.atlassian.com/manage-profile/security/api-tokens) |
| `JIRA_PROJECT`            | Project key, such as `PROJ`                                                                    |
| `JIRA_STORY_POINTS_FIELD` | Optional story-points field; defaults to `story_points`, then tries `customfield_10016`        |
| `JIRA_SPRINT_FIELD`       | Optional sprint field; defaults to `customfield_10020`                                         |

Use `python jira_smurf.py fields` to find the story-points field.

### Rights of the API token

The tool only reads from Jira; it never creates or changes anything. Create a token with **Create
API token**, without scopes. Such a token has the same rights as the account that made it, so the
account needs only the **Browse projects** permission on `JIRA_PROJECT`, and on any other project
whose epics or stories are in the plan. A Jira user who may browse those projects has enough rights,
and no write permissions are needed. To be sure that the token cannot change anything, make it with an
account that has read-only access to those projects.

A token with scopes does not work: Atlassian only accepts such a token at a different address,
`https://api.atlassian.com/ex/jira/<cloud ID>`, and the tool uses `JIRA_URL` both for its API calls
and for its links to Jira.

## Commands

```bash
# Write a first gantt.toml, or another file, from Jira
python jira_smurf.py --generate-config
python jira_smurf.py --generate-config other.toml

# Export stories
python jira_smurf.py csv
python jira_smurf.py csv -o stories.csv
python jira_smurf.py html -o stories.html

# Create or serve a chart
python jira_smurf.py gantt -o gantt.html
python jira_smurf.py gantt -c other.toml -o gantt.html
python jira_smurf.py serve --history plannings
python jira_smurf.py serve --port 8080 --no-open
python jira_smurf.py serve --history plannings --since

# Compare plans
python jira_smurf.py gantt -o gantt.html --history plannings --since
python jira_smurf.py gantt -o gantt.html --history plannings --since 2026-10-01

# Measure velocity
python jira_smurf.py velocity
python jira_smurf.py velocity --weeks 4
```

Run `python jira_smurf.py --help` or add `--help` after a command for all options. Progress is
written to standard error, so it does not end up in the exported output.

## Convenience script

On macOS, `./generate-gantt.sh` creates `plannings/gantt-YYYY-MM-DD.html`, stores plan history, and
opens the chart. It uses `.venv/bin/python` when available. Extra arguments are passed to `gantt`:

```bash
./generate-gantt.sh --since 2026-10-01
```

Next: [configure the plan](configuration.md).
