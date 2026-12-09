#!/bin/sh
# Serve the Gantt chart at http://localhost:8000/ with a button to refresh it from Jira.
# Each refresh stores the plan snapshot and the chart in plannings/, like generate-gantt.sh.
# Extra arguments go to the serve command, for example: --since --port 8080
set -e
cd "$(dirname "$0")"
# Use the virtual environment in .venv when there is one
python=python3
[ -x .venv/bin/python ] && python=.venv/bin/python
exec "$python" jira_smurf.py serve -c gantt.toml --history plannings "$@"
