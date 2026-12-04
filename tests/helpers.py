"""Shared test helpers: a safe Jira environment and a TOML file writer."""
import os
import sys

os.environ.update({
    "JIRA_URL": "https://example.atlassian.net",
    "JIRA_EMAIL": "demo@example.com",
    "JIRA_API_TOKEN": "demo",
    "JIRA_PROJECT": "SHOP",
    "JIRA_STORY_POINTS_FIELD": "customfield_10016",
})
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jira_smurf as js  # noqa: E402,F401


def write_toml(tmpdir, text):
    """Write text to a TOML file in tmpdir and return its path."""
    path = os.path.join(tmpdir, "test.toml")
    with open(path, "w") as f:
        f.write(text)
    return path
