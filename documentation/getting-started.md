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

To generate `gantt.toml` from Jira, fill in `.env` and run `python jira_smurf.py --generate-config`.
The command requires a new output file. See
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
| `JIRA_COMPONENTS_FIELD`   | Optional field with the components for `components`; defaults to `components`                  |

Use `python jira_smurf.py fields` to find the story-points field.

### Rights of the API token

Use a read-only token for the Gantt chart. The separate Qics import needs write permissions when you
run it with `--apply`. See [write access for the Qics import](hours-import.md#write-access-to-jira).

To make a read-only token:

1. Open your Atlassian account settings and go to **Security** → **API tokens** → **Create and
   manage API tokens**, or open
   [Atlassian API tokens](https://id.atlassian.com/manage-profile/security/api-tokens) directly.
2. Choose **Create API token with scopes**, give it a name and an expiry date, and pick the app
   **Jira**.
3. Show the **Classic** scopes and select all the read-only ones, such as `read:jira-work` and
   `read:jira-user`. Select no scope that starts with `write:` or `manage:`.
4. Copy the token into `JIRA_API_TOKEN` in `.env`. Atlassian shows it only once.

Atlassian explains these steps in
[Manage API tokens for your Atlassian account](https://support.atlassian.com/atlassian-account/docs/manage-api-tokens-for-your-atlassian-account/),
and lists what each scope allows in
[Jira scopes](https://developer.atlassian.com/cloud/jira/platform/scopes-for-oauth-2-3LO-and-forge-apps/).

Jira accepts a token with scopes only through the Atlassian gateway, at
`https://api.atlassian.com/ex/jira/<cloud ID>`. If the Jira site rejects the token, the tool looks
up the site’s cloud ID and retries through the gateway. The links in the chart and the exports still
use `JIRA_URL`.

A token made with **Create API token**, without scopes, also works. It has all the rights of your
account, however, including the right to change issues.

## Commands

```bash
# Write a first gantt.toml, or another file, from Jira
python jira_smurf.py --generate-config
python jira_smurf.py --generate-config other.toml

# Export stories
python jira_smurf.py csv
python jira_smurf.py csv -o stories.csv
python jira_smurf.py csv -c other.toml -o stories.csv
python jira_smurf.py html -o stories.html
python jira_smurf.py html -c other.toml -o stories.html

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
