#!/usr/bin/env python3
"""Export Jira Cloud stories as CSV or HTML, or plan them in a Gantt chart."""

import argparse
import base64
import contextlib
import csv
import glob
import heapq
import html
import http.server
import io
import json
import os
import re
import sys
import threading
import urllib.parse
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib

import requests
from dotenv import load_dotenv

load_dotenv()

JIRA_URL = os.environ.get("JIRA_URL", "").rstrip("/")
JIRA_EMAIL = os.environ.get("JIRA_EMAIL", "")
JIRA_USERNAME = os.environ.get("JIRA_USERNAME", "")  # Data Center only: log in with a username and password
JIRA_API_TOKEN = os.environ.get("JIRA_API_TOKEN", "")
JIRA_DEPLOYMENT = os.environ.get("JIRA_DEPLOYMENT", "")  # cloud or datacenter; empty to find out
EPIC_LINK_SETTING = os.environ.get("JIRA_EPIC_LINK_FIELD", "")  # Data Center: empty to find it in Jira
JIRA_PROJECT = os.environ.get("JIRA_PROJECT", "")
STORY_POINTS_FIELD = os.environ.get("JIRA_STORY_POINTS_FIELD", "story_points")
SPRINT_FIELD = os.environ.get("JIRA_SPRINT_FIELD", "customfield_10020")
COMPONENTS_FIELD = os.environ.get("JIRA_COMPONENTS_FIELD", "components")

PAGE_SIZE = 100
DEFAULT_ISSUE_TYPES = ("Story",)
DEFAULT_HOURS = 40  # the estimate of an issue without points and without an Original estimate
# These are the settings of gantt.toml that come before the first [section] line
TOP_LEVEL_SETTINGS = ("start_date", "workdays", "holidays", "auto_assign", "default_hours", "velocity",
                      "estimate_source", "work_starts_at", "progress_from_time_spent",
                      "implementation_status", "include_open_sprints", "include_future_sprints", "use_backlog_order",
                      "group_by_space", "show_age", "issue_types", "dependency_links", "budget_statuses", "exclude",
                      "components", "workload_until")


def issue_type_clause(issue_types):
    """Return the JQL condition for issues of the given Jira issue types, such as 'issuetype in ("Story")'."""
    names = ", ".join('"' + name.replace('"', '\\"') + '"' for name in issue_types)
    return f"issuetype in ({names})"


def issue_components(fields):
    """Return the names of the components of an issue, from the field in COMPONENTS_FIELD.

    The Jira field Components is a list of {"name": ...}. A custom field can be a select list with
    {"value": ...} options, one option or a list of them, or plain text.
    """
    value = fields.get(COMPONENTS_FIELD)
    values = value if isinstance(value, list) else [value]
    names = []
    for item in values:
        name = item.get("name") or item.get("value") if isinstance(item, dict) else item
        if isinstance(name, str) and name.strip():
            names.append(name.strip())
    return names


def has_component(fields, components):
    """Return True if an issue has one of the given lowercase component names, or if components is empty."""
    return not components or any(name.lower() in components for name in issue_components(fields))


def validate_config(require_project=True):
    """Stop with an error when a Jira setting is missing or wrong. JIRA_PROJECT is required only with require_project."""
    if JIRA_DEPLOYMENT.strip() and JIRA_DEPLOYMENT.strip().lower() not in DEPLOYMENTS:
        print(f"Error: JIRA_DEPLOYMENT is '{JIRA_DEPLOYMENT}'; use cloud or datacenter, or leave it out to "
              f"find it out", file=sys.stderr)
        sys.exit(1)
    names = ("JIRA_URL", "JIRA_API_TOKEN") + (("JIRA_PROJECT",) if require_project else ())
    missing = [var for var in names if not os.environ.get(var)]
    # Only Jira Cloud logs in with an email address
    if not missing and not os.environ.get("JIRA_EMAIL") and is_cloud():
        missing.append("JIRA_EMAIL")
    if missing:
        print(f"Error: missing environment variables: {', '.join(missing)}", file=sys.stderr)
        print("Copy .env.example to .env and fill in your values.", file=sys.stderr)
        sys.exit(1)


# DEPLOYMENTS maps each value of JIRA_DEPLOYMENT to whether it means Jira Cloud
DEPLOYMENTS = {"cloud": True, "datacenter": False, "data center": False, "data-center": False, "dc": False,
               "server": False, "onprem": False, "on-prem": False, "on-premise": False}
CLOUD_HOST_SUFFIXES = (".atlassian.net", ".jira.com")
_cloud = None
_cloud_lock = threading.Lock()


def is_cloud():
    """Return True for Jira Cloud and False for Jira Data Center or Server, as JIRA_DEPLOYMENT says, or
    else as the address of the site or its server info says."""
    global _cloud
    with _cloud_lock:
        if _cloud is None:
            setting = JIRA_DEPLOYMENT.strip().lower()
            host = (urllib.parse.urlsplit(JIRA_URL).hostname or "").lower()
            if setting in DEPLOYMENTS:
                _cloud = DEPLOYMENTS[setting]
            elif host.endswith(CLOUD_HOST_SUFFIXES):
                _cloud = True
            else:
                try:
                    resp = requests.get(f"{JIRA_URL}/rest/api/2/serverInfo", timeout=30)
                    # Jira Cloud always shows its server info, so a site that asks for a login is Data Center
                    if resp.status_code in (401, 403):
                        _cloud = False
                    else:
                        resp.raise_for_status()
                        _cloud = resp.json().get("deploymentType", "").lower() == "cloud"
                except (requests.ConnectionError, requests.Timeout):
                    raise  # an unreachable server gets the usual network message
                except (requests.RequestException, ValueError, AttributeError) as e:
                    print(f"Error: could not tell whether {JIRA_URL} is Jira Cloud or Data Center ({e}). "
                          f"Set JIRA_DEPLOYMENT=cloud or JIRA_DEPLOYMENT=datacenter in .env.", file=sys.stderr)
                    sys.exit(1)
        return _cloud


def api_version():
    """Return the version of the Jira REST API: 3 on Jira Cloud, and 2 on Data Center, which has no 3."""
    return "3" if is_cloud() else "2"


def jira_auth():
    """Return the keyword arguments for requests that log in to Jira.

    Jira Cloud takes the email address and API token. Data Center takes a personal access token, or
    with JIRA_USERNAME, that username and its password in JIRA_API_TOKEN.
    """
    if is_cloud():
        return {"auth": (JIRA_EMAIL, JIRA_API_TOKEN)}
    if JIRA_USERNAME:
        return {"auth": (JIRA_USERNAME, JIRA_API_TOKEN)}
    return {"headers": {"Authorization": f"Bearer {JIRA_API_TOKEN}"}}


_api_url = None
_api_url_lock = threading.Lock()


def jira_api_url():
    """Return the address for Jira API calls: JIRA_URL for Data Center or a Cloud token without scopes,
    or else the Atlassian gateway."""
    global _api_url
    with _api_url_lock:
        if _api_url is None and not is_cloud():
            _api_url = JIRA_URL
        if _api_url is None:
            resp = requests.get(f"{JIRA_URL}/rest/api/3/myself", timeout=30, **jira_auth())
            if resp.status_code != 401:
                resp.raise_for_status()
                _api_url = JIRA_URL
            else:
                # The cloud ID of a site is public, so this needs no login
                tenant = requests.get(f"{JIRA_URL}/_edge/tenant_info", timeout=30)
                tenant.raise_for_status()
                _api_url = f"https://api.atlassian.com/ex/jira/{tenant.json()['cloudId']}"
                print("The API token has scopes, so Jira is called through the Atlassian gateway", file=sys.stderr)
        return _api_url


def jira_request(method, path, params=None, body=None, timeout=30):
    """Make an authenticated request to the Jira REST API and return its JSON answer, or None without one."""
    url = f"{jira_api_url()}/rest/api/{api_version()}/{path}"
    resp = requests.request(method, url, params=params, json=body, timeout=timeout, **jira_auth())
    resp.raise_for_status()
    return resp.json() if resp.content else None


CLOUD_EPIC_LINK_FIELD = "customfield_10014"
EPIC_LINK_FIELD_TYPE = "com.pyxis.greenhopper.jira:gh-epic-link"
_epic_link_field = None
_epic_link_lock = threading.Lock()


def epic_link_field():
    """Return the ID of the Epic Link field of Data Center, or "" when Jira has none.

    This is JIRA_EPIC_LINK_FIELD, or else the field of that type in the field list of Jira, because
    its ID differs per site. Jira Cloud always has customfield_10014.
    """
    global _epic_link_field
    with _epic_link_lock:
        if _epic_link_field is None:
            if EPIC_LINK_SETTING or is_cloud():
                _epic_link_field = EPIC_LINK_SETTING or CLOUD_EPIC_LINK_FIELD
            else:
                try:
                    found = [f["id"] for f in jira_request("GET", "field")
                             if (f.get("schema") or {}).get("custom") == EPIC_LINK_FIELD_TYPE]
                except (requests.RequestException, ValueError, KeyError, TypeError) as e:
                    # The result is not remembered, so the next run, such as a refresh in serve, tries again
                    print(f"Warning: could not find the Epic Link field in Jira ({e}); set JIRA_EPIC_LINK_FIELD "
                          f"in .env", file=sys.stderr)
                    return ""
                if not found:
                    print("Warning: Jira has no Epic Link field, so no story belongs to an epic", file=sys.stderr)
                _epic_link_field = found[0] if found else ""
        return _epic_link_field


# A sprint as Data Center gives it: "com.atlassian.greenhopper.service.sprint.Sprint@1f2e[id=3,state=ACTIVE,...]".
# A value ends only where a known item starts, so a goal such as "Fix login, state=later" stays one value.
SPRINT_KEYS = ("id", "rapidViewId", "state", "name", "startDate", "endDate", "completeDate", "activatedDate",
               "sequence", "goal", "autoStartStop", "synced", "incompleteIssuesDestinationId")
SPRINT_TEXT_PART = re.compile(r"(?:^|,)(" + "|".join(SPRINT_KEYS) + r")=(.*?)(?=,(?:" + "|".join(SPRINT_KEYS)
                              + r")=|$)", re.DOTALL)


def sprint_from_text(text):
    """Return the sprint in a Data Center sprint text as a dict like Jira Cloud gives, or None when unreadable."""
    text, start = text.rstrip(), text.find("[")
    if start < 0 or not text.endswith("]"):
        return None
    parts = {key: (None if item == "<null>" else item) for key, item in SPRINT_TEXT_PART.findall(text[start + 1:-1])}
    number = parts.get("id") or ""
    return dict(parts, id=int(number) if number.isdigit() else 0, state=(parts.get("state") or "").lower())


def cloud_fields(fields):
    """Change the fields of a Data Center issue in place into the form Jira Cloud gives.

    The Epic Link moves to customfield_10014, sprints become dicts, and an issue without
    statuscategorychangedate gets its resolution date there.
    """
    # On Data Center a parent is the story of a sub-task, never the epic that Cloud gives as parent
    fields.pop("parent", None)
    link = epic_link_field()
    if link and link != CLOUD_EPIC_LINK_FIELD and link in fields:
        fields[CLOUD_EPIC_LINK_FIELD] = fields.pop(link)
    sprints = fields.get(SPRINT_FIELD)
    if isinstance(sprints, list) and any(isinstance(sprint, str) for sprint in sprints):
        fields[SPRINT_FIELD] = [sprint for sprint in (sprint_from_text(item) if isinstance(item, str) else item
                                                      for item in sprints) if isinstance(sprint, dict)]
    if not fields.get("statuscategorychangedate") and fields.get("resolutiondate"):
        fields["statuscategorychangedate"] = fields["resolutiondate"]


def cloud_answer(data):
    """Return a Data Center answer with its issues in the form Jira Cloud gives, for searches and single issues."""
    if isinstance(data, dict):
        for issue in data.get("issues") or ([data] if "key" in data else []):
            if isinstance(issue, dict) and isinstance(issue.get("fields"), dict):
                cloud_fields(issue["fields"])
    return data


def dc_field_list(fields):
    """Return a comma-separated field list with customfield_10014 changed into the Epic Link of Data Center."""
    link = epic_link_field()
    names = [name for name in fields.split(",") if name]
    names = [link if name == CLOUD_EPIC_LINK_FIELD else name for name in names if name != CLOUD_EPIC_LINK_FIELD or link]
    if "statuscategorychangedate" in names and "resolutiondate" not in names:
        names.append("resolutiondate")
    return ",".join(names)


def jira_get(path, params=None):
    """Make an authenticated GET request to the Jira REST API. A Data Center answer comes in the form of
    Jira Cloud."""
    if is_cloud():
        return jira_request("GET", path, params=params)
    if params and isinstance(params.get("fields"), str):
        params = dict(params, fields=dc_field_list(params["fields"]))
    return cloud_answer(jira_request("GET", path, params=params))


def network_error_message(error):
    """Return a one-line message for a request to Jira that got no answer, naming the server."""
    request = getattr(error, "request", None)
    url = getattr(request, "url", None) or JIRA_URL
    host = urllib.parse.urlsplit(url).hostname or url
    # A timeout while connecting is both a Timeout and a ConnectionError
    if isinstance(error, requests.Timeout):
        return f"{host} did not answer in time. Check your network or VPN and try again."
    return f"Cannot reach {host}. Check your network or VPN and try again."


def jira_post(path, body):
    """Make an authenticated POST request with a JSON body to the Jira REST API."""
    return jira_request("POST", path, body=body, timeout=60)


SEARCH_KEYS_CHUNK = 100  # the most keys in one search of search_keys


def search_keys(keys, fields, order_by=None):
    """Return the issues with the given keys, with the given fields, sorted by the JQL order_by if given.

    Keys that do not exist are left out, because Data Center refuses a search that names one (HTTP 400).
    """
    keys = list(dict.fromkeys(keys))
    # A long list is searched in parts, so the query stays short; a sorted list stays in one search
    if len(keys) > SEARCH_KEYS_CHUNK and not order_by:
        return [issue for first in range(0, len(keys), SEARCH_KEYS_CHUNK)
                for issue in search_keys(keys[first:first + SEARCH_KEYS_CHUNK], fields, order_by)]

    def jql(found):
        return f"key in ({', '.join(found)})" + (f" ORDER BY {order_by}" if order_by else "")

    if not keys:
        return []
    try:
        return search_all_issues(jql(keys), fields)
    except requests.HTTPError as e:
        if e.response is None or e.response.status_code != 400:
            raise

    def exists(key):
        try:
            jira_get(f"issue/{key}", {"fields": "summary"})
            return True
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code in (400, 404):
                return False
            raise

    with ThreadPoolExecutor(max_workers=PARALLEL_CALLS) as pool:
        found = [key for key, ok in zip(keys, pool.map(exists, keys)) if ok]
    return search_all_issues(jql(found), fields) if found else []


def search_all_issues(jql, fields, limit=None):
    """Return the issues that match the JQL query, with the given comma-separated fields, all or at most limit.

    Jira Cloud pages through search/jql with a nextPageToken. Data Center has no search/jql, so it pages
    through search with startAt. Both are a POST, so a long list of keys does not make the address too long
    (HTTP 414).
    """
    issues = []
    next_page_token = None
    while True:
        size = min(PAGE_SIZE, limit - len(issues)) if limit else PAGE_SIZE
        if is_cloud():
            body = {"jql": jql, "fields": [name for name in fields.split(",") if name], "maxResults": size}
            if next_page_token:
                body["nextPageToken"] = next_page_token
            data = jira_post("search/jql", body)
        else:
            data = cloud_answer(jira_post("search", {"jql": jql, "fields": dc_field_list(fields).split(","),
                                                     "startAt": len(issues), "maxResults": size}))
        page = data.get("issues", [])
        issues.extend(page)
        if limit and len(issues) >= limit:
            return issues[:limit]
        if is_cloud():
            next_page_token = data.get("nextPageToken")
            if not next_page_token:
                return issues
        elif not page or len(issues) >= data.get("total", 0):
            return issues


def fetch_stories():
    """Fetch all stories for the project, paginating through results."""
    jql = f"project = {JIRA_PROJECT} AND issuetype = Story ORDER BY key ASC"
    fields = (f"summary,status,assignee,parent,{STORY_POINTS_FIELD},{SPRINT_FIELD},customfield_10014,"
              f"customfield_10016,timeoriginalestimate")
    return search_all_issues(jql, fields)


# Name of the group of stories that do not belong to an epic
NO_EPIC = "(No Epic)"


def resolve_epic_name(issue):
    """Return the name of the epic that a story belongs to, or "(No Epic)"."""
    fields = issue["fields"]

    # Next-gen projects: epic is the parent issue
    parent = fields.get("parent")
    if parent:
        parent_fields = parent.get("fields", {})
        # parent.fields.summary is the epic name
        name = parent_fields.get("summary")
        if name:
            return name

    # Classic projects: customfield_10014 holds the epic key
    epic_key = fields.get("customfield_10014")
    if epic_key:
        try:
            epic = jira_get(f"issue/{epic_key}", params={"fields": "summary"})
            return epic["fields"]["summary"]
        except requests.HTTPError:
            return epic_key  # fall back to key if we can't fetch it

    return NO_EPIC


def get_story_points(fields):
    """Extract story points, trying the configured field and common defaults."""
    for field_name in (STORY_POINTS_FIELD, "story_points", "customfield_10016"):
        val = fields.get(field_name)
        if val is not None:
            return str(val).replace(".", ",")
    return ""


def get_sprint(fields):
    """Return the name of the active sprint of a story, or else of its latest sprint, or ""."""
    sprints = fields.get(SPRINT_FIELD)
    if not sprints or not isinstance(sprints, list):
        return ""
    # Jira does not keep this list in sprint order, so pick by state, then by date
    state_order = {"active": 2, "future": 1}
    latest = max(sprints, key=lambda s: (state_order.get(s.get("state"), 0),
                                         s.get("endDate") or s.get("startDate") or "", s.get("id", 0)))
    return latest.get("name", "")


def in_active_sprint(fields):
    """Return True when the story is in a sprint that is running now."""
    sprints = fields.get(SPRINT_FIELD)
    return isinstance(sprints, list) and any(s.get("state") == "active" for s in sprints)


def get_assignee(fields):
    assignee = fields.get("assignee")
    if assignee:
        return assignee.get("displayName", "")
    return "Unassigned"


def get_story_points_numeric(fields):
    """Extract story points as a float, or None if not set."""
    for field_name in (STORY_POINTS_FIELD, "story_points", "customfield_10016"):
        val = fields.get(field_name)
        if val is not None:
            try:
                return float(val)
            except (ValueError, TypeError):
                continue
    return None


def get_hours_estimate(fields):
    """Return the Original estimate of a story in hours, or None when it has none."""
    seconds = fields.get("timeoriginalestimate")
    return seconds / 3600 if isinstance(seconds, (int, float)) else None


def estimate_hours(fields, velocity, estimate_source="points"):
    """Return the estimate of a story in hours, or None when it has no points and no Original estimate.

    Points count as points times velocity. When a story has both, estimate_source "points" uses the
    points and "hours" the Original estimate.
    """
    points = get_story_points_numeric(fields)
    from_points = points * velocity if points is not None else None
    hours = get_hours_estimate(fields)
    first, second = (hours, from_points) if estimate_source == "hours" else (from_points, hours)
    return first if first is not None else second


def default_hours_for(fields, config):
    """Return the hours of a story without an estimate: those of its type in default_hours_by_type, else default_hours."""
    issue_type = ((fields.get("issuetype") or {}).get("name") or "").lower()
    return config.default_hours_by_type.get(issue_type, config.default_hours)


def get_time_spent_hours(fields):
    """Return the hours logged on a story in Jira, with those of its sub-tasks, or 0."""
    seconds = fields.get("aggregatetimespent") or fields.get("timespent") or 0
    return seconds / 3600


def story_progress(fields, total_hours, config):
    """Return the progress of a story from 0 to 1, and whether it comes from its time spent.

    A story in a status of 100% is done. With progress_from_time_spent, an open story with hours
    logged is as far along as its time spent is of its total hours. When it has no hours logged,
    or as many hours as its estimate or more, its status gives the progress.
    """
    progress = config.statuses.get(fields.get("status", {}).get("name", "").lower(), 0)
    if progress >= 1.0 or not config.progress_from_time_spent or total_hours <= 0:
        return progress, False
    spent = get_time_spent_hours(fields)
    if 0 < spent < total_hours:
        return spent / total_hours, True
    return progress, False


@dataclass
class GanttConfig:
    start_date: date
    team: dict  # {name: {mon: N, tue: N, ..., days_off: {date, ...}}}
    stories: list  # [key, ...] — ordered list of story keys
    epics: list  # [key, ...] — ordered list of epic keys
    statuses: dict  # {lowercase_name: progress_0_to_1}
    default_hours: float  # the hours of an issue without an estimate whose type is not in default_hours_by_type
    default_hours_by_type: dict  # {lowercase issue type: hours}, from a default_hours table
    velocity: float
    estimate_source: str  # "points" or "hours": the estimate that is used when a story has both
    dependencies: dict  # {story_key: [dep_key, ...]}
    include_open_sprints: bool
    include_future_sprints: bool
    holidays: set  # {date, ...} — days off for the whole team
    status_colors: dict  # {lowercase_name: css_color}
    work_start_progress: float  # progress of the status where work on a story starts, 0 if not set
    progress_from_time_spent: bool  # the progress of an open story is its time spent in Jira, when it has some
    use_backlog_order: bool  # schedule stories in Jira backlog order instead of the order of the configuration file
    group_by_space: bool  # with use_backlog_order, put the epics under a header row per Jira space
    issue_types: tuple  # the Jira issue types that are planned and counted in the velocity, such as ("Story",)
    dependency_links: list  # lowercase names of Jira link types that make a story wait for another
    auto_assign: bool  # give stories without a team member to the team; if False, plan them under "Unassigned"
    implementation_status: str  # status where open stories show their days of work in a badge, "" if not set
    show_age: bool  # open stories show the days since they were created in a badge
    budget_statuses: tuple  # lowercase Jira statuses of the epics that get a budget chart, such as ("in development",)
    columns: dict  # {gantt, export, titles}: the columns of the chart and the exports, and their titles
    exclude: list  # [key or project key, ...] — uppercase; stories that match are left out of the chart
    components: tuple  # lowercase component names; epics and sprints only give stories with one of them. Empty: all
    badges: list  # [{field, label, color, stripe, values, issue_types}, ...] — badges on rows where a Jira field is set
    visuals: dict  # {past_due_blink, past_due_color, behind_baseline_blink, behind_baseline_color, search_color, critical_path_color, ...}
    workdays: tuple  # the keys of the working days of a normal week, such as ("mon", ..., "fri")
    # Groups: a non-epic issue in [epics], such as a spike, gets its sub-tasks and the issues linked to it with
    # one of these lowercase link types, as an epic gets its child issues. group_types limits the groups to those types
    group_types: tuple = ()
    group_links: list = ()
    # An issue with a value in this field is external work: its value is weekdays (Monday to Friday), without a team member
    processing_time_field: str = ""
    # The workload section counts the available hours up to this day: a date, or (number, unit) from the day of the chart
    workload_until: object = None
    # end_marker in [epics] or [stories] sets the mark at the end of a bar: {epic or story key: marker type}
    end_markers: dict = None


def is_excluded(key, exclude):
    """Return True if the issue key matches an entry of exclude.

    An entry with a number, such as "ACME-123", matches that one key. An entry without one,
    such as "ACME", matches every key of that project.
    """
    key = key.upper()
    project = key.rsplit("-", 1)[0]
    return any(key == entry or project == entry for entry in exclude)


def parse_dates(setting, values, path):
    """Return a list of dates as a set of dates.

    Each entry is a TOML date, a "YYYY-MM-DD" string, or a "YYYY-MM-DD to YYYY-MM-DD"
    range that includes both ends.
    """
    if not isinstance(values, list):
        print(f"Error: {setting} in {path} must be a list of dates", file=sys.stderr)
        sys.exit(1)
    result = set()
    for day in values:
        if isinstance(day, date):
            result.add(day)
            continue
        try:
            first, _, last = day.partition(" to ")
            first = date.fromisoformat(first.strip())
            last = date.fromisoformat(last.strip()) if last else first
        except (AttributeError, ValueError):
            print(f"Error: '{day}' in {setting} in {path} must be YYYY-MM-DD "
                  f"or YYYY-MM-DD to YYYY-MM-DD", file=sys.stderr)
            sys.exit(1)
        if last < first:
            print(f"Error: '{day}' in {setting} in {path} ends before it starts", file=sys.stderr)
            sys.exit(1)
        result.update(first + timedelta(days=i) for i in range((last - first).days + 1))
    return result


def parse_periods(name, values, path):
    """Return the in_team periods of a team member as a list of (first day, last day), or None.

    Each entry is "YYYY-MM-DD to YYYY-MM-DD". Either side may be empty, which leaves the period
    open on that side. None means the member has no in_team setting.
    """
    if values is None:
        return None
    if not isinstance(values, list) or not values:
        print(f"Error: 'in_team' for team member '{name}' in {path} must be a list of periods", file=sys.stderr)
        sys.exit(1)
    periods = []
    for value in values:
        parts = value.split("to") if isinstance(value, str) else []
        try:
            if len(parts) != 2:
                raise ValueError
            first, last = (date.fromisoformat(part.strip()) if part.strip() else None for part in parts)
            if (first is None and last is None) or (first and last and last < first):
                raise ValueError
        except ValueError:
            print(f"Error: '{value}' in 'in_team' for team member '{name}' must be "
                  f"\"YYYY-MM-DD to YYYY-MM-DD\", \"YYYY-MM-DD to\" or \"to YYYY-MM-DD\"", file=sys.stderr)
            sys.exit(1)
        periods.append((first, last))
    return periods


WORKLOAD_UNTIL_UNITS = {"day": "days", "days": "days", "week": "weeks", "weeks": "weeks",
                        "month": "months", "months": "months", "year": "years", "years": "years"}


def parse_workload_until(value, path):
    """Return the workload_until setting as None, a date, or (number, unit) with unit days, weeks, months or years.

    The setting is a TOML date, a "YYYY-MM-DD" string, or a period such as "6 months", "12 weeks" or "1 year".
    """
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str):
        with contextlib.suppress(ValueError):
            return date.fromisoformat(value.strip())
        match = re.fullmatch(r"(\d+)\s*([a-z]+)", value.strip().lower())
        if match and int(match.group(1)) > 0 and match.group(2) in WORKLOAD_UNTIL_UNITS:
            return int(match.group(1)), WORKLOAD_UNTIL_UNITS[match.group(2)]
    print(f"Error: 'workload_until' in {path} must be a date such as \"2027-06-30\" or a period such as "
          f"\"6 months\", \"12 weeks\" or \"1 year\", got {value!r}", file=sys.stderr)
    sys.exit(1)


def add_months(d, months):
    """Return date d plus a number of months, on the last day of the month when that month is shorter."""
    month = d.month - 1 + months
    year, month = d.year + month // 12, month % 12 + 1
    next_month = date(year + month // 12, month % 12 + 1, 1)
    return date(year, month, min(d.day, (next_month - timedelta(days=1)).day))


def workload_until_date(setting, today):
    """Return the last day of the workload_until setting, counted from today for a period, or None without one.

    A period ends the day before the same date one period later, so "1 week" from a Wednesday ends on Tuesday.
    """
    if setting is None or isinstance(setting, date):
        return setting
    number, unit = setting
    if unit in ("days", "weeks"):
        return today + timedelta(days=number * (7 if unit == "weeks" else 1) - 1)
    return add_months(today, number * (12 if unit == "years" else 1)) - timedelta(days=1)


def misplaced_settings(raw):
    """Return (section, name) for each top-level setting that a TOML file has inside a section."""
    return [(section, name) for section, values in raw.items() if isinstance(values, dict)
            for name in values if name in TOP_LEVEL_SETTINGS]


def load_gantt_config(path="gantt.toml"):
    """Parse and validate gantt.toml config file."""
    try:
        with open(path, "rb") as f:
            raw = tomllib.load(f)
    except FileNotFoundError:
        print(f"Error: {path} not found. Create it with [team] and [stories] sections.", file=sys.stderr)
        sys.exit(1)

    # TOML puts every line after a [section] line into that section, so a top-level setting below one is lost
    misplaced = misplaced_settings(raw)
    for section, name in misplaced:
        print(f"Error: '{name}' is inside [{section}] in {path}, because that section starts above it. "
              f"Move '{name}' above the first [section] line of the file.", file=sys.stderr)
    if any(section == "default_hours" for section, _ in misplaced):
        print("Or write the hours per issue type as top-level lines, such as default_hours.Bug = 8, "
              "in place of the [default_hours] section.", file=sys.stderr)
    if misplaced:
        sys.exit(1)

    # Validate start_date
    start_str = raw.get("start_date")
    if not start_str:
        print(f"Error: 'start_date' missing in {path}", file=sys.stderr)
        sys.exit(1)
    try:
        start = date.fromisoformat(start_str)
    except ValueError:
        print(f"Error: 'start_date' must be YYYY-MM-DD, got '{start_str}'", file=sys.stderr)
        sys.exit(1)

    # The working days of a normal week
    workdays = raw.get("workdays", list(DEFAULT_WORKDAYS))
    if (not isinstance(workdays, list) or not workdays or len(set(workdays)) != len(workdays)
            or not all(day in DAY_KEYS for day in workdays)):
        print(f"Error: 'workdays' must be a list of different days from {', '.join(map(repr, DAY_KEYS))}, "
              f"got {workdays!r}", file=sys.stderr)
        sys.exit(1)
    workdays = tuple(day for day in DAY_KEYS if day in workdays)

    # Warn and move a start date that is not a workday to the next workday
    if DAY_KEYS[start.weekday()] not in workdays:
        first = start
        while DAY_KEYS[start.weekday()] not in workdays:
            start += timedelta(days=1)
        print(f"Warning: start_date {first} is not a workday, moving it to {start}", file=sys.stderr)

    # Holidays are days off for the whole team
    holidays = parse_dates("'holidays'", raw.get("holidays", []), path)

    # Without auto-assign, stories without a team member are not given to the team
    auto_assign_team = raw.get("auto_assign", True)
    if not isinstance(auto_assign_team, bool):
        print(f"Error: 'auto_assign' must be true or false, got {auto_assign_team!r}", file=sys.stderr)
        sys.exit(1)

    # Validate team
    team = raw.get("team", {})
    if not team:
        print(f"Error: [team] section missing or empty in {path}", file=sys.stderr)
        sys.exit(1)
    for name, avail in team.items():
        auto_assign = avail.get("auto_assign", True)
        if not isinstance(auto_assign, bool):
            print(f"Error: 'auto_assign' for team member '{name}' must be true or false, got {auto_assign!r}", file=sys.stderr)
            sys.exit(1)
        days_off = parse_dates(f"'days_off' for team member '{name}'", avail.get("days_off", []), path)
        avail["own_days_off"] = days_off  # without the holidays, for the marks in the date header
        avail["days_off"] = days_off | holidays
        avail["in_team"] = parse_periods(name, avail.get("in_team"), path)
        # An optional velocity of this member, in hours per story point, in place of the team velocity
        member_velocity = avail.get("velocity")
        if member_velocity is not None and (isinstance(member_velocity, bool)
                                            or not isinstance(member_velocity, (int, float)) or member_velocity <= 0):
            print(f"Error: 'velocity' for team member '{name}' must be a number > 0, got {member_velocity!r}",
                  file=sys.stderr)
            sys.exit(1)
        if auto_assign and not has_working_hours(avail):
            print(f"Error: team member '{name}' has no working hours configured. "
                  f"Add hours or set auto_assign = false", file=sys.stderr)
            sys.exit(1)
    if auto_assign_team and not any(avail.get("auto_assign", True) for avail in team.values()):
        print(f"Error: no team member in {path} has auto_assign enabled", file=sys.stderr)
        sys.exit(1)

    # Global scheduling settings
    # default_hours is a number for every issue type, or a table of hours per issue type with "default" for the rest
    default_hours_raw = raw.get("default_hours", DEFAULT_HOURS)
    hours_table = default_hours_raw if isinstance(default_hours_raw, dict) else {"default": default_hours_raw}
    if not hours_table or not all(isinstance(hours, (int, float)) and not isinstance(hours, bool) and hours > 0
                                  for hours in hours_table.values()):
        print(f"Error: 'default_hours' must be a number of hours > 0, or a table of issue types with hours > 0 "
              f"such as default_hours.Bug = 8, got {default_hours_raw!r}", file=sys.stderr)
        sys.exit(1)
    hours_table = {name.lower(): hours for name, hours in hours_table.items()}
    default_hours = hours_table.pop("default", DEFAULT_HOURS)
    default_hours_by_type = hours_table
    velocity = raw.get("velocity", 8.0)
    if velocity <= 0:
        print(f"Error: 'velocity' must be > 0", file=sys.stderr)
        sys.exit(1)
    estimate_source = raw.get("estimate_source", "points")
    if estimate_source not in ("points", "hours"):
        print(f"Error: 'estimate_source' must be \"points\" or \"hours\", got {estimate_source!r}", file=sys.stderr)
        sys.exit(1)

    # Parse optional [statuses] section — maps status name to progress %
    statuses_raw = raw.get("statuses", {})
    statuses = {name.lower(): val / 100.0 for name, val in statuses_raw.items()}
    for name, val in statuses_raw.items():
        if not (0 <= val <= 100):
            print(f"Error: status '{name}' progress must be 0–100, got {val}", file=sys.stderr)
            sys.exit(1)

    # This is the optional status where work on a story starts, used for the dates of done stories
    work_starts_at = raw.get("work_starts_at")
    work_start_progress = 0.0
    if work_starts_at is not None:
        if not isinstance(work_starts_at, str) or work_starts_at.lower() not in statuses:
            print(f"Error: 'work_starts_at' must be a status from [statuses], got {work_starts_at!r}", file=sys.stderr)
            sys.exit(1)
        work_start_progress = statuses[work_starts_at.lower()]

    # With progress_from_time_spent, the progress of an open story comes from the hours logged on it
    progress_from_time_spent = raw.get("progress_from_time_spent", False)
    if not isinstance(progress_from_time_spent, bool):
        print(f"Error: 'progress_from_time_spent' must be true or false, got {progress_from_time_spent!r}",
              file=sys.stderr)
        sys.exit(1)

    # This is the optional status where open stories show their days of work in a badge
    implementation_status = raw.get("implementation_status")
    if implementation_status is not None:
        if not isinstance(implementation_status, str) or implementation_status.lower() not in statuses:
            print(f"Error: 'implementation_status' must be a status from [statuses], got {implementation_status!r}",
                  file=sys.stderr)
            sys.exit(1)

    # Parse optional [status_colors] section — maps status name to a row background color
    status_colors_raw = raw.get("status_colors", {})
    if not isinstance(status_colors_raw, dict):
        print(f"Error: [status_colors] in {path} must be a table", file=sys.stderr)
        sys.exit(1)
    for name, color in status_colors_raw.items():
        if not is_css_color(color):
            print(f"Error: color for status '{name}' must be a CSS color such as \"#ffcccc\", got {color!r}",
                  file=sys.stderr)
            sys.exit(1)
    status_colors = {name.lower(): color for name, color in status_colors_raw.items()}

    # Parse optional [epics] section
    epics_raw = raw.get("epics", {})
    epic_keys = list(epics_raw.keys())

    # Parse optional [stories] section
    stories_raw = raw.get("stories", {})
    story_keys = list(stories_raw.keys())

    # An entry of [epics] or [stories] can set the mark at the end of its bar
    end_markers = {}
    for section, entries in (("epics", epics_raw), ("stories", stories_raw)):
        for key, val in entries.items():
            if not isinstance(val, dict) or "end_marker" not in val:
                continue
            if val["end_marker"] not in MARKER_TYPES:
                print(f"Error: 'end_marker' of [{section}.{key}] must be {MARKER_HELP}, got {val['end_marker']!r}",
                      file=sys.stderr)
                sys.exit(1)
            end_markers[key] = val["end_marker"]

    # Parse optional depends_on from story sub-tables
    dependencies = {}
    for key, val in stories_raw.items():
        if isinstance(val, dict) and val.get("depends_on"):
            dependencies[key] = val["depends_on"]

    include_open_sprints = raw.get("include_open_sprints", False)
    include_future_sprints = raw.get("include_future_sprints", False)
    use_backlog_order = raw.get("use_backlog_order", False)
    group_by_space = raw.get("group_by_space", True)
    show_age = raw.get("show_age", True)
    issue_types = raw.get("issue_types", list(DEFAULT_ISSUE_TYPES))
    if (not isinstance(issue_types, list) or not issue_types
            or not all(isinstance(name, str) and name.strip() for name in issue_types)):
        print(f"Error: 'issue_types' must be a list of Jira issue type names such as [\"Story\", \"Bug\"], "
              f"got {issue_types!r}", file=sys.stderr)
        sys.exit(1)
    planned_types = {name.strip().lower() for name in issue_types}
    for name in default_hours_raw if isinstance(default_hours_raw, dict) else ():
        if name.lower() != "default" and name.lower() not in planned_types:
            print(f"Warning: {path} gives default_hours for the issue type \"{name}\", but issue_types = "
                  f"{json.dumps(issue_types, ensure_ascii=False)} does not list that type. The chart only takes the "
                  f"types in issue_types from epics and sprints, so these hours are only used for issues of this "
                  f"type under [stories]. Add \"{name}\" to issue_types to plan these issues, check that the "
                  f"type name is spelled as in Jira, or remove the line from default_hours.", file=sys.stderr)
    dependency_links = raw.get("dependency_links", ["Blocks"])
    if not isinstance(dependency_links, list) or not all(isinstance(name, str) for name in dependency_links):
        print(f"Error: 'dependency_links' must be a list of Jira link type names, got {dependency_links!r}",
              file=sys.stderr)
        sys.exit(1)
    for name, val in (("include_open_sprints", include_open_sprints),
                      ("include_future_sprints", include_future_sprints),
                      ("use_backlog_order", use_backlog_order),
                      ("group_by_space", group_by_space),
                      ("show_age", show_age)):
        if not isinstance(val, bool):
            print(f"Error: '{name}' must be true or false, got {val!r}", file=sys.stderr)
            sys.exit(1)

    budget_statuses = raw.get("budget_statuses", ["In Development"])
    if (not isinstance(budget_statuses, list)
            or not all(isinstance(name, str) and name.strip() for name in budget_statuses)):
        print(f"Error: 'budget_statuses' must be a list of Jira status names such as [\"In Development\"], "
              f"got {budget_statuses!r}", file=sys.stderr)
        sys.exit(1)

    # Stories or whole projects to leave out of the chart, such as issues of another team
    exclude = raw.get("exclude", [])
    if not isinstance(exclude, list) or not all(isinstance(entry, str) and entry.strip() for entry in exclude):
        print(f"Error: 'exclude' must be a list of issue keys or project keys, got {exclude!r}", file=sys.stderr)
        sys.exit(1)

    # Epics and sprints only give the stories that have one of these Jira components
    components = raw.get("components", [])
    if not isinstance(components, list) or not all(isinstance(name, str) and name.strip() for name in components):
        print(f"Error: 'components' must be a list of Jira component names such as [\"Checkout\"], "
              f"got {components!r}", file=sys.stderr)
        sys.exit(1)

    # Groups are issues in [epics] that are not epics, with their sub-tasks and the issues linked to them
    group_types = raw.get("group_types", [])
    if (not isinstance(group_types, list)
            or not all(isinstance(name, str) and name.strip() for name in group_types)):
        print(f"Error: 'group_types' must be a list of Jira issue type names such as [\"Spike\"], "
              f"got {group_types!r}", file=sys.stderr)
        sys.exit(1)
    group_links = raw.get("group_links", [])
    if (not isinstance(group_links, list)
            or not all(isinstance(name, str) and name.strip() for name in group_links)):
        print(f"Error: 'group_links' must be a list of Jira link type names, got {group_links!r}",
              file=sys.stderr)
        sys.exit(1)
    processing_time_field = raw.get("processing_time_field", "")
    if not isinstance(processing_time_field, str) or (processing_time_field.strip() and not re.fullmatch(
            r"customfield_\d+", processing_time_field.strip())):
        print(f"Error: 'processing_time_field' must be a field ID such as \"customfield_10444\", "
              f"got {processing_time_field!r}", file=sys.stderr)
        sys.exit(1)

    workload_until = parse_workload_until(raw.get("workload_until"), path)
    badges = parse_badges(raw.get("badges", []), path)
    visuals = parse_visuals(raw.get("visuals", {}), path)
    columns = parse_columns(raw.get("columns", {}), path)

    if not epic_keys and not story_keys and not include_open_sprints and not include_future_sprints:
        print(f"Error: [epics] and [stories] are missing or empty in {path}, "
              f"and no sprints are included", file=sys.stderr)
        sys.exit(1)

    return GanttConfig(start_date=start, team=team, stories=story_keys,
                       epics=epic_keys, statuses=statuses,
                       default_hours=default_hours, default_hours_by_type=default_hours_by_type, velocity=velocity, estimate_source=estimate_source,
                       dependencies=dependencies,
                       include_open_sprints=include_open_sprints,
                       include_future_sprints=include_future_sprints,
                       holidays=holidays,
                       status_colors=status_colors,
                       work_start_progress=work_start_progress,
                       progress_from_time_spent=progress_from_time_spent,
                       use_backlog_order=use_backlog_order,
                       group_by_space=group_by_space,
                       issue_types=tuple(name.strip() for name in issue_types),
                       dependency_links=[name.lower() for name in dependency_links],
                       auto_assign=auto_assign_team,
                       implementation_status=implementation_status or "",
                       show_age=show_age,
                       budget_statuses=tuple(name.strip().lower() for name in budget_statuses),
                       columns=columns,
                       exclude=[entry.strip().upper() for entry in exclude],
                       components=tuple(dict.fromkeys(name.strip().lower() for name in components)),
                       badges=badges,
                       visuals=visuals,
                       workdays=workdays,
                       group_types=tuple(name.strip().lower() for name in group_types),
                       group_links=[name.strip().lower() for name in group_links],
                       processing_time_field=processing_time_field.strip(),
                       workload_until=workload_until,
                       end_markers=end_markers)


DEFAULT_BADGE_COLOR = "#d9a520"  # amber, so a badge does not look like the orange "over the estimate" badge
# Without 'values', a badge ignores these field values, so a Yes/No select set to "No"
# or a number field set to 0 gives no badge
NO_BADGE_VALUES = {"no", "false", "0"}


def is_css_color(value):
    """Return True if value looks like a CSS color, such as "#ffcccc" or "rgb(1, 2, 3)"."""
    return isinstance(value, str) and re.fullmatch(r"[#\w(),.%\s]+", value) is not None


def parse_badges(badges_raw, path):
    """Return the [[badges]] of the configuration as [{field, label, color, stripe, values, issue_types}, ...].

    Each badge marks the rows where a Jira field, such as a "Paid Feature" checkbox, has a value.
    values are the lowercase field values that give the badge, or [] for any value but "No", "False" or 0.
    issue_types are the lowercase issue types that can get the badge, or [] for all of them.
    """
    if not isinstance(badges_raw, list) or not all(isinstance(b, dict) for b in badges_raw):
        print(f"Error: badges in {path} must be a list of [[badges]] tables", file=sys.stderr)
        sys.exit(1)
    badges = []
    for i, badge in enumerate(badges_raw, 1):
        unknown = set(badge) - {"field", "label", "color", "stripe", "values", "issue_types"}
        if unknown:
            print(f"Error: [[badges]] number {i} in {path} has unknown settings: {', '.join(sorted(unknown))}",
                  file=sys.stderr)
            sys.exit(1)
        field = badge.get("field")
        if not isinstance(field, str) or not re.fullmatch(r"\w+", field.strip()):
            print(f"Error: [[badges]] number {i} in {path} needs a field ID such as \"customfield_10410\", "
                  f"got {field!r}", file=sys.stderr)
            sys.exit(1)
        label = badge.get("label", "")
        if not isinstance(label, str):
            print(f"Error: 'label' of badge {field} must be text, got {label!r}", file=sys.stderr)
            sys.exit(1)
        color = badge.get("color", DEFAULT_BADGE_COLOR)
        if not is_css_color(color):
            print(f"Error: 'color' of badge {field} must be a CSS color such as \"#d9a520\", got {color!r}",
                  file=sys.stderr)
            sys.exit(1)
        stripe = badge.get("stripe", False)
        if not isinstance(stripe, bool):
            print(f"Error: 'stripe' of badge {field} must be true or false, got {stripe!r}", file=sys.stderr)
            sys.exit(1)
        values = badge.get("values", [])
        if "values" in badge and values == []:
            # Not "any value", which is what leaving 'values' out means
            print(f"Error: 'values' of badge {field} is empty, so no value could give the badge. "
                  f"List the values that give it, or leave 'values' out for any value", file=sys.stderr)
            sys.exit(1)
        if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values):
            print(f"Error: 'values' of badge {field} must be a list of texts such as [\"Yes\"], got {values!r}",
                  file=sys.stderr)
            sys.exit(1)
        issue_types = badge.get("issue_types", [])
        if (not isinstance(issue_types, list) or not issue_types and "issue_types" in badge
                or not all(isinstance(t, str) and t.strip() for t in issue_types)):
            print(f"Error: 'issue_types' of badge {field} must be a list of issue types such as "
                  f"[\"Epic\", \"Story\"], or left out for all of them, got {issue_types!r}", file=sys.stderr)
            sys.exit(1)
        badges.append({"field": field.strip(), "label": label.strip(), "color": color, "stripe": stripe,
                       "values": [v.strip().lower() for v in values],
                       "issue_types": [t.strip().lower() for t in issue_types]})
    return badges


# The workload colors are the green and the red of MEMBER_COLORS
DEFAULT_VISUALS = {"past_due_blink": True, "past_due_color": "#d62728",
                   "behind_baseline_blink": False, "behind_baseline_color": "#f2c200", "search_color": "#9c27b0",
                   "critical_path_color": "#1a1a1a",
                   "days_off_bar_from": 5, "holiday_icon": "flag", "enable_vacation_banners": True,
                   "moved_rounding": 1, "show_trend": True, "show_budget": True,
                   "show_workload": True, "show_capacity_table": False, "show_date_filter": False,
                   "group_end_marker": "none", "due_marker": "red_diamond",
                   "workload_work_color": "#59a14f", "workload_off_color": "#f0f0f0",
                   "workload_available_color": "#e15759"}
HOLIDAY_ICONS = ("flag", "star", "calendar", "dot", "text", "none")
# These are the marks for the end of a bar and for a due date. A line goes across the row like a finish line.
MARKER_COLORS = ("black", "red", "green", "yellow", "blue")
MARKER_SHAPES = ("diamond", "flag", "star", "dot", "triangle", "line")
MARKER_TYPES = tuple(f"{color}_{shape}" for shape in MARKER_SHAPES for color in MARKER_COLORS) + ("none",)
MARKER_HELP = (f"a color and a shape such as \"red_diamond\" or \"blue_flag\" (colors: {', '.join(MARKER_COLORS)}; "
               f"shapes: {', '.join(MARKER_SHAPES)}), or \"none\"")
# These settings of an earlier version are no longer used, but a configuration may still have them
RETIRED_VISUALS = ("show_group_end_marker",)


def parse_visuals(visuals_raw, path):
    """Return the [visuals] of the configuration as {past_due_blink, past_due_color, behind_baseline_blink,
    behind_baseline_color, search_color, critical_path_color, days_off_bar_from, holiday_icon,
    enable_vacation_banners, moved_rounding, show_trend, show_budget, show_workload, show_capacity_table,
    show_date_filter, group_end_marker, due_marker, workload_work_color, workload_off_color, workload_available_color}.

    Each setting is optional and has the value of DEFAULT_VISUALS when it is left out.
    """
    if not isinstance(visuals_raw, dict):
        print(f"Error: [visuals] in {path} must be a table", file=sys.stderr)
        sys.exit(1)
    visuals_raw = {name: value for name, value in visuals_raw.items() if name not in RETIRED_VISUALS}
    unknown = set(visuals_raw) - set(DEFAULT_VISUALS)
    if unknown:
        print(f"Error: [visuals] in {path} has unknown settings: {', '.join(sorted(unknown))}", file=sys.stderr)
        sys.exit(1)
    visuals = dict(DEFAULT_VISUALS, **visuals_raw)
    for name in ("past_due_blink", "behind_baseline_blink", "enable_vacation_banners",
                 "show_trend", "show_budget", "show_workload", "show_capacity_table", "show_date_filter"):
        if not isinstance(visuals[name], bool):
            print(f"Error: '{name}' in [visuals] must be true or false, got {visuals[name]!r}", file=sys.stderr)
            sys.exit(1)
    for name in ("past_due_color", "behind_baseline_color", "search_color", "critical_path_color",
                 "workload_work_color", "workload_off_color", "workload_available_color"):
        if not is_css_color(visuals[name]):
            print(f"Error: '{name}' in [visuals] must be a CSS color such as \"{DEFAULT_VISUALS[name]}\", "
                  f"got {visuals[name]!r}", file=sys.stderr)
            sys.exit(1)
    bar_from = visuals["days_off_bar_from"]
    if isinstance(bar_from, bool) or not isinstance(bar_from, int) or bar_from < 1:
        print(f"Error: 'days_off_bar_from' in [visuals] must be a whole number of 1 or more, got {bar_from!r}",
              file=sys.stderr)
        sys.exit(1)
    if visuals["holiday_icon"] not in HOLIDAY_ICONS:
        print(f"Error: 'holiday_icon' in [visuals] must be one of {', '.join(map(repr, HOLIDAY_ICONS))}, "
              f"got {visuals['holiday_icon']!r}", file=sys.stderr)
        sys.exit(1)
    for name in ("group_end_marker", "due_marker"):
        if visuals[name] not in MARKER_TYPES:
            print(f"Error: '{name}' in [visuals] must be {MARKER_HELP}, got {visuals[name]!r}", file=sys.stderr)
            sys.exit(1)
    rounding = visuals["moved_rounding"]
    if isinstance(rounding, bool) or not isinstance(rounding, (int, float)) or rounding <= 0:
        print(f"Error: 'moved_rounding' in [visuals] must be a number of working days above 0, such as 1 or 0.1, "
              f"got {rounding!r}", file=sys.stderr)
        sys.exit(1)
    return visuals


# These are the columns the chart can show after the Story column, and those of the CSV and HTML exports
GANTT_COLUMNS = ("status", "points", "hours", "sprint", "assignee", "due", "start", "end", "remaining")
DEFAULT_GANTT_COLUMNS = ["status", "points", "sprint"]
EXPORT_COLUMNS = ("epic", "sprint", "story_id", "title", "points", "hours", "status", "assignee")
DEFAULT_EXPORT_COLUMNS = ["epic", "sprint", "story_id", "title", "points", "status", "assignee"]
COLUMN_TITLES = {"story": "Story", "status": "Status", "points": "Points", "hours": "Hours", "sprint": "Sprint",
                 "assignee": "Assignee", "due": "Due", "start": "Start", "end": "End", "remaining": "Remaining",
                 "moved": "Moved", "epic": "Epic", "story_id": "Story ID", "title": "Title"}
OLD_COLUMN_SETTINGS = ("status", "points", "sprint")


def parse_column_list(value, setting, allowed, path):
    """Return the column names of the gantt or export setting of [columns], or exit with an error."""
    if (not isinstance(value, list) or not all(isinstance(name, str) for name in value)
            or len(set(value)) != len(value)):
        print(f"Error: '{setting}' in [columns] of {path} must be a list of different column names, "
              f"got {value!r}", file=sys.stderr)
        sys.exit(1)
    unknown = [name for name in value if name not in allowed]
    if unknown:
        print(f"Error: '{setting}' in [columns] of {path} has unknown columns: {', '.join(unknown)}. "
              f"Choose from {', '.join(allowed)}", file=sys.stderr)
        sys.exit(1)
    return list(value)


def parse_columns(columns_raw, path):
    """Return the [columns] of the configuration as {gantt, export, titles}.

    gantt and export are the column names of the chart and of the exports, in their order. titles has
    the title of every column. The old settings status, points and sprint, each a title or false, still
    work: a title renames the column and false leaves it out of the chart.
    """
    if not isinstance(columns_raw, dict):
        print(f"Error: [columns] in {path} must be a table", file=sys.stderr)
        sys.exit(1)
    unknown = set(columns_raw) - {"gantt", "export", "titles", *OLD_COLUMN_SETTINGS}
    if unknown:
        print(f"Error: [columns] in {path} has unknown settings: {', '.join(sorted(unknown))}", file=sys.stderr)
        sys.exit(1)
    gantt = parse_column_list(columns_raw.get("gantt", DEFAULT_GANTT_COLUMNS), "gantt", GANTT_COLUMNS, path)
    export = parse_column_list(columns_raw.get("export", DEFAULT_EXPORT_COLUMNS), "export", EXPORT_COLUMNS, path)
    titles_raw = columns_raw.get("titles", {})
    if not isinstance(titles_raw, dict):
        print(f"Error: 'titles' in [columns] of {path} must be a table such as {{ points = \"Hours\" }}",
              file=sys.stderr)
        sys.exit(1)
    titles = {}
    for name, title in titles_raw.items():
        if name not in COLUMN_TITLES:
            print(f"Error: 'titles' in [columns] of {path} has an unknown column: {name}. "
                  f"Choose from {', '.join(COLUMN_TITLES)}", file=sys.stderr)
            sys.exit(1)
        if not (isinstance(title, str) and title.strip()):
            print(f"Error: the title of '{name}' in [columns] of {path} must be a text, got {title!r}",
                  file=sys.stderr)
            sys.exit(1)
        titles[name] = title.strip()

    old = {name: columns_raw[name] for name in OLD_COLUMN_SETTINGS if name in columns_raw}
    for name, title in old.items():
        if title is False:
            gantt = [column for column in gantt if column != name]
        elif isinstance(title, str) and title.strip():
            titles.setdefault(name, title.strip())
        else:
            print(f"Error: '{name}' in [columns] of {path} must be a title such as \"{COLUMN_TITLES[name]}\", "
                  f"or false to hide the column, got {title!r}", file=sys.stderr)
            sys.exit(1)
    if old:
        renamed = ", ".join(f'{name} = "{titles[name]}"' for name, title in old.items() if title is not False)
        print(f"Warning: status, points and sprint in [columns] of {path} are replaced by gantt and titles. "
              f"Write instead:\n  gantt = {json.dumps(gantt)}" + (f"\n  titles = {{ {renamed} }}" if renamed else ""),
              file=sys.stderr)
    return {"gantt": gantt, "export": export, "titles": dict(COLUMN_TITLES, **titles)}


DEFAULT_COLUMNS = parse_columns({}, "")


def story_fields(start_date_field=None, extra_fields=()):
    """Return the Jira fields to fetch for a story to plan, with the Start date field when there is one.

    extra_fields are more Jira fields to fetch, such as the processing time field.
    """
    fields = (f"summary,status,assignee,parent,{STORY_POINTS_FIELD},{SPRINT_FIELD},customfield_10014,"
              f"customfield_10016,duedate,created,issuetype,issuelinks,timespent,aggregatetimespent,"
              f"timeoriginalestimate,{COMPONENTS_FIELD}")
    return ",".join([fields, *([start_date_field] if start_date_field else []), *extra_fields])


def fetch_stories_for_epic(epic_key, start_date_field=None, issue_types=DEFAULT_ISSUE_TYPES, extra_fields=()):
    """Fetch all issues of the given issue types belonging to an epic.

    Tries next-gen (parent) first, falls back to classic (Epic Link).
    Returns list of issue dicts.
    """
    fields = story_fields(start_date_field, extra_fields)

    queries = [f'"Epic Link" = {epic_key} AND {issue_type_clause(issue_types)} ORDER BY key ASC']
    # Only Jira Cloud has epics as parents; on Data Center a parent is the story of a sub-task
    if is_cloud():
        queries.insert(0, f"parent = {epic_key} AND {issue_type_clause(issue_types)} ORDER BY key ASC")
    for jql in queries:
        try:
            issues = search_all_issues(jql, fields)
        except requests.HTTPError as e:
            print(f"Warning: JQL query for epic {epic_key} failed ({e}), trying fallback", file=sys.stderr)
            continue

        if issues:
            return issues

    return []


def fetch_stories_by_keys(story_keys, warn_missing=True, start_date_field=None, extra_fields=()):
    """Fetch specific stories by their Jira keys.

    With warn_missing, print a warning for each key that Jira does not return.
    extra_fields are more Jira fields to fetch, such as the processing time field.
    """
    issues = search_keys(story_keys, story_fields(start_date_field, extra_fields))

    # Index by key
    by_key = {issue["key"]: issue for issue in issues}

    # Warn about missing stories
    for key in story_keys if warn_missing else ():
        if key not in by_key:
            print(f"Warning: story {key} not found in Jira, skipping", file=sys.stderr)

    return by_key


def fetch_backlog_order(story_keys):
    """Return {story key: position in the Jira backlog} for the given stories, based on the Rank field."""
    positions = {}
    for issue in search_keys(story_keys, "summary", order_by="Rank ASC"):
        positions[issue["key"]] = len(positions)
    return positions


def fetch_groups(epic_keys, group_types, group_links):
    """Return {group key: [key of a work item, ...]} for the non-epic issues of epic_keys, of group_types if set.

    Lists the sub-tasks of each group first, then the issues linked to it with one of the group_links.
    """
    if not epic_keys:
        return {}
    groups = {}
    for issue in search_keys(epic_keys, "issuetype,issuelinks,subtasks"):
        fields = issue["fields"]
        issue_type = fields.get("issuetype") or {}
        type_name = (issue_type.get("name") or "").lower()
        # Jira gives epics hierarchy level 1, also when the type has another name, such as in another language
        if type_name == "epic" or issue_type.get("hierarchyLevel") == 1:
            continue
        if group_types and type_name not in group_types:
            continue
        items = [task["key"] for task in fields.get("subtasks") or [] if task.get("key")]
        for link in fields.get("issuelinks") or []:
            if ((link.get("type") or {}).get("name") or "").lower() not in group_links:
                continue
            other = link.get("outwardIssue") or link.get("inwardIssue")
            if other and other.get("key") and other["key"] not in items:
                items.append(other["key"])
        groups[issue["key"]] = items
    return groups


def processing_days(fields, processing_time_field):
    """Return the processing time of an external work item in weekdays, or None when it has none."""
    value = fields.get(processing_time_field) if processing_time_field else None
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
        return float(value)
    try:
        days = float(str(value).strip()) if value is not None else None
    except ValueError:
        return None
    return days if days is not None and days >= 0 else None


def issue_type_noun(name, count):
    """Return a Jira issue type name as a lowercase noun for the count, such as "story", "stories" or "bugs"."""
    noun = name.lower()
    if count == 1:
        return noun
    if noun.endswith("y") and noun[-2:-1] not in ("a", "e", "i", "o", "u"):
        return noun[:-1] + "ies"
    return noun + ("es" if noun.endswith(("s", "x", "ch", "sh")) else "s")


def fetch_finished_stories(start, end, issue_types=DEFAULT_ISSUE_TYPES, extra_fields=()):
    """Fetch the issues of the given issue types that moved to a done status from start up to end (not included).

    extra_fields are more Jira fields to fetch, such as the processing time field. Data Center cannot
    search on statusCategoryChangedDate, so there the issues are those done now whose status changed in
    that time. Each is done on its resolution date, or else on its last status change.
    """
    if is_cloud():
        changed = f'statusCategoryChangedDate >= "{start}" AND statusCategoryChangedDate < "{end}"'
    else:
        changed = f'status CHANGED DURING ("{start}", "{end}")'
    jql = (f'project = {JIRA_PROJECT} AND {issue_type_clause(issue_types)} AND statusCategory = Done '
           f'AND {changed} ORDER BY key ASC')
    fields = ",".join([f"summary,assignee,issuetype,statuscategorychangedate,{STORY_POINTS_FIELD},customfield_10016,"
                       f"timeoriginalestimate", *extra_fields])
    issues = search_all_issues(jql, fields)
    if is_cloud():
        return issues
    undated = [issue for issue in issues if not issue["fields"].get("statuscategorychangedate")]
    for key, changes in fetch_all_status_changes(undated).items():
        if changes:
            fields_of = next(issue["fields"] for issue in undated if issue["key"] == key)
            fields_of["statuscategorychangedate"] = changes[-1][0].isoformat()
    unknown = [issue["key"] for issue in issues if not issue["fields"].get("statuscategorychangedate")]
    if unknown:
        print(f"Warning: left out {len(unknown)} finished {'issue' if len(unknown) == 1 else 'issues'} without a resolution "
              f"date or status history: {', '.join(unknown)}", file=sys.stderr)
    # A story done earlier that only changed status in this time is not finished in it
    return [issue for issue in issues if (done := issue["fields"].get("statuscategorychangedate"))
            and str(start) <= done[:10] < str(end)]


def fetch_sprint_stories(include_open, include_future, start_date_field=None, issue_types=DEFAULT_ISSUE_TYPES,
                         extra_fields=()):
    """Fetch the project's issues of the given issue types in open sprints, future sprints or both."""
    sprint_functions = []
    if include_open:
        sprint_functions.append("openSprints()")
    if include_future:
        sprint_functions.append("futureSprints()")
    sprint_clause = " OR ".join(f"sprint in {f}" for f in sprint_functions)
    jql = f"project = {JIRA_PROJECT} AND {issue_type_clause(issue_types)} AND ({sprint_clause}) ORDER BY key ASC"
    fields = story_fields(start_date_field, extra_fields)
    issues = search_all_issues(jql, fields)

    return issues


CHANGELOG_BULK_SIZE = 1000  # the most issues that one bulk changelog call of Jira takes
PARALLEL_CALLS = 4  # the most calls to Jira at a time


def history_day(created):
    """Return the day of the "created" time of a Jira change history.

    The time is text such as "2026-10-07T15:00:00.000+0200", or a number of milliseconds since
    1970, as in the bulk changelog. A number gives the day in the time zone of this computer.
    """
    if isinstance(created, (int, float)) or str(created).isdigit():
        return datetime.fromtimestamp(int(created) / 1000).date()
    return date.fromisoformat(created[:10])


def status_changes_from_histories(histories):
    """Return the status changes in a list of Jira change histories as (date, new status name), oldest first."""
    def order(history):
        # Jira numbers the histories in the order they were made, so the number orders changes on one day
        number = str(history.get("id", ""))
        return history_day(history["created"]), int(number) if number.isdigit() else 0

    changes = []
    for history in sorted(histories, key=order):
        day = history_day(history["created"])
        for item in history.get("items", []):
            if item.get("field") == "status":
                changes.append((day, item.get("toString") or ""))
    return changes


def fetch_status_changes(issue_key):
    """Return the status changes of a story as a list of (date, new status name), oldest first."""
    if not is_cloud():
        # Data Center has no changelog call, but gives the whole changelog of an issue with expand
        data = jira_request("GET", f"issue/{issue_key}", params={"fields": "status", "expand": "changelog"})
        return status_changes_from_histories(((data or {}).get("changelog") or {}).get("histories", []))
    histories = []
    start_at = 0
    while True:
        data = jira_get(f"issue/{issue_key}/changelog", params={"startAt": start_at, "maxResults": 100})
        values = data.get("values", [])
        histories.extend(values)
        start_at += len(values)
        if data.get("isLast", True) or not values:
            break
    return status_changes_from_histories(histories)


def fetch_status_changes_bulk(issues):
    """Return {issue key: status changes} for the given issues, from the bulk changelog of Jira.

    issues are Jira issue dicts with an "id" and a "key". The status changes are as in
    fetch_status_changes. This raises requests.RequestException when a call fails, and
    ValueError when Jira answers in another form. Data Center has no bulk changelog, so there the
    changelogs come from a search with expand.
    """
    if not is_cloud():
        return fetch_status_changes_search([issue["key"] for issue in issues])
    key_by_id = {str(issue["id"]): issue["key"] for issue in issues}
    histories = {key: [] for key in key_by_id.values()}
    ids = list(key_by_id)
    for first in range(0, len(ids), CHANGELOG_BULK_SIZE):
        body = {"issueIdsOrKeys": ids[first:first + CHANGELOG_BULK_SIZE], "fieldIds": ["status"],
                "maxResults": 10000}
        while True:
            data = jira_post("changelog/bulkfetch", body)
            if not isinstance(data.get("issueChangeLogs"), list):
                raise ValueError("the answer has no issueChangeLogs")
            for log in data["issueChangeLogs"]:
                key = key_by_id.get(str(log.get("issueId")))
                if key is None:
                    raise ValueError(f"the answer has an unknown issue {log.get('issueId')!r}")
                histories[key].extend(log.get("changeHistories") or [])
            if not data.get("nextPageToken"):
                break
            body = dict(body, nextPageToken=data["nextPageToken"])
    return {key: status_changes_from_histories(found) for key, found in histories.items()}


def fetch_status_changes_search(keys):
    """Return {issue key: status changes} for the given keys from Data Center searches with the changelog."""
    histories = {key: [] for key in keys}
    for first in range(0, len(keys), PAGE_SIZE):
        part = keys[first:first + PAGE_SIZE]
        start_at = 0
        while True:
            data = jira_post("search", {"jql": f"key in ({', '.join(part)})", "fields": ["status"],
                                        "expand": ["changelog"], "startAt": start_at, "maxResults": PAGE_SIZE})
            page = data.get("issues", [])
            for issue in page:
                if issue.get("key") in histories:
                    histories[issue["key"]].extend((issue.get("changelog") or {}).get("histories", []))
            start_at += len(page)
            if not page or start_at >= data.get("total", 0):
                break
    return {key: status_changes_from_histories(found) for key, found in histories.items()}


def fetch_all_status_changes(issues):
    """Return {issue key: status changes} for the given Jira issue dicts, which have an "id" and a "key".

    The status changes are as in fetch_status_changes. This uses the bulk changelog of Jira,
    one call per 1000 issues. When that fails, it fetches the changelog of each issue,
    PARALLEL_CALLS at a time.
    """
    if not issues:
        return {}
    try:
        return fetch_status_changes_bulk(issues)
    except (requests.RequestException, ValueError, KeyError, TypeError) as e:
        print(f"Warning: the bulk changelog of Jira failed ({e}), so the history of each story is fetched "
              f"separately, {PARALLEL_CALLS} at a time", file=sys.stderr)
    keys = [issue["key"] for issue in issues]
    with ThreadPoolExecutor(max_workers=PARALLEL_CALLS) as pool:
        return dict(zip(keys, pool.map(fetch_status_changes, keys)))


def work_dates(status_changes, statuses):
    """Return (first day of work, day it was done) from a story's status changes, or None.

    The first day of work is the first change to a status with progress above 0. The day it was
    done is the first change to a status with progress 100, such as "Deployed to Acceptance"
    before "Done". When the story left the 100% statuses and came back, the last return counts.
    The result is None if there is no such change.
    """
    start = end = None
    finished = False
    for day, status in status_changes:
        progress = statuses.get(status.lower(), 0)
        if progress > 0 and start is None:
            start = day
        if progress >= 1.0 and not finished:
            end = day
        finished = progress >= 1.0
    if end is None:
        return None
    if start is None or start > end:
        start = end
    return start, end


def work_start_day(status_changes, statuses, work_start_progress=0.0):
    """Return the first day of a change to a status with progress above 0 and at least work_start_progress, or None."""
    for day, status in status_changes:
        progress = statuses.get(status.lower(), 0)
        if progress > 0 and progress >= work_start_progress:
            return day
    return None


def implementation_stretches(status_changes, status, statuses):
    """Return the stretches a story spent in the given status (any case) or a later one.

    The result is a list of (first day, day it moved back) pairs, oldest first. The day it
    moved back is None for a stretch that is still going on. A later status is one with more
    progress in statuses that is not done. So a story that goes back from Code Review for
    rework stays in its stretch, but the days a story was parked, for example back in Ready
    for Development, are left out. Before the first change the story counts as in an earlier status.
    """
    progress = statuses.get(status.lower(), 0)
    stretches = []
    start = None
    for day, name in status_changes:
        in_work = progress <= statuses.get(name.lower(), 0) < 1.0
        if in_work and start is None:
            start = day
        elif not in_work and start is not None:
            if day > start:  # a move back on the same day leaves no stretch
                stretches.append((start, day))
            start = None
    if start is not None:
        stretches.append((start, None))
    return stretches


def link_dependencies(issues, link_types):
    """Return {story key: {key of a story it waits for, ...}} from the Jira links between the given issues.

    Only links of the given lowercase type names count. They must work like Blocks: an issue
    that "blocks" another must finish before the other, which "is blocked by" it, can start.
    Links to issues that are not in the given list are left out.
    """
    keys = {issue["key"] for issue in issues}
    dependencies = {}
    for issue in issues:
        for link in issue["fields"].get("issuelinks") or []:
            if (link.get("type") or {}).get("name", "").lower() not in link_types:
                continue
            # Jira describes a link from this issue: it "blocks" an outwardIssue
            # and "is blocked by" an inwardIssue
            if "outwardIssue" in link:
                waiting, first = link["outwardIssue"]["key"], issue["key"]
            elif "inwardIssue" in link:
                waiting, first = issue["key"], link["inwardIssue"]["key"]
            else:
                continue
            if waiting in keys and first in keys:
                dependencies.setdefault(waiting, set()).add(first)
    return dependencies


def outside_blockers(issues, link_types):
    """Return the keys of the issues that block one of the given issues and are not among them.

    Only links of the given lowercase type names count, as in link_dependencies.
    """
    keys = {issue["key"] for issue in issues}
    blockers = set()
    for issue in issues:
        for link in issue["fields"].get("issuelinks") or []:
            if (link.get("type") or {}).get("name", "").lower() not in link_types:
                continue
            if "inwardIssue" in link and link["inwardIssue"]["key"] not in keys:
                blockers.add(link["inwardIssue"]["key"])
    return blockers


def fetch_jira_fields():
    """Return the list of all Jira fields, or [] with a warning if Jira does not give it."""
    try:
        return jira_get("field")
    except requests.RequestException as e:
        print(f"Warning: could not read the list of Jira fields ({e}), so stories and epics get no start date, "
              f"badge fields are not checked and badge tooltips show field IDs", file=sys.stderr)
        return []


def find_start_date_field(jira_fields):
    """Return the id of the Jira field named "Start date", or None if there is none."""
    for field in jira_fields:
        if field.get("name", "").lower() == "start date" and (field.get("schema") or {}).get("type") == "date":
            return field["id"]
    return None


def field_values(value):
    """Return the value of a Jira field as a list of (text, parent), or [] when the field is empty.

    This handles text, numbers, checkboxes and select lists (options with a "value"),
    cascading selects (an option with a "child" option, as "Parent > Child"),
    users (with a "displayName"), other objects with a "name", and rich text (an ADF document).
    parent is the parent option of a cascading select, and None for any other value.
    """
    if value is None or value is False or value == "":
        return []
    if isinstance(value, list):
        return [item_value for item in value for item_value in field_values(item)]
    if isinstance(value, dict) and value.get("type") == "doc":
        text = " ".join(adf_text(value).split())
        return [(text, None)] if text else []
    if isinstance(value, dict):
        for key in ("value", "displayName", "name"):
            # An option with the value 0 is that value, the same as a number field holding 0
            own = field_values(value.get(key)) if not isinstance(value.get(key), (dict, list)) else []
            if own:
                child = field_values(value.get("child"))
                parent = own[0][0]
                return [(f"{parent} > {child[0][0]}", parent) if child else (parent, None)]
        return []
    if value is True:
        return [("Yes", None)]
    if isinstance(value, float) and value.is_integer():
        return [(str(int(value)), None)]  # Jira gives numbers as floats; show 5, not 5.0
    return [(str(value), None)]


def adf_text(node):
    """Return the text in a rich text (ADF) node of Jira, with a space between its blocks.

    The text nodes inside a block are joined without a space: ADF splits a word such as
    "Pre" + bold "mium" into two text nodes wherever the formatting changes.
    Mentions, emoji, statuses, dates and links keep their text in their attrs.
    """
    kind, attrs = node.get("type"), node.get("attrs") or {}
    if kind == "text":
        return node.get("text", "")
    if kind == "hardBreak":
        return " "
    if kind in ("mention", "emoji", "status"):
        return str(attrs.get("text") or attrs.get("shortName") or "")
    if kind == "date":
        try:
            # The timestamp is midnight UTC of the date
            return datetime.fromtimestamp(int(attrs.get("timestamp")) / 1000, timezone.utc).date().isoformat()
        except (TypeError, ValueError, OverflowError, OSError):
            return ""
    if kind in ("inlineCard", "blockCard", "embedCard"):
        return f" {attrs.get('url', '')} "
    inner = "".join(adf_text(child) for child in node.get("content", []) if isinstance(child, dict))
    # A block such as a paragraph, heading or list item has content; a space keeps it apart from the next
    return f" {inner} " if "content" in node else inner


BADGE_TEXT_LENGTH = 30  # a badge without a label cuts off longer field values; the tooltip has all of them


def issue_badges(fields, badges, field_names):
    """Return the badges for an issue with these Jira fields, as [{text, title, search, color, stripe}, ...].

    search is the label and the field values in full, for the search box.

    An issue gets a badge when its issue type is one of the issue_types of that badge, or the badge
    has none, and the field of that badge has a value: one of the 'values' of the badge,
    or without 'values' any value but "No", "False" or 0. A value "Parent > Child" of a cascading
    select also matches on its parent alone. The badge shows its label, or those values of the field
    when it has no label, cut off at BADGE_TEXT_LENGTH. The label is never cut off, because the
    tooltip does not show it.
    """
    def matches(value, texts):
        text, parent = value
        return text.lower() in texts or (parent is not None and parent.lower() in texts)

    issue_type = ((fields.get("issuetype") or {}).get("name") or "").lower()
    result = []
    for badge in badges:
        if badge.get("issue_types") and issue_type not in badge["issue_types"]:
            continue
        values = field_values(fields.get(badge["field"]))
        if badge["values"]:
            values = [v for v in values if matches(v, badge["values"])]
        else:
            values = [v for v in values if not matches(v, NO_BADGE_VALUES)]
        values = [text for text, _ in values]
        if not values:
            continue
        name = field_names.get(badge["field"], badge["field"])
        text = ", ".join(values)
        if len(text) > BADGE_TEXT_LENGTH:
            text = text[:BADGE_TEXT_LENGTH - 1].rstrip() + "…"
        text = badge["label"] or text
        result.append({
            "text": text,
            "title": f"{name}: {', '.join(values)}",
            "search": f"{badge['label']} {', '.join(values)}".strip(),
            "color": badge["color"],
            "stripe": badge["stripe"],
        })
    return result


def fetch_epics(epic_keys, start_date_field=None, badges=(), field_names=None):
    """Return {epic key: {key, name, space, start, due, badges, status, original_estimate, issue_type,
    issue_type_icon_url}} for the given epics.

    space is the name of the Jira space (project) of the epic, and space_avatar the address of its
    avatar image, or "".

    start and due are YYYY-MM-DD strings, or "" when the epic has no such date in Jira.
    badges is the list from issue_badges for the [[badges]] of the configuration.
    status is the name of the Jira status, or "". original_estimate is the Original estimate in hours,
    or None when the epic has none. components is the list of the component names of the epic.
    """
    fields = ",".join(["summary", "duedate", "project", "status", "timeoriginalestimate", "issuetype",
                       COMPONENTS_FIELD]
                      + ([start_date_field] if start_date_field else [])
                      + [badge["field"] for badge in badges])
    epics = {}
    for issue in search_keys(epic_keys, fields):
        f = issue["fields"]
        epics[issue["key"]] = {
            "key": issue["key"],
            "name": f.get("summary") or issue["key"],
            "space": (f.get("project") or {}).get("name", ""),
            "space_avatar": ((f.get("project") or {}).get("avatarUrls") or {}).get("24x24", ""),
            "start": (f.get(start_date_field) or "")[:10] if start_date_field else "",
            "due": (f.get("duedate") or "")[:10],
            "badges": issue_badges(f, badges, field_names or {}),
            "status": (f.get("status") or {}).get("name", ""),
            "original_estimate": (f["timeoriginalestimate"] / 3600
                                  if f.get("timeoriginalestimate") is not None else None),
            "issue_type": (f.get("issuetype") or {}).get("name", ""),
            "issue_type_icon_url": (f.get("issuetype") or {}).get("iconUrl", ""),
            "components": issue_components(f),
        }
    return epics


def find_epic_icon_url(issues):
    """Return the address of the Epic issue type icon, or "" if Jira has none."""
    # In team-managed projects the parent of a story is its epic, with its issue type
    for issue in issues:
        parent_type = ((issue["fields"].get("parent") or {}).get("fields") or {}).get("issuetype") or {}
        if parent_type.get("name", "").lower() == "epic" and parent_type.get("iconUrl"):
            return parent_type["iconUrl"]
    try:
        issue_types = jira_get("issuetype")
    except requests.RequestException:
        return ""
    for issue_type in issue_types:
        if issue_type.get("name", "").lower() == "epic" and issue_type.get("iconUrl"):
            return issue_type["iconUrl"]
    return ""


def fetch_icon_images(urls):
    """Download icon images from Jira and return {address: data URI}.

    An icon that cannot be downloaded is left out, with a warning.
    """
    def download(url):
        # An icon on the site address is fetched through the gateway too, when there is one. The login
        # goes only to the Jira site itself, never to another server that an icon address names.
        own = url.startswith(JIRA_URL + "/")
        if own:
            url = jira_api_url() + url[len(JIRA_URL):]
        try:
            resp = requests.get(url, timeout=30, **(jira_auth() if own else {}))
            resp.raise_for_status()
        except requests.RequestException as e:
            print(f"Warning: could not download icon {url}: {e}", file=sys.stderr)
            return None
        content_type = resp.headers.get("Content-Type", "").split(";")[0].strip()
        if not content_type.startswith("image/"):
            print(f"Warning: icon {url} is not an image ({content_type or 'no type'})", file=sys.stderr)
            return None
        return f"data:{content_type};base64,{base64.b64encode(resp.content).decode('ascii')}"

    urls = sorted(set(urls))
    with ThreadPoolExecutor(max_workers=PARALLEL_CALLS) as pool:
        return {url: image for url, image in zip(urls, pool.map(download, urls)) if image}


def resolve_epic_for_issue(issue, epic_cache):
    """Resolve epic name for an issue, using and updating the cache."""
    cache_key = None
    parent = issue["fields"].get("parent")
    if parent:
        cache_key = parent.get("key")
    else:
        cache_key = issue["fields"].get("customfield_10014")

    if cache_key and cache_key in epic_cache:
        return epic_cache[cache_key]

    epic_name = resolve_epic_name(issue)
    if cache_key:
        epic_cache[cache_key] = epic_name
    return epic_name


DAY_KEYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DEFAULT_WORKDAYS = ("mon", "tue", "wed", "thu", "fri")


def is_in_team(d, availability):
    """Return True if date d is in one of the in_team periods of this member, or if there are none."""
    periods = availability.get("in_team")
    if periods is None:
        return True
    return any((first is None or first <= d) and (last is None or d <= last) for first, last in periods)


def last_team_day(availability):
    """Return the last day of the last in_team period of this member, or None if there is no last day."""
    periods = availability.get("in_team")
    if not periods or any(last is None for _, last in periods):
        return None
    return max(last for _, last in periods)


def hours_on(d, availability):
    """Return the hours this member works on date d. A day off, or a day outside the team, has 0 hours."""
    if d in availability.get("days_off", ()) or not is_in_team(d, availability):
        return 0
    return availability.get(DAY_KEYS[d.weekday()], 0)


def hours_worked(start, end, availability):
    """Return the hours this member works from start up to end (not included)."""
    hours = 0
    d = start
    while d < end:
        hours += hours_on(d, availability)
        d += timedelta(days=1)
    return hours


def next_working_day(d, availability):
    """Return the first day from d on where this member has hours > 0, or None if there is no such day."""
    last = last_team_day(availability)
    while last is None or d <= last:
        if hours_on(d, availability) > 0:
            return d
        d += timedelta(days=1)
    return None


def has_working_hours(availability):
    """Return True if the member has hours on at least one weekday."""
    return sum(availability.get(d, 0) for d in ("mon", "tue", "wed", "thu", "fri")) > 0


def day_start(d):
    """Return the moment date d starts, at 00:00."""
    return datetime.combine(d, time())


def format_moment(moment):
    """Return a moment as YYYY-MM-DD at 00:00, and as YYYY-MM-DD HH:MM at any other minute."""
    moment = day_start(moment.date()) + timedelta(minutes=round((moment - day_start(moment.date())).seconds / 60))
    return moment.strftime("%Y-%m-%d" if moment.time() == time() else "%Y-%m-%d %H:%M")


def parse_moment(text):
    """Return the moment of a YYYY-MM-DD or YYYY-MM-DD HH:MM text. A date without a time is at 00:00."""
    return datetime.fromisoformat(text)


def last_day(end):
    """Return the last day of a bar from its end, the moment after its work (YYYY-MM-DD [HH:MM])."""
    return (parse_moment(end) - timedelta(minutes=1)).date()


def next_working_moment(moment, availability):
    """Return the first moment from moment on where this member works, or None if there is no such moment."""
    if moment.time() != time() and hours_on(moment.date(), availability) > 0:
        return moment
    day = next_working_day(moment.date() + timedelta(days=0 if moment.time() == time() else 1), availability)
    return day_start(day) if day else None


def plan_work(first_moment, availability, hours):
    """Plans hours of work for one person from first_moment on, spreading each day's hours over that whole day.

    Returns (start, end, hours left), or None without a working day; hours are left when the person leaves first.
    """
    start = next_working_moment(first_moment, availability)
    if start is None:
        return None
    moment = start
    remaining = hours
    while True:
        day = moment.date()
        day_hours = hours_on(day, availability)
        left_today = day_hours * (1 - (moment - day_start(day)) / timedelta(days=1))
        if remaining <= left_today:
            return start, moment + timedelta(days=remaining / day_hours), 0
        remaining -= left_today
        next_moment = next_working_moment(day_start(day + timedelta(days=1)), availability)
        if next_moment is None:
            return start, day_start(day + timedelta(days=1)), remaining
        moment = next_moment


def pick_member(member_states, team, earliest, hours):
    """Return (name, plan) of the auto-assign member who finishes the work first.

    member_states has the first free moment of each member. A member who can finish the work wins
    over a member who leaves the team before it is done. If nobody can finish it, the member with
    the fewest hours left wins. hours is a number, or a function that gives the hours of a member's name,
    for members with their own velocity.
    """
    plans = {}
    for name, free_from in member_states.items():
        if team[name].get("auto_assign", True):
            plan = plan_work(max(free_from, earliest), team[name], hours(name) if callable(hours) else hours)
            if plan is not None:
                plans[name] = plan
    if not plans:
        print("Error: no team member with auto_assign has working days left in the plan", file=sys.stderr)
        sys.exit(1)
    name = min(plans, key=lambda n: (plans[n][2], plans[n][1], plans[n][0]))
    return name, plans[name]


def topological_sort(keys, dependencies):
    """Sort keys so dependencies come before dependents.

    Uses Kahn's algorithm with original index as tiebreaker
    to preserve the input order where possible.
    Keys involved in circular deps are appended at the end.
    """
    key_set = set(keys)
    in_degree = {k: 0 for k in keys}
    dependents = {k: [] for k in keys}

    for key in keys:
        for dep in dependencies.get(key, []):
            if dep in key_set:
                in_degree[key] += 1
                dependents[dep].append(key)

    key_index = {k: i for i, k in enumerate(keys)}
    queue = [(key_index[k], k) for k in keys if in_degree[k] == 0]
    heapq.heapify(queue)

    result = []
    while queue:
        _, key = heapq.heappop(queue)
        result.append(key)
        for dep in dependents[key]:
            in_degree[dep] -= 1
            if in_degree[dep] == 0:
                heapq.heappush(queue, (key_index[dep], dep))

    # Append any remaining keys (circular dependencies)
    remaining = [k for k in keys if k not in set(result)]
    if remaining:
        print(f"Warning: circular dependencies detected among {remaining}", file=sys.stderr)
        result.extend(remaining)

    return result


def schedule_stories(config, story_data, ordered_keys, done_dates=None, now=None):
    """Schedule stories onto team members based on availability.

    ordered_keys is the merged, deduplicated list of story keys (epics first, then individual).
    done_dates is {story_key: (first day, last day)} for done stories with known dates. Those
    stories are placed on these days. Other done stories are placed at the start of the plan.
    Open work starts at now at the earliest, the current time by default.
    Returns list of dicts with keys:
        key, title, epic, assignee, status, start, end
    Start and end are moments as YYYY-MM-DD [HH:MM]; end is the moment the work is done.
    """
    done_dates = done_dates or {}

    # Plan the stories in groups, keeping the given order within a group:
    # done (so they don't inflate epic end dates), started, in the active sprint, the rest.
    # Started means at least the progress of work_starts_at in [statuses], or above 0 without it.
    # With progress_from_time_spent, a story with hours logged has started too.
    def _group(key):
        if key not in story_data:
            return 3
        fields = story_data[key]["fields"]
        progress = config.statuses.get(fields.get("status", {}).get("name", "").lower(), 0)
        if progress >= 1.0:
            return 0
        started = (progress >= config.work_start_progress) if config.work_start_progress > 0 else (progress > 0)
        if started or (config.progress_from_time_spent and get_time_spent_hours(fields) > 0):
            return 1
        if in_active_sprint(fields):
            return 2
        return 3

    ordered_keys = sorted(ordered_keys, key=_group)
    # Then make sure dependencies are always scheduled before dependents
    ordered_keys = topological_sort(ordered_keys, config.dependencies)

    # Without auto-assign, stories without an assignee are planned one after another
    # under "Unassigned", on a standard week
    standard_week = dict({day: 8 for day in config.workdays}, days_off=config.holidays)
    team = dict(config.team)
    if not config.auto_assign:
        team["Unassigned"] = standard_week

    # A story assigned in Jira to someone outside [team] stays with that person, who gets
    # their own row on a standard week and is never given other stories
    outsiders = sorted({get_assignee(story_data[key]["fields"]) for key in ordered_keys
                        if key in story_data and not story_data[key].get("_external")}
                       - set(team) - {"Unassigned"})
    for name in outsiders:
        print(f"Note: {name} is not in [team], planning their stories on a standard week", file=sys.stderr)
        team[name] = dict(standard_week, auto_assign=False)

    member_states = {}  # {name: first moment the member is free}, only for members with working days left
    for name in team:
        if has_working_hours(team[name]):
            first_moment = next_working_moment(day_start(config.start_date), team[name])
            if first_moment is not None:
                member_states[name] = first_moment

    scheduled = []
    story_end_dates = {}  # {story_key: the moment it is done} for dependency resolution
    last_story = {}  # {member: key of the last open story planned on the member}
    done_keys = set()  # the stories that are done, which never set the start of another story
    now = now or datetime.now()

    for story_key in ordered_keys:
        if story_key not in story_data:
            continue

        issue = story_data[story_key]
        title = issue["fields"]["summary"]
        status = issue["fields"].get("status", {}).get("name", "")
        assignee_name = get_assignee(issue["fields"])
        sprint = get_sprint(issue["fields"])

        if issue.get("_external"):
            entry = schedule_external(config, story_key, issue, done_dates, story_end_dates, story_data, now)
            story_end_dates[story_key] = parse_moment(entry["end"])
            scheduled.append(entry)
            continue

        sp = get_story_points_numeric(issue["fields"])
        estimate = estimate_hours(issue["fields"], config.velocity, config.estimate_source)

        def work_for(member_name):
            """Return (total hours, hours left, progress, progress from time spent) for this member.

            Story points count at the velocity of the member, or the team velocity when the member has none.
            """
            velocity = team.get(member_name, {}).get("velocity") or config.velocity
            member_estimate = estimate_hours(issue["fields"], velocity, config.estimate_source)
            total = member_estimate if member_estimate is not None else default_hours_for(issue["fields"], config)
            done, from_spent = story_progress(issue["fields"], total, config)

            # Scale down remaining hours by progress (done stories keep full estimate)
            left = total if done >= 1.0 else total * (1.0 - done)

            # A story that started in the implementation status has already used part of its estimate.
            # It has what is left of the estimate after the hours worked in that status or a later one,
            # or what its status says is left if that is less. Over the estimate, only its status says
            # what is left. The days it was parked in an earlier status don't count as worked.
            # The hours worked are counted on the week of the Jira assignee, or a standard week.
            # Hours logged in Jira replace this count, so it is skipped when the progress comes from them.
            if done < 1.0 and issue.get("_implementation_date"):
                worked_week = team.get(assignee_name, standard_week)
                stretches = issue.get("_implementation_stretches", [])
                worked = sum(hours_worked(date.fromisoformat(start), date.fromisoformat(end) if end else now.date(),
                                          worked_week)
                             for start, end in stretches)
                if any(not end for _, end in stretches):
                    # A story still in the implementation status has also used the part of today before now
                    worked += hours_on(now.date(), worked_week) * ((now - day_start(now.date())) / timedelta(days=1))
                if total - worked > 0 and not from_spent:
                    left = min(left, total - worked)
            return total, left, done, from_spent

        # The Jira assignee's velocity, until the story goes to another member
        total_hours, hours, progress, from_time_spent = work_for(assignee_name)

        member = None
        auto_assigned = False
        reasons = []  # what set the start of an open story: member, dependency, start_date, plan_start, available
        if progress >= 1.0 and story_key in done_dates:
            # A done story is shown on the days it was worked on, from its Jira status history
            first_day, done_day = done_dates[story_key]
            start_date, end_date = day_start(first_day), day_start(done_day + timedelta(days=1))
        else:
            # The story starts after its dependencies are finished, and an open story not in the past
            earliest = day_start(config.start_date)
            start_limit = None  # the day of the Start date, when it was applied
            for dep_key in config.dependencies.get(story_key, []):
                if dep_key in story_end_dates:
                    earliest = max(earliest, story_end_dates[dep_key])
                elif dep_key not in story_data:
                    print(f"Warning: dependency {dep_key} for {story_key} not in scheduled set, ignoring", file=sys.stderr)
            if progress < 1.0:
                earliest = max(earliest, now)
                # Work that has not started yet waits for the Start date of the story in Jira,
                # or else that of its epic
                if issue.get("_start_date") and _group(story_key) > 1:
                    try:
                        start_limit = day_start(date.fromisoformat(issue["_start_date"]))
                        earliest = max(earliest, start_limit)
                    except ValueError:
                        print(f"Warning: start date '{issue['_start_date']}' of {story_key} is not a date, "
                              f"ignoring it", file=sys.stderr)

            if progress >= 1.0:
                # A done story keeps its assignee from Jira and takes no time from anyone.
                # Without Jira dates, it is placed on standard working days from the plan start.
                plan = plan_work(earliest, standard_week, hours)
            else:
                # A story assigned in Jira stays with its assignee, also one outside [team].
                # Other stories go to the auto-assign member who finishes them first, or to
                # "Unassigned" when auto_assign is false.
                plan = None
                if assignee_name in member_states:
                    member = assignee_name
                    plan = plan_work(max(member_states[member], earliest), team[member], hours)
                    if plan is None:
                        member = None
                if member is None:
                    action = "auto-assigning" if config.auto_assign else "planning under 'Unassigned'"
                    if assignee_name != "Unassigned":
                        print(f"Warning: assignee '{assignee_name}' for {story_key} has no working hours left "
                              f"in the plan, {action}", file=sys.stderr)
                    if config.auto_assign:
                        # Each member is planned with the hours of the story at their own velocity
                        member, plan = pick_member(member_states, team, earliest, lambda name: work_for(name)[1])
                        total_hours, hours, progress, from_time_spent = work_for(member)
                        auto_assigned = True
                    else:
                        member = "Unassigned"
                        plan = plan_work(max(member_states[member], earliest), team[member], hours)
                if plan[2] > 0:
                    print(f"Warning: {story_key} does not fit before '{member}' leaves the team on "
                          f"{last_day(format_moment(plan[1]))}, so its bar ends there", file=sys.stderr)
            start_date, end_date, _ = plan

            if progress < 1.0:
                # A constraint sets the start when the member would start at the same moment given only that
                def binds(moment):
                    return next_working_moment(moment, team[member]) == start_date
                if member in last_story and binds(member_states[member]):
                    reasons.append({"kind": "member", "key": last_story[member]})
                for dep_key in config.dependencies.get(story_key, []):
                    if dep_key in story_end_dates and dep_key not in done_keys and binds(story_end_dates[dep_key]):
                        reasons.append({"kind": "dependency", "key": dep_key})
                if start_limit is not None and binds(start_limit):
                    reasons.append({"kind": "start_date", "key": issue["_start_date"]})
                if not reasons and start_date != now:
                    # Nothing queued the story, yet it starts later than now: the plan starts later,
                    # or the member was not working until then
                    plan_first = day_start(config.start_date)
                    if plan_first > now and start_date == next_working_moment(plan_first, team[member]):
                        reasons.append({"kind": "plan_start", "key": ""})
                    else:
                        reasons.append({"kind": "available", "key": ""})

            if progress < 1.0 and hours < total_hours:
                # The done part of a started story takes no capacity. It is drawn before the planned start of
                # the remaining work, so the progress fill of the bar ends where the remaining work starts.
                progress = 1.0 - hours / total_hours
                start_date -= (end_date - start_date) * (progress / (1.0 - progress))

        if member is not None:
            # Only open stories take time from their member
            free_from = next_working_moment(end_date, team[member])
            if free_from is None:
                del member_states[member]
            else:
                member_states[member] = free_from
            if progress < 1.0:
                last_story[member] = story_key
        story_end_dates[story_key] = end_date
        if progress >= 1.0:
            done_keys.add(story_key)

        scheduled.append({
            "key": story_key,
            "title": title,
            "epic": issue.get("_epic", NO_EPIC),
            "epic_key": issue.get("_epic_key", ""),
            "assignee": member or assignee_name,
            "auto_assigned": auto_assigned,  # the planner picked the member, not Jira
            "status": status,
            "sprint": sprint,
            "due": issue["fields"].get("duedate") or "",
            "start_date": issue.get("_start_date", ""),  # the Start date from Jira, of the story or its epic
            "created": (issue["fields"].get("created") or "")[:10],
            "implementation_date": issue.get("_implementation_date", ""),
            "implementation_stretches": issue.get("_implementation_stretches", []),
            "implementation_status": config.implementation_status,
            "issue_type":(issue["fields"].get("issuetype") or {}).get("name", ""),
            "issue_type_icon_url": (issue["fields"].get("issuetype") or {}).get("iconUrl", ""),
            "badges": issue.get("_badges", []),
            "effort": 0 if progress >= 1.0 else hours,
            "total_hours": total_hours,
            "progress": progress,
            # The hours logged in Jira, when the progress comes from them
            "time_spent": get_time_spent_hours(issue["fields"]) if from_time_spent else None,
            "points": sp,
            "hours_estimate": get_hours_estimate(issue["fields"]),
            "estimated": estimate is not None,
            "start": format_moment(start_date),
            "end": format_moment(end_date),
            "critical_reasons": reasons,
        })

    return scheduled


EXTERNAL_ASSIGNEE = "External"  # the assignee shown for external work, which has a processing time


def is_weekday(d):
    """Return True if date d is a weekday, Monday to Friday."""
    return d.weekday() < 5


def first_weekday_moment(moment):
    """Return moment when it is on a weekday, else the start of the next Monday."""
    while not is_weekday(moment.date()):
        moment = day_start(moment.date() + timedelta(days=1))
    return moment


def add_weekdays(moment, days):
    """Return (start, end) of days weekdays of work from moment on: Monday to Friday, whole days of 24 hours.

    The work starts at the first weekday moment from moment on, and skips Saturdays and Sundays.
    """
    start = moment = first_weekday_moment(moment)
    remaining = days
    while True:
        left_today = 1 - (moment - day_start(moment.date())) / timedelta(days=1)
        if remaining <= left_today:
            return start, moment + timedelta(days=remaining)
        remaining -= left_today
        moment = first_weekday_moment(day_start(moment.date() + timedelta(days=1)))


def weekdays_between(start, end):
    """Return the weekdays, in parts of a day, from moment start up to moment end."""
    total = 0.0
    moment = start
    while moment < end:
        next_day = day_start(moment.date() + timedelta(days=1))
        if is_weekday(moment.date()):
            total += (min(next_day, end) - moment) / timedelta(days=1)
        moment = next_day
    return total


def schedule_external(config, story_key, issue, done_dates, story_end_dates, story_data, now):
    """Return the scheduled entry of an external work item, as in schedule_stories.

    An external work item has a processing time in weekdays, Monday to Friday, holidays included, and
    takes no hours of the team. A done item is placed on the days of its status history. A started item
    runs from the day it started, and while it is open it does not end before now. Other items start after
    the work they wait for, at now at the earliest, and not before their Start date in Jira.
    """
    fields = issue["fields"]
    status = fields.get("status", {}).get("name", "")
    progress = config.statuses.get(status.lower(), 0)
    days = processing_days(fields, config.processing_time_field) or 0.0

    if progress >= 1.0:
        if story_key in done_dates:
            first_day, done_day = done_dates[story_key]
            start, end = day_start(first_day), day_start(done_day + timedelta(days=1))
        else:
            start, end = add_weekdays(day_start(config.start_date), days)
    elif issue.get("_external_started"):
        start, end = add_weekdays(day_start(date.fromisoformat(issue["_external_started"])), days)
        end = max(end, now)
        # Its bar fills up with the part of the processing time that has passed, in weekdays
        total = weekdays_between(start, end)
        progress = min(weekdays_between(start, now) / total, 0.99) if total > 0 else 0.0
    else:
        start = max(day_start(config.start_date), now)
        for dep_key in config.dependencies.get(story_key, []):
            if dep_key in story_end_dates:
                start = max(start, story_end_dates[dep_key])
            elif dep_key not in story_data:
                print(f"Warning: dependency {dep_key} for {story_key} not in scheduled set, ignoring", file=sys.stderr)
        if issue.get("_start_date"):
            try:
                start = max(start, day_start(date.fromisoformat(issue["_start_date"])))
            except ValueError:
                print(f"Warning: start date '{issue['_start_date']}' of {story_key} is not a date, "
                      f"ignoring it", file=sys.stderr)
        start, end = add_weekdays(start, days)
        progress = 0.0

    return {
        "key": story_key,
        "title": fields["summary"],
        "epic": issue.get("_epic", NO_EPIC),
        "epic_key": issue.get("_epic_key", ""),
        "assignee": EXTERNAL_ASSIGNEE,
        "auto_assigned": False,
        "status": status,
        "sprint": get_sprint(fields),
        "due": fields.get("duedate") or "",
        # Only its own Start date: that of its epic or group is just the earliest start of a whole chain
        "start_date": issue.get("_own_start_date", ""),
        "created": (fields.get("created") or "")[:10],
        "implementation_date": "",
        "implementation_stretches": [],
        "implementation_status": config.implementation_status,
        "issue_type": (fields.get("issuetype") or {}).get("name", ""),
        "issue_type_icon_url": (fields.get("issuetype") or {}).get("iconUrl", ""),
        "badges": issue.get("_badges", []),
        # External work takes no hours of the team
        "effort": 0,
        "total_hours": 0,
        "progress": progress,
        "time_spent": None,
        "points": None,
        "hours_estimate": None,
        "estimated": True,
        "external": True,
        "processing_days": days,
        # The weekdays left of the processing time, from now
        "remaining_days": 0.0 if progress >= 1.0 else max(0.0, min(days, weekdays_between(max(start, now), end))),
        "start": format_moment(start),
        "end": format_moment(end),
        # External work has no team member to wait for, so its start has no critical reasons
        "critical_reasons": [],
    }


def critical_texts(story, scheduled_by_key):
    """Return the tooltip lines for the reasons that set the start of a story on the critical path."""
    texts = []
    for r in story["critical_reasons"]:
        if r["kind"] == "start_date":
            texts.append(f"waits for its Start date {r['key']}")
        elif r["kind"] == "plan_start":
            texts.append("starts at the plan start")
        elif r["kind"] == "available":
            texts.append(f"waits for {story['assignee']} to be available")
        elif r["key"] in scheduled_by_key:
            other = scheduled_by_key[r["key"]]
            texts.append(f"after {r['key']} ({other['assignee']})" if r["kind"] == "member"
                         else f"blocked by {r['key']}")
    return texts or ["starts now"]


def critical_path(scheduled):
    """Return the keys of the open stories on the critical path of the plan.

    The path walks back from the open stories that end last, through the member and dependency
    reasons that set the start of each story. The other reasons (start_date, plan_start, available)
    end the chain, as does a story without reasons, which starts now.
    """
    open_stories = {s["key"]: s for s in scheduled if s["progress"] < 1.0}
    if not open_stories:
        return set()
    last_end = max(parse_moment(s["end"]) for s in open_stories.values())
    todo = [key for key, s in open_stories.items() if parse_moment(s["end"]) == last_end]
    path = set()
    while todo:
        key = todo.pop()
        if key in path:
            continue
        path.add(key)
        todo.extend(r["key"] for r in open_stories[key]["critical_reasons"]
                    if r["kind"] in ("member", "dependency") and r["key"] in open_stories)
    return path


def plan_snapshot(scheduled, status_map, run_date):
    """Return the plan of one run as a dict that can be stored as JSON.

    Story "end" is the moment the work is done, as in the scheduled stories. Plans from before
    moments were used have dates only, which are at 00:00, so their end is the day after the last day.
    """
    stories = []
    for s in scheduled:
        progress = s.get("progress", status_map.get(s["status"].lower(), 0))
        stories.append({
            "key": s["key"],
            "title": s["title"],
            "epic": s["epic"],
            "epic_key": s.get("epic_key", ""),
            "issue_type": s.get("issue_type", ""),
            "issue_type_icon_url": s.get("issue_type_icon_url", ""),
            "status": s["status"],
            "progress": progress,
            "total_hours": s["total_hours"],
            "remaining_hours": s["effort"],
            "start": s["start"],
            "end": s["end"],
        })
    return {"date": run_date.isoformat(), "stories": stories}


def load_snapshots(history_dir):
    """Return all plan-YYYY-MM-DD.json snapshots in history_dir, oldest first."""
    snapshots = []
    for path in sorted(glob.glob(os.path.join(history_dir, "plan-*.json"))):
        try:
            with open(path, encoding="utf-8") as f:
                snapshot = json.load(f)
            date.fromisoformat(snapshot["date"])
        except (OSError, ValueError, KeyError) as e:
            print(f"Warning: skipping snapshot {path}: {e}", file=sys.stderr)
            continue
        snapshots.append(snapshot)
    snapshots.sort(key=lambda s: s["date"])
    return snapshots


def pick_baseline(snapshots, run_date, since=None):
    """Return the snapshot to compare with, or None. A snapshot of run_date is never used.

    Without since, this is the latest snapshot. With since, it is the latest snapshot on or
    before that date, or the oldest snapshot if there is none before it.
    """
    earlier = [s for s in snapshots if s["date"] < run_date.isoformat()]
    if not earlier:
        return None
    if since is None:
        return earlier[-1]
    on_or_before = [s for s in earlier if s["date"] <= since.isoformat()]
    baseline = on_or_before[-1] if on_or_before else earlier[0]
    if baseline["date"] != since.isoformat():
        print(f"Warning: there is no earlier snapshot of {since} to compare with, "
              f"using the one of {baseline['date']}", file=sys.stderr)
    return baseline


def working_days_between(start, end, holidays, workdays=DEFAULT_WORKDAYS):
    """Return the number of weekdays that are not holidays from start up to end.

    The result is negative when end is before start.
    """
    sign = 1
    if end < start:
        start, end, sign = end, start, -1
    days = 0
    d = start
    while d < end:
        if DAY_KEYS[d.weekday()] in workdays and d not in holidays:
            days += 1
        d += timedelta(days=1)
    return sign * days


def epic_spans(stories):
    """Return {epic name: (first start, last end)} for a list of snapshot stories."""
    spans = {}
    for s in stories:
        start, end = spans.get(s["epic"], (s["start"], s["end"]))
        spans[s["epic"]] = (min(start, s["start"]), max(end, s["end"]))
    return spans


def format_hours(hours):
    """Return hours as "8h" or "7.5h"."""
    return f"{hours:.0f}h" if hours == int(hours) else f"{hours:.1f}h"


def format_points(points):
    """Return story points as "5" or "0.5", or "" for a story without points."""
    return "" if points is None else f"{points:g}"


def story_age_days(created):
    """Return the number of days from a created date (YYYY-MM-DD) up to today, or None without a date."""
    if not created:
        return None
    try:
        return max((date.today() - date.fromisoformat(created[:10])).days, 0)
    except ValueError:
        return None


HOURS_PER_DAY = 8  # one working day, to turn an estimate in hours into days


def implementation_work_days(stretches, holidays, workdays=DEFAULT_WORKDAYS):
    """Return the working days in the given stretches, or None without stretches.

    Each stretch is [first day, day it moved back] as YYYY-MM-DD, with "" for a stretch that is
    still going on, which counts up to today. Days outside workdays and holidays don't count. A stretch that
    started today, or that ended on the day it started, has 0 days.
    """
    if not stretches:
        return None
    try:
        return sum(max(working_days_between(date.fromisoformat(start[:10]),
                                            date.fromisoformat(end[:10]) if end else date.today(),
                                            set(holidays), workdays), 0)
                   for start, end in stretches)
    except ValueError:
        return None


def sprint_number(sprint):
    """Return the number at the end of a sprint name, such as "26" for "DTIC Sprint 26", or the whole name."""
    match = re.search(r"(\d+)\s*$", sprint)
    return match.group(1) if match else sprint


def format_signed(value, unit):
    """Return a number with its sign and unit, for example "+8h" or "−3 working days"."""
    sign = "+" if value > 0 else "−" if value < 0 else ""
    number = format_hours(abs(value))[:-1] if unit == "h" else f"{abs(value):g}"
    return f"{sign}{number}{unit}"


def fetch_epic_worklog_hours(epic_keys):
    """Return {epic key: {Monday: hours}} of all the worklogs on the given epics.

    The hours of a worklog count in the week, as its Monday, of the day it started. All worklogs
    count, whoever logged them. The epics are fetched PARALLEL_CALLS at a time. When a request
    fails, this prints a warning and gives None for that epic, which then has no budget chart.
    """
    def fetch(epic_key):
        hours = {}
        start_at = 0
        try:
            while True:
                data = jira_get(f"issue/{epic_key}/worklog", params={"startAt": start_at, "maxResults": 1000})
                found = data.get("worklogs", [])
                for worklog in found:
                    day = date.fromisoformat(worklog["started"][:10])
                    monday = day - timedelta(days=day.weekday())
                    hours[monday] = hours.get(monday, 0.0) + worklog.get("timeSpentSeconds", 0) / 3600
                start_at += len(found)
                if not found or start_at >= data.get("total", 0):
                    return hours
        except (requests.RequestException, ValueError, KeyError, TypeError) as e:
            print(f"Warning: could not read the worklogs of epic {epic_key} ({e}), so it has no budget chart",
                  file=sys.stderr)
            return None

    with ThreadPoolExecutor(max_workers=PARALLEL_CALLS) as pool:
        return dict(zip(epic_keys, pool.map(fetch, epic_keys)))


def budget_series(epic, stories, done_days, worklog_hours, velocity, today, estimate_source="points"):
    """Return the weekly Spent and EAC of an epic, for its budget chart.

    epic is an entry of fetch_epics and stories are the Jira issues of the epic. done_days is
    {story key: day it became done}, with the day of creation for a done story without a day.
    worklog_hours is {Monday: hours} from fetch_epic_worklog_hours, and velocity the hours per story point.
    The weeks run by Monday from the first week with booked hours up to the week before today, as the
    hours of the current week are imported only after it ends. An epic without booked hours before this
    week has no weeks and no chart. spent is the
    cumulative worklog hours. The ETC of a week is the estimate in hours of the stories that exist and
    are not done at the end of that week, from estimate_hours, and eac is spent plus ETC, or None before
    the first week with an estimated story. unestimated lists the open stories without an estimate, which
    count as 0.
    """
    def monday(day):
        return day - timedelta(days=day.weekday())

    created = {story["key"]: date.fromisoformat(story["fields"]["created"][:10]) for story in stories}
    estimates = {story["key"]: estimate_hours(story["fields"], velocity, estimate_source) for story in stories}
    unestimated = [key for key in created if estimates[key] is None and key not in done_days]
    result = {"key": epic["key"], "name": epic["name"], "status": epic["status"],
              "baseline": epic["original_estimate"], "weeks": [], "spent": [], "eac": [],
              "unestimated": unestimated}
    last_week = monday(today) - timedelta(days=7)
    booked = [week for week, hours in worklog_hours.items() if hours > 0 and week <= last_week]
    if not booked:
        return result
    weeks = []
    week = min(booked)
    while week <= last_week:
        weeks.append(week)
        week += timedelta(days=7)

    done = done_days
    first_estimate = min((created[key] for key in estimates if estimates[key] is not None), default=None)
    spent = 0.0
    for week in weeks:
        end = week + timedelta(days=6)
        spent += worklog_hours.get(week, 0.0)
        etc = sum(estimates[key] or 0 for key in created
                  if created[key] <= end and not (key in done and done[key] <= end))
        result["weeks"].append(week)
        result["spent"].append(spent)
        result["eac"].append(spent + etc if first_estimate is not None and end >= first_estimate else None)
    return result


def budget_series_list(epics_info, stories_by_epic, done_days, worklog_hours, velocity, today,
                       estimate_source="points"):
    """Return the budget_series of each epic of stories_by_epic, {epic key: [stories]}, in that order.

    worklog_hours is the result of fetch_epic_worklog_hours. An epic whose worklogs could not be read
    (None) is left out, so it has no budget chart.
    """
    return [budget_series(epics_info[key], stories, done_days, worklog_hours[key], velocity, today, estimate_source)
            for key, stories in stories_by_epic.items() if worklog_hours.get(key) is not None]


def nice_ceiling(value):
    """Return the smallest number of 1, 2 or 5 times a power of ten that is at least value (at least 1)."""
    power = 1
    while power * 10 < value:
        power *= 10
    return next(factor * power for factor in (1, 2, 5, 10) if factor * power >= value)


def budget_html(series, active_statuses):
    """Return the HTML of the budget section: a small line chart per epic with Baseline, Spent and EAC.

    series is the list of budget_series results and active_statuses the lowercase statuses whose cards
    are shown while "Show done stories" is off (data-active="1"). Returns "" when no series has weeks.
    Each week has an invisible full-height rectangle with a title, which shows the three values on hover.
    """
    # One unit of the chart is one pixel on the page, so its text has the size of the page's text
    width, height = 540, 220
    left, right, top, bottom = 48, 12, 12, 28

    def hours(value):
        return "\u2013" if value is None else f"{value:.0f} h"

    cards = []
    for item in series:
        weeks = item["weeks"]
        if not weeks:
            continue
        baseline = item["baseline"]
        top_value = max([baseline or 0] + list(item["spent"]) + [v for v in item["eac"] if v is not None])
        y_max = 4 * nice_ceiling(top_value * 1.1 / 4)
        plot_width, plot_height = width - left - right, height - top - bottom
        step = plot_width / len(weeks)

        def x_of(index):
            return left + step * (index + 0.5)

        def y_of(value):
            return top + plot_height * (1 - value / y_max)

        parts = [f'<svg class="budget-svg chart-svg" viewBox="0 0 {width} {height}" role="img" '
                 f'aria-label="Budget of {html.escape(item["name"])}">']
        for tick in range(5):
            value = y_max * tick // 4
            parts.append(f'<line class="grid" x1="{left}" y1="{y_of(value):.1f}" x2="{width - right}" '
                         f'y2="{y_of(value):.1f}"/>')
            parts.append(f'<text class="axis" x="{left - 6}" y="{y_of(value) + 5:.1f}" '
                         f'text-anchor="end">{value:.0f}</text>')
        label_every = -(-len(weeks) // 12)
        for index, week in enumerate(weeks):
            if index % label_every == 0:
                parts.append(f'<text class="axis" x="{x_of(index):.1f}" y="{height - 8}" '
                             f'text-anchor="middle">W{week.isocalendar()[1]:02d}</text>')
        if baseline is not None:
            parts.append(f'<line class="budget-baseline" x1="{left}" y1="{y_of(baseline):.1f}" '
                         f'x2="{width - right}" y2="{y_of(baseline):.1f}"/>')
        parts.append(f'<line class="budget-now" x1="{x_of(len(weeks) - 1):.1f}" y1="{top}" '
                     f'x2="{x_of(len(weeks) - 1):.1f}" y2="{top + plot_height}"/>')
        spent_points = [(x_of(i), y_of(v)) for i, v in enumerate(item["spent"])]
        eac_points = [(x_of(i), y_of(v)) for i, v in enumerate(item["eac"]) if v is not None]
        for name, points in (("spent", spent_points), ("eac", eac_points)):
            joined = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
            parts.append(f'<polyline class="budget-{name}" points="{joined}"/>')
        # Spent has round dots and EAC square ones, so the lines differ by more than color
        parts.extend(f'<circle class="budget-spent-dot" cx="{x:.1f}" cy="{y:.1f}" r="3"/>' for x, y in spent_points)
        parts.extend(f'<rect class="budget-eac-dot" x="{x - 3:.1f}" y="{y - 3:.1f}" width="6" height="6"/>'
                     for x, y in eac_points)
        for index, week in enumerate(weeks):
            iso_year, iso_week, _ = week.isocalendar()
            parts.append(f'<rect class="budget-hover" x="{x_of(index) - step / 2:.1f}" y="{top}" '
                         f'width="{step:.1f}" height="{plot_height}"><title>W{iso_week:02d}-{iso_year}: '
                         f'Baseline {hours(baseline)}, Spent {hours(item["spent"][index])}, '
                         f'EAC {hours(item["eac"][index])}</title></rect>')
        parts.append("</svg>")

        active = "1" if item["status"].lower() in active_statuses else "0"
        summary = (f'Baseline {hours(baseline)} \u00b7 Spent {hours(item["spent"][-1])} \u00b7 '
                   f'EAC {hours(item["eac"][-1])}')
        cards.append(f'<div class="budget-card" data-active="{active}">'
                     f'<div class="budget-title">{html.escape(item["name"])} '
                     f'<span class="budget-key note">{html.escape(item["key"])}</span></div>'
                     f'<div class="budget-summary note">{summary}</div>{"".join(parts)}</div>')
    if not cards:
        return ""
    legend = ('<span class="legend budget-legend">'
              '<span class="legend-item"><span class="swatch baseline"></span>Baseline</span>'
              '<span class="legend-item"><span class="swatch spent circle"></span>Spent</span>'
              '<span class="legend-item"><span class="swatch eac square"></span>EAC</span></span>')
    # A section that opens and closes, as the workload section; open at first
    return (f'<details id="budget" class="section" open><summary><h3>Budget per epic</h3>{legend}</summary>'
            f'<div class="budget-grid section-body padded">{"".join(cards)}</div></details>')


def below_chart_html(trend, budget, visuals):
    """Return the trend chart and the budget section, each when its visuals setting is on."""
    return (trend if visuals["show_trend"] else "") + (budget if visuals["show_budget"] else "")


def trend_html(snapshots, epic_color_map, holidays, compare_date=None, epic_spaces=None,
               workdays=DEFAULT_WORKDAYS):
    """Return the HTML of a milestone trend chart: the planned end of each epic at each run.

    The table below the chart compares the latest run with the run of compare_date, or with
    the oldest run if compare_date is None. Each row also stores its cells for every run. With
    epic_spaces, {epic name: Jira space name}, the table has a header row above the epics of each space.

    The x axis is the run date and the y axis the planned end date. A flat line means the
    end date did not move. Only epics in epic_color_map are drawn, in their epic color.
    """
    if len(snapshots) < 2:
        return ""
    width, height = 900, 420
    left, right, top, bottom = 90, 20, 20, 50
    plot_w, plot_h = width - left - right, height - top - bottom

    # {epic: [(run date, last planned day), ...]} and the same for the whole plan
    series = {epic: [] for epic in epic_color_map}
    whole_plan = []
    for snap in snapshots:
        run = date.fromisoformat(snap["date"])
        for epic, (_, end) in epic_spans(snap["stories"]).items():
            if epic in series:
                series[epic].append((run, last_day(end)))
        if snap["stories"]:
            whole_plan.append((run, max(last_day(s["end"]) for s in snap["stories"])))
    series = {epic: points for epic, points in series.items() if points}

    runs = [date.fromisoformat(s["date"]) for s in snapshots]
    all_ends = [d for points in series.values() for _, d in points] + [d for _, d in whole_plan]
    x_min, x_max = runs[0], runs[-1]
    y_min, y_max = min(all_ends + [x_min]), max(all_ends + [x_max])
    x_span = max((x_max - x_min).days, 1)
    y_span = max((y_max - y_min).days, 1)

    def x(d):
        return left + (d - x_min).days / x_span * plot_w

    def y(d):
        return top + plot_h - (d - y_min).days / y_span * plot_h

    parts = [f'<svg id="trend-svg" class="chart-svg" viewBox="0 0 {width} {height}" role="img" '
             f'aria-label="Planned end date of each epic at each run">']

    # Horizontal grid lines and y labels at the first day of each month
    d = date(y_min.year, y_min.month, 1)
    while d <= y_max:
        if d >= y_min:
            parts.append(f'<line class="grid" x1="{left}" x2="{left + plot_w}" y1="{y(d):.1f}" y2="{y(d):.1f}"/>')
            parts.append(f'<text class="axis" x="{left - 8}" y="{y(d) + 4:.1f}" text-anchor="end">'
                         f'{d.strftime("%Y-%m")}</text>')
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)

    # X labels at the first day of each month
    d = date(x_min.year, x_min.month, 1)
    while d <= x_max:
        if d >= x_min:
            parts.append(f'<line class="grid" x1="{x(d):.1f}" x2="{x(d):.1f}" y1="{top}" y2="{top + plot_h}"/>')
            parts.append(f'<text class="axis" x="{x(d):.1f}" y="{top + plot_h + 18}" text-anchor="middle">'
                         f'{d.strftime("%Y-%m")}</text>')
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    parts.append(f'<text class="axis" x="{left + plot_w / 2:.0f}" y="{height - 6}" text-anchor="middle">Run date</text>')

    # Diagonal where the planned end equals the run date: an epic that reaches it is done
    lo, hi = max(x_min, y_min), min(x_max, y_max)
    if lo < hi:
        parts.append(f'<line class="diagonal" x1="{x(lo):.1f}" y1="{y(lo):.1f}" x2="{x(hi):.1f}" y2="{y(hi):.1f}"/>')

    def draw(name, points, color, css_class):
        coords = " ".join(f"{x(r):.1f},{y(e):.1f}" for r, e in points)
        label = html.escape(name)
        parts.append(f'<g class="trend-series {css_class}" data-epic="{label}">')
        parts.append(f'<polyline points="{coords}" stroke="{color}"><title>{label}</title></polyline>')
        for r, e in points:
            parts.append(f'<circle cx="{x(r):.1f}" cy="{y(e):.1f}" r="4" fill="{color}">'
                         f'<title>{label}\nRun {r}: planned end {e}</title></circle>')
        parts.append('</g>')

    for epic, points in series.items():
        draw(epic, points, epic_color_map[epic], "")
    draw("Whole plan", whole_plan, "#333", "whole-plan")
    parts.append('</svg>')

    legend = "".join(
        f'<span class="legend-item trend-legend-item" data-epic="{html.escape(epic)}">'
        f'<span class="swatch" style="background:{color}"></span>{html.escape(epic)}</span>'
        for epic, color in list(epic_color_map.items()) + [("Whole plan", "#333")]
        if epic in series or epic == "Whole plan"
    )

    compare_run = date.fromisoformat(compare_date) if compare_date else runs[0]

    def table_row(name, points, css_class=""):
        last = points[-1][1]
        # The cells map each run date to [planned end then, moved since then] for this epic
        cells = {}
        for run, then in points:
            moved = working_days_between(then + timedelta(days=1), last + timedelta(days=1), holidays, workdays)
            cells[run.isoformat()] = [then.isoformat(), format_signed(moved, " working days") if moved else "no change"]
        then_cell, moved_cell = cells.get(compare_run.isoformat(), ["–", "–"])
        row_class = f' class="{css_class}"' if css_class else ""
        return (f"<tr{row_class} data-runs=\"{html.escape(json.dumps(cells))}\"><td>{html.escape(name)}</td>"
                f"<td>{then_cell}</td><td>{last}</td><td>{moved_cell}</td></tr>")

    rows = []
    current_space = None
    for name, points in series.items():
        space = (epic_spaces or {}).get(name, "")
        # An epic without a space after a space group gets its own header, so it does not look part of that group
        if epic_spaces and space != current_space and (space or current_space):
            rows.append(f'<tr class="space-row"><th colspan="4">{html.escape(space or "No space")}</th></tr>')
        current_space = space
        rows.append(table_row(name, points))
    rows.append(table_row("Whole plan", whole_plan, "whole-plan-row"))
    table = (f"<table id=\"trend-table\" class=\"table\" data-first-run=\"{runs[0]}\"><tr><th>Epic</th>"
             f"<th id=\"trend-compare-head\">Planned end {compare_run}</th>"
             "<th>Latest planned end</th><th>Moved</th></tr>" + "".join(rows) + "</table>")

    # The section opens and closes as one, with the chart and the table in it. It is closed at first.
    return f"""<details id="trend" class="section"><summary><h3>Planned end date per run</h3></summary>
<div class="section-body padded">
<p class="trend-help note">Each line is an epic. A flat line means its planned end did not move.
A rising line means it moved later. The gray diagonal shows where the planned end equals the run date.</p>
<div id="trend-legend" class="legend">{legend}</div>
{"".join(parts)}
{table}
</div></details>"""


# Icons shown before the title in the Story column, by lowercase Jira issue type
ISSUE_TYPE_ICONS = {
    "epic": "📖",
    "story": "🔖",
    "bug": "🐛",
    "task": "🔧",
    "sub-task": "🔩",
    "subtask": "🔩",
    "spike": "🔬",
    "improvement": "📈",
    "new feature": "✨",
    "feature": "✨",
    "initiative": "🎯",
    "test": "🧪",
    "incident": "🚨",
    "support request": "🛟",
    "technical debt": "🧹",
}
OTHER_ISSUE_TYPE_ICON = "📄"


def issue_type_icon(issue_type):
    """Return the icon for a Jira issue type name, or "" if the name is empty."""
    if not issue_type:
        return ""
    return ISSUE_TYPE_ICONS.get(issue_type.lower(), OTHER_ISSUE_TYPE_ICON)


def plan_history(snapshots, today):
    """Return the snapshots before today, newest first, for the plan comparison in the chart.

    Each is {"date", "stories": {key: [start, end, progress, total hours, remaining hours, status]}},
    with end the moment the work is done.
    """
    plans = []
    for snap in snapshots:
        if snap["date"] >= today.isoformat():
            continue
        plans.append({
            "date": snap["date"],
            "stories": {s["key"]: [s["start"], s["end"], s["progress"], s.get("total_hours"),
                                   s["remaining_hours"], s["status"]] for s in snap["stories"]},
        })
    plans.sort(key=lambda plan: plan["date"], reverse=True)
    return plans


def earlier_story_keys(snapshots, current_keys, today):
    """Return the keys of the stories in snapshots before today that are not in current_keys, each once."""
    keys = {}
    for snap in snapshots:
        if snap["date"] >= today.isoformat():
            continue
        for s in snap["stories"]:
            if s["key"] not in current_keys:
                keys[s["key"]] = True
    return list(keys)


def removed_stories(snapshots, current_keys, today):
    """Return the stories that are open in a snapshot before today and not in current_keys.

    Each story is given once, as in the newest snapshot that has it.
    """
    removed = {}
    for snap in sorted(snapshots, key=lambda snap: snap["date"], reverse=True):
        if snap["date"] >= today.isoformat():
            continue
        for s in snap["stories"]:
            if s["key"] not in current_keys and s["key"] not in removed and s["progress"] < 1.0:
                removed[s["key"]] = s
    return list(removed.values())


# The thin line of a space row in the timeline
SPACE_COLOR = "#8a9bb0"

EPIC_COLORS = [
    "#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f",
    "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#bab0ac",
]


MEMBER_COLORS = ["#e15759", "#4e79a7", "#59a14f", "#b07aa1", "#f28e2b", "#76b7b2", "#9c755f", "#edc948",
                 "#ff9da7", "#bab0ac"]


def member_initials(name):
    """Return the initials of a team member: "Rolf Heller" is "RH", "jeroen.de.koning" is "JK"."""
    words = [w for w in re.split(r"[\s._-]+", name) if w]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[-1][0]).upper()


def days_off_marks(team, holidays, bar_from=DEFAULT_VISUALS["days_off_bar_from"]):
    """Return the days off of each team member, for the marks in the date header of the chart.

    The result is [{name, initials, color, runs: [{first, last, days, lane}]}], one entry per member
    with days off, in the order of [team]. A run is a period of days off: its days are the working
    days of the member in it, so without weekends, holidays, days with 0 hours and days outside the
    team. Two days off are in one run when the member has no working day between them. A run of
    bar_from days or more is shown as one bar, in its lane; a shorter run has lane None.
    """
    holidays = set(holidays)

    def works(d, avail):
        return d not in holidays and is_in_team(d, avail) and avail.get(DAY_KEYS[d.weekday()], 0) > 0

    members = []
    for i, (name, avail) in enumerate(team.items()):
        days = sorted(d for d in avail.get("own_days_off", ()) if works(d, avail))
        runs = []
        for d in days:
            if runs:
                last = runs[-1]["days"][-1]
                between = (last + timedelta(days=n) for n in range(1, (d - last).days))
                if not any(works(b, avail) for b in between):
                    runs[-1]["days"].append(d)
                    continue
            runs.append({"days": [d]})
        if runs:
            members.append({"name": name, "initials": member_initials(name),
                            "color": MEMBER_COLORS[i % len(MEMBER_COLORS)], "runs": runs})
    # The bars of long runs that overlap go in lanes above each other
    lane_ends = []
    long_runs = sorted((r for m in members for r in m["runs"] if len(r["days"]) >= bar_from),
                       key=lambda r: r["days"][0])
    for run in long_runs:
        lane = next((n for n, end in enumerate(lane_ends) if end < run["days"][0]), len(lane_ends))
        if lane == len(lane_ends):
            lane_ends.append(None)
        lane_ends[lane] = run["days"][-1]
        run["lane"] = lane
    for m in members:
        m["runs"] = [{"first": r["days"][0].isoformat(), "last": r["days"][-1].isoformat(),
                      "days": [d.isoformat() for d in r["days"]], "lane": r.get("lane")} for r in m["runs"]]
    return members


def workload_days(scheduled, team, workdays, now, until=None):
    """Return the hours of each team member per day, for the workload rows of the chart.

    The result is {name: {"YYYY-MM-DD": [normal, work, off]}}, in the order of [team], with the hours
    rounded to 2 decimals. normal is the member's hours on that weekday while in the team,
    off is normal on a day off or holiday, and work is the planned remaining work of their open stories,
    so AUTO-assigned stories count too. The range runs from now to the date until, or without it to the
    last day of the last open story of the plan. workdays is not used: as in the planner, the member's
    hours decide the days they work. A day before now on the first day does not count, and days without
    normal hours are left out, as is a member without any. Without until and without open work of the
    team, the result is {}.
    """
    open_stories = [s for s in scheduled if s.get("progress", 0) < 1]
    if until is None and not any(s["assignee"] in team for s in open_stories):
        return {}
    first = now.date()
    # Up to the end of the plan, also of work outside [team], as team members are free while it runs
    last = until if until is not None else max(last_day(s["end"]) for s in open_stories)
    one_day = timedelta(days=1)

    def overlap(day, start, end):
        """Return the part of day that lies in [start, end), as a fraction of the day."""
        lo, hi = max(start, day_start(day)), min(end, day_start(day + one_day))
        return max(0.0, (hi - lo) / one_day)

    result = {}
    for name, avail in team.items():
        days = {}
        d = first
        while d <= last:
            # The member's own hours decide on which days they work, as in the planner, also outside workdays
            normal = avail.get(DAY_KEYS[d.weekday()], 0) if is_in_team(d, avail) else 0
            normal *= overlap(d, now, day_start(last + one_day))
            if normal > 0:
                off = normal if d in avail.get("days_off", ()) else 0
                days[d.isoformat()] = [normal, 0.0, off]
            d += one_day
        for s in open_stories:
            if s["assignee"] != name:
                continue
            start, end = parse_moment(s["start"]), parse_moment(s["end"])
            # The done part of a started story is drawn before its remaining work; only the remaining work counts
            start = max(end - (end - start) * (1 - s.get("progress", 0)), now)
            d = start.date()
            while day_start(d) < end:
                if d.isoformat() in days:
                    days[d.isoformat()][1] += hours_on(d, avail) * overlap(d, start, end)
                d += one_day
        if days:
            result[name] = {key: [round(v, 2) for v in values] for key, values in days.items()}
    return result


WORKLOAD_MIN_GAP = timedelta(minutes=15)  # the shortest available time that the workload bars show


def workload_segments(scheduled, team, now, until=None):
    """Return the workload of each team member as pieces of a bar along the timeline.

    The result is {name: [[start, end, kind, hours]]}, in the order of [team], with start and end as
    YYYY-MM-DD [HH:MM] and kind "work", "off" or "available". A piece of time off also has the number of
    working days of the member in it, as [start, end, "off", hours, days]. Like the planner, a member's hours of a day
    are spread over the whole day, so a story that ends at noon has work up to noon and the rest of
    the day is available. The range runs from now to the end of the plan or to the date until, whichever
    is later. Days off, holidays and days without hours, such as weekends, are time off; days outside the
    team have no piece. Without until and without open work of the team, the result is {}.
    """
    open_stories = [s for s in scheduled if s.get("progress", 0) < 1]
    if until is None and not any(s["assignee"] in team for s in open_stories):
        return {}
    last = max([last_day(s["end"]) for s in open_stories] + ([until] if until is not None else []))
    one_day = timedelta(days=1)

    result = {}
    for name, avail in team.items():
        # The remaining work of the member's open stories, as in workload_days
        work = []
        for s in open_stories:
            if s["assignee"] == name:
                start, end = parse_moment(s["start"]), parse_moment(s["end"])
                work.append((max(end - (end - start) * (1 - s.get("progress", 0)), now), end))
        work.sort()
        pieces = []
        d = now.date()
        while d <= last:
            lo, hi = max(day_start(d), now), day_start(d + one_day)
            if is_in_team(d, avail) and lo < hi:
                normal = avail.get(DAY_KEYS[d.weekday()], 0)
                if not normal or d in avail.get("days_off", ()):
                    pieces.append([lo, hi, "off", normal * ((hi - lo) / one_day), 1 if normal else 0])
                else:
                    cursor = lo
                    for work_start, work_end in work:
                        a, b = max(work_start, cursor), min(work_end, hi)
                        if a >= b:
                            continue
                        if cursor < a:
                            pieces.append([cursor, a, "available", normal * ((a - cursor) / one_day), 0])
                        pieces.append([a, b, "work", normal * ((b - a) / one_day), 0])
                        cursor = b
                    if cursor < hi:
                        pieces.append([cursor, hi, "available", normal * ((hi - cursor) / one_day), 0])
            d += one_day
        # Available time shorter than WORKLOAD_MIN_GAP comes from moments rounded to the minute, such as a
        # story that ends at 13:20 and the next that starts at 13:21, so it is part of the piece next to it
        kept = []
        for i, piece in enumerate(pieces):
            short = piece[2] == "available" and piece[1] - piece[0] < WORKLOAD_MIN_GAP
            if short and kept and kept[-1][1] == piece[0]:
                kept[-1][1] = piece[1]
            elif short and i + 1 < len(pieces) and pieces[i + 1][0] == piece[1]:
                pieces[i + 1][0] = piece[0]
            else:
                kept.append(piece)
        merged = []
        for start, end, kind, hours, days in kept:
            if merged and merged[-1][2] == kind and merged[-1][1] == start:
                merged[-1][1] = end
                merged[-1][3] += hours
                merged[-1][4] += days
            else:
                merged.append([start, end, kind, hours, days])
        if merged:
            result[name] = [[format_moment(start), format_moment(end), kind, round(hours, 2)]
                            + ([days] if kind == "off" else []) for start, end, kind, hours, days in merged]
    return result


def workload_html(workload, team, until=None, capacity_table=False):
    """Return the HTML of the "Workload per team member" section, or "" without workload.

    workload is the workload_days result. The section is closed at first. Each member has a row with a
    color mark, the name and the free hours in the range of workload, which ends on the date until when it
    is set; the script of the chart draws the bars of the rows on its timeline. With capacity_table, a
    table under the bars has a row per member and a total row, which the script fills with available hours.
    """
    if not workload:
        return ""
    names = list(team)
    rows = []
    capacity_rows = []
    until_text = f" until {until.day} {until:%b %Y}" if until is not None else ""
    for n, (name, days) in enumerate(workload.items()):
        index = names.index(name) if name in names else n
        color = MEMBER_COLORS[index % len(MEMBER_COLORS)]
        free = sum(max(0, normal - work - off) for normal, work, off in days.values())
        rows.append(f'<div class="row-label" data-member="{html.escape(name)}">'
                    f'<span class="workload-dot" style="background:{color}"></span>'
                    f'<span>{html.escape(name)}</span>'
                    f'<span class="note">{free:.0f} h available{until_text}</span></div>')
        capacity_rows.append(f'<div class="row-label" data-member="{html.escape(name)}">'
                             f'<span class="workload-dot" style="background:{color}"></span>'
                             f'<span>{html.escape(name)}</span></div>')
    capacity = ""
    if capacity_table:
        capacity = (f'<div id="capacity-body" class="section-rows"><div id="capacity-names" class="row-labels">'
                    f'<div class="row-label capacity-header">Available hours</div>{"".join(capacity_rows)}'
                    f'<div class="row-label capacity-total">Total</div></div>'
                    f'<div id="capacity-timeline" class="row-timeline">'
                    f'<div id="capacity-canvas" class="row-canvas"></div></div></div>')
    legend = ''.join(f'<span class="legend-item"><span class="workload-swatch workload-{kind}"></span>{label}</span>'
                     for kind, label in (("work", "work"), ("off", "time off"), ("free", "available")))
    return (f'<details id="workload" class="section"><summary><h3>Workload per team member</h3>'
            f'<span class="legend">{legend}</span></summary>'
            f'<div id="workload-body" class="section-body section-rows">'
            f'<div id="workload-names" class="row-labels">{"".join(rows)}</div>'
            f'<div id="workload-timeline" class="row-timeline"><div id="workload-canvas" class="row-canvas"></div></div>'
            f'</div>{capacity}</details>')


# This is the shared part of the style sheet of the Gantt chart and the HTML export. documentation/page-styles.md
# describes its variables and classes.
PAGE_CSS = """  /* The pages have the look of the Gantt chart: the font, sizes and colors come from the variables of the chart's
     style sheet, or from the same values on a page without the chart. A new part of a page uses the variables and
     classes below, not sizes or colors of its own.

     Variables: --text-size, --small-size (notes, legends), --heading-size, --badge-size (badges);
       --regular-weight, --bold-weight; --text-color, --muted-color (grey text), --done-color (done rows);
       --border-color, --row-border (the line under a row), --panel-background (title bars),
       --hover-background, --accent (active buttons and focus), --today-color, --radius.
     Classes:
       .button, .button.active, .button.pill (the name buttons),
       .link-button: buttons. .input: a text, date or select field.
       .badge with .badge-blue, .badge-grey, .badge-green or .badge-orange: a small label on a row.
       .note: a grey line of small text, such as a help text or the hours next to a name.
       .section, a <details> with <summary><h3>: a part under the chart that opens and closes;
         .section-body is its content, .padded adds space around it.
       .section-rows with .row-labels, .row-label, .row-timeline and .row-canvas: rows on the timeline
         of the chart, with their names in a column as wide as the grid.
       .legend with .legend-item: the legend in the title of a section or above a chart.
       .chart-svg: an SVG chart, drawn at its own size; its .axis text looks like the date header of the chart.
       .table: a table with the header and the row lines of the grid of the chart. */
  :root {
    --text-size: var(--dhx-gantt-font-size, 14px);
    --small-size: var(--dhx-gantt-caption-font-size, 12px);
    --heading-size: var(--dhx-gantt-heading-font-size, 16px);
    --badge-size: 10px;
    --regular-weight: var(--dhx-gantt-regular-font-weight, 400);
    --bold-weight: var(--dhx-gantt-heading-font-weight, 600);
    --text-color: var(--dhx-gantt-container-color, #23272A);
    --muted-color: var(--dhx-gantt-base-colors-text-light, #555D63);
    --done-color: #999;
    --border-color: var(--dhx-gantt-base-colors-border, #DFE0E1);
    --row-border: var(--dhx-gantt-task-row-border, 1px solid #DFE0E1);
    --panel-background: #f8f8f8;
    --hover-background: #e8e8e8;
    --accent: #4e79a7;
    --today-color: #e33;
    --radius: var(--dhx-gantt-border-radius, 4px);
  }
  body { font-family: var(--dhx-gantt-font-family, Inter, Helvetica, Arial, sans-serif); font-size: var(--text-size); color: var(--text-color); margin: 20px; }
  h2, h3 { font-weight: var(--bold-weight); }
  h3 { font-size: var(--heading-size); }
  button, input, select { font-family: inherit; color: inherit; }
  .note { font-size: var(--small-size); font-weight: var(--regular-weight); color: var(--muted-color); }

  /* Buttons and fields */
  .button { padding: 5px 14px; border: 1px solid var(--border-color); border-radius: var(--radius);
    background: #fff; cursor: pointer; font-size: var(--text-size); white-space: nowrap; }
  .button:hover { background: var(--hover-background); }
  .button.active { background: var(--accent); color: #fff; border-color: var(--accent); }
  .button:disabled { cursor: wait; color: var(--done-color); background: var(--panel-background); }
  .button.pill { padding: 3px 10px; border-radius: 12px; font-size: var(--small-size); }
  .link-button { border: none; background: none; color: var(--accent); cursor: pointer; font-size: var(--small-size);
    text-decoration: underline; }
  .input { padding: 4px 8px; border: 1px solid var(--border-color); border-radius: var(--radius); background: #fff;
    font-size: var(--text-size); }
  .input:focus { outline: none; border-color: var(--accent); }

  /* Badges: a small label after the title of a row, in a light and a dark shade of one color */
  .badge { display: inline-block; margin-left: 3px; padding: 0 5px; border: 1px solid; border-radius: 7px;
    font-size: var(--badge-size); font-weight: var(--bold-weight); line-height: 12px; vertical-align: 1px; cursor: help; }
  .badge-blue { border-color: #c9d7e8; background: #eaf0f7; color: #3d6491; }
  .badge-grey { border-color: #d6d6d6; background: #f2f2f2; color: #555; }
  .badge-green { border-color: #b9dcc4; background: #ebf6ee; color: #2f6b42; }
  .badge-orange { border-color: #f0c08a; background: #fdf1e3; color: #9a5a12; }
  .auto-badge, .field-badge { letter-spacing: 0.3px; text-transform: uppercase; }
  /* A [[badges]] badge on an epic row has the color of its setting */
  .field-badge { margin: 0 4px 0 0; border-color: color-mix(in srgb, var(--badge-color) 55%, #fff);
    background: color-mix(in srgb, var(--badge-color) 15%, #fff); color: color-mix(in srgb, var(--badge-color) 65%, #000); }
  /* Story points in the Points column: a badge as tall as a line, with the number in the middle */
  .points-badge { min-width: 14px; margin: 0; padding: 0 6px; border-radius: 8px; line-height: 16px;
    text-align: center; vertical-align: middle; cursor: default; }

  /* Sections under the chart, such as the workload, the budget and the trend, open and close */
  .section { margin-top: 12px; border: 1px solid var(--border-color); border-radius: 6px; background: #fff; overflow: hidden; }
  .section[hidden] { display: none; }
  .section > summary { display: flex; align-items: center; gap: 4px; padding: 6px 12px; cursor: pointer;
    background: var(--panel-background); border-radius: 6px; }
  .section[open] > summary { border-radius: 6px 6px 0 0; }
  .section > summary h3 { display: inline; margin: 0; }
  .section > summary::-webkit-details-marker { display: none; }
  /* The flex layout hides the marker of the summary, so it gets its own arrow */
  .section > summary::before { content: "\\25B8"; width: 14px; color: var(--muted-color); }
  .section[open] > summary::before { content: "\\25BE"; }
  .section-body { border-top: 1px solid var(--border-color); }
  .section-body.padded { padding: 10px 12px; }
  .legend { margin-left: 10px; font-size: var(--small-size); }
  .section:not([open]) > summary .legend { display: none; }  /* a legend in the title shows only while the section is open */
  .legend-item { display: inline-flex; align-items: center; margin-right: 16px; }
  /* Rows on the timeline of the chart: the names column is as wide as the grid, the timeline as the chart's */
  .section-rows { display: flex; }
  /* The line under the last row falls on the border of the section, which hides it, so the two do not make a double line */
  .section-rows:last-child { margin-bottom: -1px; }
  .row-labels { flex: none; box-sizing: border-box; border-right: 1px solid var(--border-color); }
  .row-label { height: 32px; line-height: 32px; padding-left: 12px; white-space: nowrap; overflow: hidden;
    border-bottom: var(--row-border); box-sizing: border-box; }
  .row-label[hidden] { display: none; }
  .row-label .note { margin-left: 6px; }
  .row-timeline { flex: 1 1 auto; min-width: 0; overflow: hidden; position: relative; }  /* up to the border of the section */
  .row-canvas { position: relative; }

  /* Tables have the header and the row lines of the grid of the chart */
  .table { border-collapse: collapse; background: #fff; }
  .table th, .table td { height: 32px; padding: 0 10px; border-bottom: var(--row-border); text-align: left; }
  .table tr:first-child th { color: var(--muted-color); font-weight: var(--regular-weight); }
  .table a { color: var(--accent); text-decoration: none; }
  .table a:hover { text-decoration: underline; }

  /* Printing keeps the colors of the bars and rows */
  @media print {
    * { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
    html, body { background: #fff; }
  }"""


def write_gantt_html(scheduled_stories, status_map, dependencies=None, holidays=(), status_colors=None,
                     compare_date=None, snapshots=(), removed=(), icon_images=None, epic_icon_url="",
                     epics_info=None, roadmap_epics=(), epic_order=(), visuals=None, group_by_space=False,
                     keep_story_order=False, team=None, workdays=DEFAULT_WORKDAYS, now=None, show_age=True,
                     columns=None, budget=(), budget_statuses=("in development",), workload=None,
                     workload_segments=None, workload_until=None, end_markers=None):
    """Write a self-contained HTML file with a DHTMLX Gantt chart.

    With snapshots from before today, the page can compare the plan with any of them: its list picks
    one, compare_date (a snapshot date) at first. removed (from removed_stories) are the stories that
    are open in an earlier snapshot and no longer in the plan.
    With two or more snapshots, a trend chart of the planned end dates is added below it.
    icon_images is {icon address: data URI} for the issue type icons from Jira. A type
    without an image there is shown with an emoji.
    epics_info is {epic key: {key, name, start, due}} from fetch_epics. roadmap_epics lists
    epics without stories; each is shown as a striped bar from its start to its due date.
    epic_order is the list of epic keys in the order of the epic rows. Epics that are not in it
    come after them.
    With group_by_space, the epics are put under a header row per Jira space, when they are in more
    than one space. epic_order must then list the epics of a space together.
    With keep_story_order, the stories of an epic keep the order of scheduled_stories, such as the
    Jira rank, instead of being sorted by start date. Done stories still come first.
    visuals is the [visuals] of the configuration, from parse_visuals.
    team is the [team] of the configuration. The days off of its members are marked in the date header.
    The today marker is at now, the current time by default.
    With show_age, open stories show the days since they were created in a badge.
    columns is the [columns] of the configuration, from parse_columns.
    budget is the list of budget_series, one per charted epic.
    workload is the workload_days result. With it, a "Workload per team member" section under the chart,
    closed at first, shows a row per member with their available hours. workload_segments, the
    workload_segments result, gives the bar of each row: work, time off and available time on the timeline.
    workload_until is the last day of workload, which the available hours of each row mention. With
    show_capacity_table in visuals, a table under the rows has the available hours per column of the timeline.
    end_markers is {epic or story key: marker type}, the mark at the end of its bar. A group without one
    gets group_end_marker of visuals.
    """
    end_markers = end_markers or {}
    group_end_marker = (visuals or DEFAULT_VISUALS)["group_end_marker"]
    # Assign colors to epics
    epics_seen = []
    for s in scheduled_stories:
        if s["epic"] not in epics_seen:
            epics_seen.append(s["epic"])
    # Sort: epic order, done stories first, then by start date or in the given order
    given_position = {id(s): i for i, s in enumerate(scheduled_stories)}

    def story_sort_key(s):
        epic_order = epics_seen.index(s["epic"])
        done = 0 if s.get("progress", status_map.get(s["status"].lower(), 0)) >= 1.0 else 1
        if keep_story_order:
            return (epic_order, done, given_position[id(s)])
        return (epic_order, done, s["start"], s["key"])

    sorted_stories = sorted(scheduled_stories, key=story_sort_key)

    # Collect unknown statuses to warn once per status
    unknown_statuses = set()

    # Build DHTMLX tasks array — create epic parent tasks, then story children
    tasks = []
    epic_task_ids = {}
    task_id = 0
    path = critical_path(scheduled_stories)
    scheduled_by_key = {s["key"]: s for s in scheduled_stories}

    # Build epic_name -> epic_key mapping from stories
    epic_name_to_key = {}
    for s in sorted_stories:
        if s["epic"] not in epic_name_to_key and s.get("epic_key"):
            epic_name_to_key[s["epic"]] = s["epic_key"]

    # Order of the epic rows: the epics of epic_order in its order, then the others
    epics_info = epics_info or {}
    roadmap_by_key = {r["key"]: r for r in roadmap_epics}
    key_to_name = {key: name for name, key in epic_name_to_key.items()}
    epic_rows = []
    for key in epic_order:
        if key in key_to_name and ("stories", key_to_name[key]) not in epic_rows:
            epic_rows.append(("stories", key_to_name[key]))
        elif key in roadmap_by_key:
            epic_rows.append(("roadmap", roadmap_by_key[key]))
    epic_rows += [("stories", name) for name in epics_seen if ("stories", name) not in epic_rows]
    # The stories without an epic come first
    if ("stories", NO_EPIC) in epic_rows:
        epic_rows.remove(("stories", NO_EPIC))
        epic_rows.insert(0, ("stories", NO_EPIC))
    row_names = [row if kind == "stories" else row["name"] for kind, row in epic_rows]
    epic_color_map = {name: EPIC_COLORS[i % len(EPIC_COLORS)] for i, name in enumerate(row_names)}

    # The [[badges]] of a row: pills before its name, so a long name does not push them out of
    # the Story column, and stripes on the left of the row, side by side when several badges have one.
    # Each combination of stripe colors has one CSS class.
    stripe_classes = {}

    def badge_fields(badges):
        pills = "".join(
            f"<span class='badge field-badge' style='--badge-color: {b['color']}' "
            f"title='{html.escape(b['title'])}'>{html.escape(b['text'])}</span>"
            for b in badges)
        stripes = tuple(dict.fromkeys(b["color"] for b in badges if b["stripe"]))
        if stripes and stripes not in stripe_classes:
            stripe_classes[stripes] = f"badge-stripe-{len(stripe_classes)}"
        # The search box also finds an epic by the label and values of its badges, also by the part
        # a badge cuts off. Not by the field name in the tooltip: a word such as "feature" in it
        # would match every epic with that badge.
        search_text = " ".join(b["search"] for b in badges)
        return {"badges_html": pills, "badges_text": search_text, "stripe_class": stripe_classes.get(stripes, "")}

    # A header row per Jira space above its epics, when the epics are in more than one space
    def row_space(kind, row):
        key = row["key"] if kind == "roadmap" else epic_name_to_key.get(row, "")
        return epics_info.get(key, {})

    spaces = {row_space(kind, row).get("space", "") for kind, row in epic_rows if row != NO_EPIC} - {""}
    use_spaces = group_by_space and len(spaces) > 1
    # {epic row name: space name} for the table of the trend chart
    epic_spaces = {(row if kind == "stories" else row["name"]): row_space(kind, row).get("space", "")
                   for kind, row in epic_rows if row != NO_EPIC} if use_spaces else None
    space_task_ids = {}  # {space name: task id}
    epic_parents = {}    # {epic task id: space task id}

    # Create a parent task per epic
    for kind, row in epic_rows:
        space_info = row_space(kind, row) if use_spaces and row != NO_EPIC else {}
        space = space_info.get("space", "")
        if space and space not in space_task_ids:
            task_id += 1
            space_task_ids[space] = task_id
            tasks.append({
                "id": task_id,
                "text": space,
                "effort": "",
                "status": "",
                "color": SPACE_COLOR,
                "type": "project",
                "is_space": True,
                "open": True,
                "icon_url": space_info.get("space_avatar", ""),
                "progress": 0,
            })
        task_id += 1
        if space:
            epic_parents[task_id] = space_task_ids[space]
        if kind == "roadmap":
            # An epic without stories is shown as a striped bar from its start date to its due date in Jira
            first, last = row["start"] or row["due"], row["due"] or row["start"]
            tasks.append({
                "id": task_id,
                "text": row["name"],
                "start_date": first,
                "end_date": (date.fromisoformat(last) + timedelta(days=1)).isoformat(),
                "effort": "",
                "status": "",
                "color": epic_color_map[row["name"]],
                "icon": ISSUE_TYPE_ICONS["epic"],
                "icon_url": epic_icon_url,
                "story_key": row["key"],
                "progress": 0,
                "roadmap": True,
                "is_epic": True,
                "end_marker": end_markers.get(row["key"], "none"),
                "due_date": row["due"],
                **({"parent": epic_parents[task_id]} if task_id in epic_parents else {}),
                **badge_fields(epics_info.get(row["key"], {}).get("badges", [])),
            })
            continue
        epic_name = row
        epic_task_ids[epic_name] = task_id
        # Compute epic date span, total effort, and progress from its stories
        epic_stories = [s for s in sorted_stories if s["epic"] == epic_name]
        epic_start = min(s["start"] for s in epic_stories)
        epic_end = max(s["end"] for s in epic_stories)
        epic_effort = sum(s.get("effort", 0) for s in epic_stories)
        effort_str = f"{epic_effort:.0f}h" if epic_effort == int(epic_effort) else f"{epic_effort:.1f}h"
        # The total is partly a guess when an open story in the epic has no estimate
        epic_unestimated = any(not st.get("estimated", True)
                               and st.get("progress", status_map.get(st["status"].lower(), 0)) < 1.0
                               for st in epic_stories)
        if epic_unestimated:
            effort_str += "?"

        # Weighted average progress (by total_hours so done stories count fully)
        total_weight = 0
        weighted_progress = 0
        for s in epic_stories:
            progress = s.get("progress", status_map.get(s["status"].lower(), 0))
            # External work weighs by its processing time, as it takes no hours of the team
            weight = s["processing_days"] * HOURS_PER_DAY if s.get("external") else s.get("total_hours", 1)
            weighted_progress += progress * weight
            total_weight += weight
        epic_progress = weighted_progress / total_weight if total_weight > 0 else 0

        epic_points = sum(s.get("points") or 0 for s in epic_stories)
        epic_hours_estimate = sum(s.get("hours_estimate") or 0 for s in epic_stories)
        epic_info = epics_info.get(epic_name_to_key.get(epic_name, ""), {})
        # A group is an entry of [epics] that is not an epic, such as a spike; its row has the icon of its issue type
        is_group = bool(epic_info.get("group"))
        epic_key = epic_name_to_key.get(epic_name, "")

        tasks.append({
            "id": task_id,
            "text": epic_name,
            "start_date": epic_start,
            "end_date": epic_end,
            "points": format_points(epic_points) if epic_points else "",
            "hours_estimate": format_hours(epic_hours_estimate) if epic_hours_estimate else "",
            "hours_estimate_value": epic_hours_estimate,
            "effort": effort_str,
            "status": "",
            "color": epic_color_map[epic_name],
            "type": "project",
            "is_epic": True,
            # The stories without an epic are a group, not one piece of work, so the row gets no bar
            "no_bar": epic_name == NO_EPIC,
            "open": True,
            "icon": (issue_type_icon(epic_info.get("issue_type", "")) or ISSUE_TYPE_ICONS["epic"]) if is_group
                    else ISSUE_TYPE_ICONS["epic"],
            "unestimated": epic_unestimated,
            "icon_url": (epic_info.get("issue_type_icon_url") or epic_icon_url) if is_group else epic_icon_url,
            "is_group": is_group,
            # A group without its own end_marker gets group_end_marker, on the day all its work is done
            "end_marker": end_markers.get(epic_key, group_end_marker if is_group else "none"),
            "story_key": epic_name_to_key.get(epic_name, ""),
            "due_date": epics_info.get(epic_name_to_key.get(epic_name, ""), {}).get("due", ""),
            "jira_start_date": epics_info.get(epic_name_to_key.get(epic_name, ""), {}).get("start", ""),
            "progress": epic_progress,
            **({"parent": epic_parents[task_id]} if task_id in epic_parents else {}),
            "hours": epic_effort,
            "points_value": epic_points,
            **badge_fields(epics_info.get(epic_name_to_key.get(epic_name, ""), {}).get("badges", [])),
        })

    # A space row spans the bars of its epics and adds up their hours and points
    for space_id in space_task_ids.values():
        space_task = next(t for t in tasks if t["id"] == space_id)
        epics = [t for t in tasks if t.get("parent") == space_id]
        space_task["start_date"] = min(t["start_date"] for t in epics)
        space_task["end_date"] = max(t["end_date"] for t in epics)
        hours = sum(t.get("hours", 0) for t in epics)
        points = sum(t.get("points_value", 0) for t in epics)
        hours_estimate = sum(t.get("hours_estimate_value", 0) for t in epics)
        unestimated = any(t.get("unestimated") for t in epics)
        space_task["effort"] = (f"{hours:.0f}h" if hours == int(hours) else f"{hours:.1f}h") + ("?" if unestimated else "")
        space_task["points"] = format_points(points) if points else ""
        space_task["hours_estimate"] = format_hours(hours_estimate) if hours_estimate else ""
        space_task["unestimated"] = unestimated

    # Create story tasks as children of their epic
    story_key_to_task_id = {}
    for s in sorted_stories:
        task_id += 1
        story_key_to_task_id[s["key"]] = task_id
        status = s["status"].lower()
        if status not in status_map and status:
            unknown_statuses.add(s["status"])
        progress = s.get("progress", status_map.get(status, 0))

        effort = s.get("effort", 0)
        effort_str = f"{effort:.0f}h" if effort == int(effort) else f"{effort:.1f}h"
        unestimated = not s.get("estimated", True) and progress < 1.0
        if s.get("external"):
            # External work shows the weekdays left of its processing time
            remaining = s.get("remaining_days", 0)
            effort_str = f"{remaining:.0f}d" if remaining == int(remaining) else f"{remaining:.1f}d"
        if unestimated:
            # The hours come from default_hours, because the story has no estimate in Jira
            effort_str += "?"

        tasks.append({
            "id": task_id,
            "text": f"{s['key']}: {s['title']}",
            "assignee": s["assignee"],
            "auto_assigned": s.get("auto_assigned", False),
            "is_story": True,
            "critical": s["key"] in path,
            "critical_reasons": critical_texts(s, scheduled_by_key) if s["key"] in path else [],
            "start_date": s["start"],
            "end_date": s["end"],
            "progress": progress,
            "points": format_points(s.get("points")),
            "points_value": s.get("points") or 0,
            "hours_estimate": format_hours(s["hours_estimate"]) if s.get("hours_estimate") is not None else "",
            "hours": effort,
            "sprint": sprint_number(s.get("sprint", "")),
            "sprint_name": s.get("sprint", ""),
            "effort": effort_str,
            "status": s["status"],
            "color": epic_color_map[s["epic"]],
            "parent": epic_task_ids[s["epic"]],
            "story_key": s["key"],
            "end_marker": end_markers.get(s["key"], "none"),
            **badge_fields(s.get("badges", [])),
            "due_date": s.get("due", ""),
            "jira_start_date": s.get("start_date", ""),
            "created": s.get("created", ""),
            # Days since the story was created, only for open stories: a done story stops ageing
            "age_days": story_age_days(s.get("created", "")) if progress < 1.0 and show_age else None,
            "implementation_date": s.get("implementation_date", ""),
            "implementation_status": s.get("implementation_status", ""),
            # Working days in the implementation status or a later one, only for open stories
            "implementation_days": (implementation_work_days(s.get("implementation_stretches", []), holidays,
                                                             workdays)
                                    if progress < 1.0 else None),
            # True when the story went back to an earlier status in between, so those days don't count
            "implementation_parked": len(s.get("implementation_stretches", [])) > 1,
            # The estimate in working days of 8 hours, to compare with the days in implementation
            "estimate_days": round(s.get("total_hours", 0) / HOURS_PER_DAY, 1),
            "time_spent": s.get("time_spent"),
            "icon": issue_type_icon(s.get("issue_type", "")),
            "icon_url": s.get("issue_type_icon_url", ""),
            "unestimated": unestimated,
            # The estimate including the done part, to compare with an earlier plan
            "total_hours": s.get("total_hours", 0),
            # External work: weekdays of processing time, no hours of the team
            "external": s.get("external", False),
            "processing_days": s.get("processing_days"),
        })

    # Stories that are open in an earlier plan and no longer in this one, in one group at the end. The page
    # shows those of the compared plan, with their dates and status in that plan.
    if removed:
        task_id += 1
        group_id = task_id
        tasks.append({
            "id": group_id,
            "text": "No longer in the plan",
            "start_date": min(r["start"] for r in removed),
            "end_date": max(r["end"] for r in removed),
            "effort": format_hours(sum(r["remaining_hours"] for r in removed)),
            "status": "",
            "color": "#bbb",
            # Not a "project": that takes its dates from all its stories, also those the page hides
            "type": "task",
            "open": True,
            "progress": 0,
            "removed": True,
        })
        for r in removed:
            task_id += 1
            tasks.append({
                "id": task_id,
                "text": f"{r['key']}: {r['title']} ({r['epic']})",
                "icon": issue_type_icon(r.get("issue_type", "")),
                "icon_url": r.get("issue_type_icon_url", ""),
                "start_date": r["start"],
                "end_date": r["end"],
                "progress": 0,
                "effort": format_hours(r["remaining_hours"]),
                "status": r["status"],
                "color": "#bbb",
                "parent": group_id,
                "story_key": r["key"],
                "removed": True,
            })

    # Build dependency links
    links = []
    if dependencies:
        link_id = 0
        for story_key, dep_keys in dependencies.items():
            if story_key not in story_key_to_task_id:
                continue
            target_id = story_key_to_task_id[story_key]
            for dep_key in dep_keys:
                if dep_key not in story_key_to_task_id:
                    continue
                link_id += 1
                links.append({
                    "id": link_id,
                    "source": story_key_to_task_id[dep_key],
                    "target": target_id,
                    "type": "0",  # finish-to-start
                })

    for name in sorted(unknown_statuses):
        print(f"Warning: status '{name}' not in [statuses], using 0% progress", file=sys.stderr)

    # The workload section under the chart: a row per team member, on the timeline of the chart
    workload = workload or {}
    workload_json = json.dumps(workload_segments or {}, separators=(",", ":"))
    capacity_table = (visuals or DEFAULT_VISUALS).get("show_capacity_table", False)
    workload_section = workload_html(workload, team or {}, workload_until, capacity_table)
    # {member: {"YYYY-MM-DD": available hours}}, for the capacity table
    capacity = {name: {day: round(max(0, normal - work - off), 2) for day, (normal, work, off) in days.items()}
                for name, days in workload.items()} if capacity_table else {}
    capacity_json = json.dumps(capacity, separators=(",", ":"))
    workload_end = json.dumps((workload_until + timedelta(days=1)).isoformat()
                              if workload and workload_until is not None else None)

    # The chart reads every bar date with a time, also those of plans from before bars had times
    for task in tasks:
        for field in ("start_date", "end_date"):
            if task.get(field):
                task[field] = parse_moment(task[field]).strftime("%Y-%m-%d %H:%M")
    tasks_json = json.dumps(tasks, indent=2)
    links_json = json.dumps(links, indent=2)
    holidays_json = json.dumps(sorted(d.isoformat() for d in holidays))
    header_visuals = visuals or DEFAULT_VISUALS
    days_off = (days_off_marks(team or {}, holidays, header_visuals["days_off_bar_from"])
                if header_visuals["enable_vacation_banners"] else [])
    days_off_json = json.dumps(days_off, separators=(",", ":"))
    holiday_icon_json = json.dumps(header_visuals["holiday_icon"])
    due_marker_json = json.dumps(header_visuals["due_marker"])
    moved_rounding_json = json.dumps(header_visuals["moved_rounding"])
    # The titles are HTML in the header of the table
    columns = columns or DEFAULT_COLUMNS
    column_titles_json = json.dumps({name: html.escape(title) for name, title in columns["titles"].items()})
    settings_key_json = json.dumps(f"jira-smurf:{JIRA_PROJECT}" if JIRA_PROJECT else "")
    column_order_json = json.dumps(columns["gantt"])
    # The workdays as numbers of JavaScript's Date.getDay(), where Sunday is 0
    workdays_json = json.dumps([(DAY_KEYS.index(day) + 1) % 7 for day in workdays])
    icon_images_json = json.dumps(icon_images or {})
    plans_json = json.dumps(plan_history(snapshots, date.today()), separators=(",", ":"))
    now_json = json.dumps(format_moment(now or datetime.now()))
    compare_date_json = json.dumps(compare_date)
    trend = trend_html(list(snapshots), epic_color_map, set(holidays), compare_date, epic_spaces, workdays)
    below_chart = below_chart_html(trend, budget_html(budget, budget_statuses), visuals or DEFAULT_VISUALS)

    # The outline of a story or epic that ends after its due date, blinking or not
    visuals = visuals or DEFAULT_VISUALS
    past_due = visuals["past_due_color"]
    behind = visuals["behind_baseline_color"]
    search = visuals["search_color"]
    # The parts of the bars in the workload section; time off is grey by default, as the weekends
    work_color, off_color = visuals["workload_work_color"], visuals["workload_off_color"]
    available_color = visuals["workload_available_color"]
    critical_color = visuals["critical_path_color"]
    # A hidden date filter stays in the page, because the script of the chart reads its inputs
    date_filter_hidden = "" if visuals["show_date_filter"] else " hidden"
    behind_css = (f"  .gantt_task_line.change-late {{ box-shadow: 0 0 0 2px {behind}, "
                  f"0 0 6px 3px color-mix(in srgb, {behind} 60%, transparent); }}")
    if visuals["behind_baseline_blink"]:
        behind_css = f"""  .gantt_task_line.change-late {{ box-shadow: 0 0 0 2px {behind}; animation: change-late-glow 0.5s ease-in-out infinite; }}
  @keyframes change-late-glow {{
    0%, 100% {{ box-shadow: 0 0 0 2px {behind}, 0 0 2px 1px color-mix(in srgb, {behind} 30%, transparent); }}
    50% {{ box-shadow: 0 0 0 2px {behind}, 0 0 8px 4px color-mix(in srgb, {behind} 60%, transparent); }}
  }}
  @media (prefers-reduced-motion: reduce) {{
    .gantt_task_line.change-late {{ animation: none; }}
  }}"""
    past_due_css = (f"  .gantt_task_line.due-late {{ box-shadow: 0 0 0 2px {past_due}, "
                    f"0 0 6px 3px color-mix(in srgb, {past_due} 45%, transparent); }}")
    if visuals["past_due_blink"]:
        past_due_css = f"""  .gantt_task_line.due-late {{ box-shadow: 0 0 0 2px {past_due}; animation: due-late-glow 0.5s ease-in-out infinite; }}
  @keyframes due-late-glow {{
    0%, 100% {{ box-shadow: 0 0 0 2px {past_due}, 0 0 2px 1px color-mix(in srgb, {past_due} 30%, transparent); }}
    50% {{ box-shadow: 0 0 0 2px {past_due}, 0 0 8px 4px color-mix(in srgb, {past_due} 60%, transparent); }}
  }}
  @media (prefers-reduced-motion: reduce) {{
    .gantt_task_line.due-late {{ animation: none; }}
  }}"""

    # Each status color has one CSS class, used on the grid row and the timeline row
    status_colors = status_colors or {}
    status_classes = {name: f"status-color-{i}" for i, name in enumerate(status_colors)}
    status_classes_json = json.dumps(status_classes)
    status_css = "\n".join(
        f"  #gantt_here .gantt_row.{cls}, #gantt_here .gantt_task_row.{cls} {{ background: {status_colors[name]}; }}"
        for name, cls in status_classes.items()
    )
    status_css += "".join(
        # One 4px stripe per color; a wider shadow lies under the narrower ones before it. The padding
        # keeps the icon and name 2px clear of the stripes, as dhtmlx's 6px does for one stripe.
        f"\n  .gantt_row.{cls} .gantt_cell:first-child {{ padding-left: {4 * len(colors) + 2}px; box-shadow: "
        f"{', '.join(f'inset {4 * (i + 1)}px 0 0 {color}' for i, color in enumerate(colors))}; }}"
        for colors, cls in stripe_classes.items()
    )

    print(f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Gantt Chart — {date.today()}</title>
<link rel="stylesheet" href="https://cdn.dhtmlx.com/gantt/9.0/dhtmlxgantt.css">
<style>
{PAGE_CSS}
  /* While printing, and while the page size for printing is measured: the controls do nothing on
     paper. The name buttons stay, to show which members are selected. */
  .printing #toolbar, .printing #refresh-error, .printing #refresh-overlay, .printing #mouse-ruler, .printing #workload-ruler,
  .printing .tree-buttons {{ display: none !important; }}

  /* The title line has the link to the project at the right, so the header does not grow */
  .page-title {{ display: flex; align-items: baseline; justify-content: space-between; gap: 12px; }}
  #print-range {{ margin: -4px 0 12px; }}
  .powered-by {{ text-decoration: none; white-space: nowrap; }}
  .powered-by:hover {{ text-decoration: underline; }}

  /* The toolbar goes on to a second line when the window is too narrow for it */
  #toolbar {{ position: relative; margin-bottom: 12px; display: flex; flex-wrap: wrap; align-items: center; gap: 8px 16px; }}
  #toolbar label {{ display: flex; align-items: center; gap: 6px; white-space: nowrap; }}
  #toolbar label {{ cursor: pointer; }}
  /* All buttons and fields of the toolbar have the height of the search box, with their content centered */
  #toolbar .button, #toolbar .input {{ box-sizing: border-box; height: 27px; padding-top: 0; padding-bottom: 0; }}
  #toolbar .button {{ display: inline-flex; align-items: center; }}
  #toolbar .button[hidden] {{ display: none; }}
  /* The zoom buttons form one control: square inner corners, and one shared 1px border between buttons */
  #toolbar .zoom-buttons {{ display: flex; }}
  #toolbar .zoom-buttons .button {{ border-radius: 0; margin-left: -1px; position: relative; }}
  #toolbar .zoom-buttons .button:first-child {{ margin-left: 0; border-radius: var(--radius) 0 0 var(--radius); }}
  #toolbar .zoom-buttons .button:last-child {{ border-radius: 0 var(--radius) var(--radius) 0; }}
  #toolbar .zoom-buttons .button.active {{ z-index: 1; }}
  /* Buttons with only an icon; their name is in the tooltip and for screen readers in aria-label */
  .icon-button {{ display: inline-flex; align-items: center; padding: 5px 9px; }}
  .icon-button .icon {{ fill: none; stroke: currentColor; stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round; }}
  .icon-button .icon .icon-fill {{ fill: currentColor; stroke: none; }}
  .icon-button .icon .icon-today-line {{ stroke: var(--today-color); stroke-width: 2; }}
  .toggle-buttons {{ display: flex; gap: 6px; }}
  /* A toggle is a checkbox inside a button: hidden, but still reached with the keyboard */
  .toggle-button input {{ position: absolute; opacity: 0; width: 1px; height: 1px; margin: 0; pointer-events: none; }}
  .toggle-button:has(input:checked) {{ background: var(--accent); color: #fff; border-color: var(--accent); }}
  .toggle-button:has(input:focus-visible) {{ outline: 2px solid var(--accent); outline-offset: 2px; }}
  #range-button[hidden], #compare-plan-wrap[hidden] {{ display: none; }}
  /* Compare with plan: one button with the icon, the date of the compared plan and an arrow, and its list of plans */
  #compare-plan-wrap {{ position: relative; }}
  #compare-date:not(:empty) {{ margin-left: 8px; white-space: nowrap; }}
  #compare-button .caret {{ margin-left: 6px; fill: none; stroke: currentColor; stroke-width: 1.4; stroke-linecap: round; stroke-linejoin: round; }}
  #compare-menu {{ position: absolute; z-index: 20; top: calc(100% + 4px); left: 0; min-width: 160px; padding: 4px; background: #fff;
    border: 1px solid var(--border-color); border-radius: var(--radius); box-shadow: 0 4px 16px rgba(0, 0, 0, 0.15); }}
  #compare-menu[hidden] {{ display: none; }}
  #compare-menu button {{ display: block; width: 100%; padding: 6px 10px; border: none; border-radius: var(--radius); background: none;
    font: inherit; text-align: left; white-space: nowrap; cursor: pointer; }}
  #compare-menu button:hover {{ background: var(--hover-background); }}
  #compare-menu button.chosen {{ color: var(--accent); font-weight: 600; }}
  #compare-menu hr {{ margin: 4px 0; border: none; border-top: 1px solid var(--border-color); }}
  /* The saved date ranges under the Filtered button, with a form for a new range at the bottom */
  #range-menu {{ position: absolute; z-index: 20; min-width: 260px; padding: 6px; background: #fff;
    border: 1px solid var(--border-color); border-radius: var(--radius); box-shadow: 0 4px 16px rgba(0, 0, 0, 0.15); }}
  #range-menu[hidden] {{ display: none; }}
  .range-row {{ display: flex; align-items: center; border-radius: var(--radius); }}
  .range-row:hover {{ background: var(--hover-background); }}
  .range-row.active .range-pick {{ color: var(--accent); font-weight: 600; }}
  .range-pick {{ flex: 1; padding: 6px 8px; border: none; background: none; font: inherit; text-align: left; cursor: pointer; }}
  .range-remove {{ padding: 2px 8px; border: none; background: none; color: var(--muted-color); font-size: 16px; cursor: pointer; }}
  .range-remove:hover {{ color: #c33; }}
  #range-list > .note {{ display: block; padding: 6px 8px; }}
  #range-new {{ margin-top: 6px; padding: 8px 8px 2px; border-top: 1px solid var(--border-color); }}
  .range-inputs {{ display: flex; align-items: center; gap: 6px; margin-top: 4px; white-space: nowrap; }}
  #range-error {{ margin-top: 4px; color: #c33; }}
  #search-wrap {{ position: relative; margin-left: auto; }}  /* with Export PDF at the right, also on a second line */
  #search-input {{ min-width: 280px; }}
  /* While the search box has text, it and the rows it found have a frame in the search color */
  #search-input.searching {{ border-color: {search}; box-shadow: 0 0 0 1px {search}; }}
  /* Under the search box, so a longer count does not move the box */
  #search-count {{ position: absolute; top: 100%; right: 0; margin-top: 2px; white-space: nowrap; }}
  /* A failed refresh: one line under the refresh button, cut off with … ; its tooltip has the whole message */
  #refresh-error {{ display: flex; align-items: center; gap: 6px; margin: -6px 0 10px; font-size: var(--small-size); color: #c33; }}
  #refresh-error[hidden] {{ display: none; }}
  #refresh-error-text {{ min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  #refresh-error-close {{ flex: none; padding: 0 4px; border: none; background: none; color: #c33;
    font-size: var(--heading-size); line-height: 1; cursor: pointer; }}
  #refresh-error-close:hover {{ color: #900; }}
  /* Covers the page while a refresh from Jira runs; the page reloads when it is done */
  #refresh-overlay {{ position: fixed; inset: 0; z-index: 10000; display: flex; flex-direction: column;
    align-items: center; justify-content: center; gap: 14px; background: rgba(255, 255, 255, 0.7); cursor: wait; }}
  #refresh-overlay[hidden] {{ display: none; }}
  #refresh-overlay .spinner {{ width: 44px; height: 44px; border: 4px solid #d5dfeb; border-top-color: var(--accent);
    border-radius: 50%; animation: refresh-spin 0.8s linear infinite; }}
  @keyframes refresh-spin {{ to {{ transform: rotate(360deg); }} }}
  #member-filter {{ margin-bottom: 12px; display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }}
  #member-filter .note {{ margin-right: 4px; }}
  .member-badge .count {{ margin-left: 4px; opacity: 0.7; }}

  /* The chart */
  #gantt_here {{ width: 100%; height: calc(100vh - 150px); }}
  /* The chart reaches the border of its frame, as the sections below it do. dhtmlx keeps a strip at the right and
     at the bottom for its scrollbars; the frame cuts those off, with the border of dhtmlx, and has its own border. */
  #gantt-frame {{ --cut: calc(var(--gantt-scroll-size, 0px) + 1px); overflow: hidden;
    border-right: 1px solid var(--border-color); border-bottom: 1px solid var(--border-color); }}
  #gantt-frame #gantt_here {{ width: calc(100% + var(--cut)); margin-bottom: calc(-1 * var(--cut)); }}
  /* The scrollbars show over the right and bottom edge of the chart */
  #gantt_here .scrollVer_cell {{ position: relative; z-index: 5; transform: translateX(calc(-1 * var(--gantt-scroll-size, 0px))); }}
  #gantt_here .scrollHor_cell {{ position: relative; z-index: 5; transform: translateY(calc(-1 * var(--gantt-scroll-size, 0px))); }}
  #gantt_here .gantt_task_vscroll, #gantt_here .gantt_ver_scroll, #gantt_here .gantt_hor_scroll {{ background: transparent; }}
  /* On paper the chart has no scrollbars, so nothing is cut off */
  .printing #gantt-frame {{ overflow: visible; border: none; }}
  .printing #gantt-frame #gantt_here {{ margin: 0; }}
  .gantt_task_line.task-done {{ opacity: 0.45; filter: grayscale(60%); }}
  .gantt_task_line.task-done .gantt_task_content {{ text-decoration: line-through; }}
  .gantt_row.task-done-row {{ color: var(--done-color); }}
  .gantt_row.task-done-row .points-badge {{ opacity: 0.6; }}
  .gantt_task_line .gantt_task_progress {{ background: rgba(0, 0, 0, 0.3); }}
  #mouse-ruler, #workload-ruler {{ position: absolute; top: 0; bottom: 0; width: 1px; background: rgba(0,0,0,0.25); pointer-events: none; z-index: 999; display: none; }}
  .weekend {{ background: #f0f0f0; }}
  .today-marker {{ background: var(--today-color); }}
  .today-marker .gantt_marker_content {{ background: var(--today-color); color: #fff; font-size: var(--small-size); padding: 2px 6px; }}
  /* Collapse all and Expand all: a joined pair of icon buttons at the left of the Story header */
  .gantt_grid_head_cell {{ position: relative; }}
  .tree-buttons {{ position: absolute; left: 4px; top: 50%; transform: translateY(-50%); display: inline-flex; }}
  .tree-buttons .button {{ box-sizing: border-box; height: 22px; padding: 0 6px; }}
  .tree-buttons .icon {{ display: block; }}
  .tree-buttons .button:first-child {{ border-top-right-radius: 0; border-bottom-right-radius: 0; }}
  .tree-buttons .button:last-child {{ border-top-left-radius: 0; border-bottom-left-radius: 0; margin-left: -1px; }}
  .type-icon {{ margin-right: 5px; }}
  img.type-icon {{ width: 16px; height: 16px; vertical-align: -3px; }}
  /* The text after a bar that the end of the timeline cuts, at that end over the bar */
  .gantt_side_content:has(.edge-label) {{ overflow: visible; }}
  .edge-label {{ position: absolute; top: 50%; transform: translateY(-50%); white-space: nowrap;
    background: rgba(255, 255, 255, 0.92); padding: 0 4px; border-radius: 3px; }}
  /* Epic rows stand out from their stories */
  #gantt_here .gantt_row.epic-row, #gantt_here .gantt_task_row.epic-row {{ background: #eef2f7; }}
  .gantt_row.epic-row {{ font-weight: var(--bold-weight); }}
  .gantt_row.epic-row .points-badge {{ border-color: #52677f; background: #52677f; color: #fff; }}  /* a darker shade of the epic row */
  /* A space row is a heading above its epics, one shade darker than an epic row; the trend table has the same rows */
  #gantt_here .gantt_row.space-row, #gantt_here .gantt_task_row.space-row, #trend tr.space-row th {{ background: #dde4ec; }}
  .gantt_row.space-row, #trend tr.space-row th {{ font-weight: var(--bold-weight); color: #34495e; }}
  .gantt_row.space-row .gantt_cell:first-child span, #trend tr.space-row th {{ font-size: var(--small-size);
    text-transform: uppercase; letter-spacing: 0.6px; }}
  .gantt_row.space-row .points-badge {{ border-color: #34495e; background: #34495e; color: #fff; }}
  img.type-icon.space-avatar {{ border-radius: 3px; }}
  /* In the timeline a space is a thin line under the bars of its epics, not a bar of its own */
  .gantt_task_line.space-bar {{ background: transparent; border: none; box-shadow: none; }}
  .gantt_task_line.space-bar .gantt_task_progress_wrapper,
  .gantt_task_line.space-bar .gantt_task_content {{ display: none; }}
  .gantt_task_line.space-bar::before {{
    content: ""; position: absolute; left: 0; right: 0; top: 50%; height: 4px; margin-top: -2px;
    border-radius: 2px; background: {SPACE_COLOR};
  }}
  .gantt_task_line.search-dim {{ opacity: 0.2; }}
  .gantt_row.search-dim-row {{ opacity: 0.45; }}
  .gantt_task_line.critical {{ outline: 3px solid {critical_color}; outline-offset: 1px; }}
  .gantt_task_line.critical-dim {{ opacity: 0.3; }}
  .gantt_task_line.critical-dim.search-dim {{ opacity: 0.15; }}
  .gantt_row.critical-dim-row {{ opacity: 0.3; }}
  .gantt_row.critical-dim-row.search-dim-row {{ opacity: 0.15; }}
  /* One frame around a found row: the grid half has no right edge, the timeline half no left edge */
  #gantt_here .gantt_row.search-match-row::after, #gantt_here .gantt_task_row.search-match-row::after {{
    content: ""; position: absolute; inset: 0; z-index: 1; pointer-events: none; border: 2px solid {search};
  }}
  #gantt_here .gantt_row.search-match-row::after {{ border-right: none; }}
  #gantt_here .gantt_task_row.search-match-row::after {{ border-left: none; }}
  #gantt_here .gantt_row.change-new-row, #gantt_here .gantt_task_row.change-new-row {{ background: #fff3bf; }}
  /* The row under the mouse darkens in the grid and in the timeline. The row colors above have the
     #gantt_here prefix, so they win over the grey hover of dhtmlx, and this layer darkens them. */
  #gantt_here {{ --dhx-gantt-base-colors-hover-color: var(--dhx-gantt-task-row-background); }}
  #gantt_here .gantt_row.row-hover, #gantt_here .gantt_task_row.row-hover {{
    background-image: linear-gradient(rgba(0, 0, 0, 0.07), rgba(0, 0, 0, 0.07)) !important;
  }}
  /* The date row of the header has a line of marks under the date: holidays and days off. dhtmlx gives
     the rows of the header the same height, so the date row, the last one, takes what the row above leaves. */
  #gantt_here .gantt_task_scale {{ display: flex; flex-direction: column; }}
  #gantt_here .gantt_task_scale .gantt_scale_line {{ height: auto !important; flex: 1 1 auto; }}
  #gantt_here .gantt_task_scale .gantt_scale_line:not(:last-child) {{ flex: 0 0 24px; line-height: 24px !important; }}
  #gantt_here .gantt_task_scale .gantt_scale_line:last-child {{ line-height: normal !important; }}
  #gantt_here .gantt_scale_line:last-child .gantt_scale_cell {{ height: 100%; }}
  #gantt_here .gantt_scale_line:last-child .gantt_scale_cell > span {{ display: block; height: 100%; }}
  /* The marks fit a line of 16px, so they have fixed sizes of their own */
  .marked-cell {{ position: relative; height: 100%; }}
  .marked-label {{ line-height: 16px; padding-top: 2px; }}
  .marked-marks {{ display: flex; justify-content: center; align-items: center; height: 16px; }}
  .holiday-flag {{ color: #c62828; }}
  .holiday-count {{ font-size: 10px; color: #c62828; font-weight: var(--bold-weight); margin: 0 3px 0 1px; }}
  .holiday-text {{ font-size: 9px; font-weight: var(--bold-weight); letter-spacing: 0.3px; line-height: 13px; }}
  .off-avatar {{ display: inline-flex; align-items: center; justify-content: center; width: 16px; height: 16px;
    border-radius: 50%; border: 1px solid #fff; box-sizing: border-box; color: #fff; font-size: 8px;
    font-weight: var(--bold-weight); letter-spacing: -0.2px; text-transform: none; line-height: 1; }}
  .off-avatar + .off-avatar, .holiday-flag + .off-avatar {{ margin-left: -4px; }}
  .holiday-flag + .off-avatar {{ margin-left: 2px; }}
  .off-avatar.off-more {{ background: #888; }}
  /* A long absence: a bar across its days, one lane for each absence at the same time */
  .off-bar {{ position: absolute; left: -1px; right: -1px; height: 9px; color: #fff; font-size: 7px;
    font-weight: var(--bold-weight); line-height: 9px; padding-left: 4px; text-align: left; text-transform: none; overflow: hidden; }}
  .off-bar.bar-first {{ left: 2px; border-radius: 5px 0 0 5px; }}
  .off-bar.bar-last {{ right: 2px; border-radius: 0 5px 5px 0; }}
  .off-bar.bar-first.bar-last {{ border-radius: 5px; }}
  /* The info popup has the look of the dhtmlx tooltip (class gantt_tooltip); the page places it */
  #task-popup {{ position: fixed; z-index: 10001; pointer-events: none; }}
  #task-popup:not(.shown) {{ display: none; }}
  .gantt_row.change-removed-row {{ color: var(--done-color); text-decoration: line-through; }}
  .gantt_task_line.change-removed {{ opacity: 0.5; }}
  .gantt_task_line.roadmap-epic {{ opacity: 0.75;
    background-image: repeating-linear-gradient(45deg, rgba(255,255,255,0.45) 0 6px, transparent 6px 12px); }}
  .gantt_task_line.no-bar {{ display: none; }}
{behind_css}
{past_due_css}
  .delta-up {{ color: #c62828; font-weight: var(--bold-weight); }}
  .delta-down {{ color: #2e7d32; font-weight: var(--bold-weight); }}
  /* The marks for the end of a bar and for a due date, from MARKER_TYPES; the script sets their place */
  .bar-marker {{ position: absolute; z-index: 2; box-sizing: border-box; pointer-events: auto; }}
  .bar-marker.black {{ color: #333; }}
  .bar-marker.red {{ color: #d62728; }}
  .bar-marker.green {{ color: #2ca02c; }}
  .bar-marker.yellow {{ color: #f2c200; }}
  .bar-marker.blue {{ color: #1f77b4; }}
  .bar-marker.diamond, .bar-marker.dot {{ width: 12px; height: 12px; border: 1px solid #fff; background: currentColor; }}
  .bar-marker.diamond {{ transform: rotate(45deg); }}
  .bar-marker.dot {{ border-radius: 50%; }}
  .bar-marker.triangle {{ width: 14px; height: 10px; background: currentColor; clip-path: polygon(0 0, 100% 0, 50% 100%); }}
  .bar-marker.flag {{ width: 14px; height: 14px; }}
  .bar-marker.star {{ width: 16px; height: 16px; }}
  .bar-marker svg {{ display: block; width: 100%; height: 100%; }}
  .bar-marker.line {{ width: 3px; background: currentColor; }}
  /* A dark edge keeps a yellow mark visible on a light or yellow row */
  .bar-marker.yellow.diamond, .bar-marker.yellow.dot {{ border-color: rgba(0, 0, 0, 0.45); }}
  .bar-marker.yellow.triangle, .bar-marker.yellow.line {{ filter: drop-shadow(0 0 0.6px rgba(0, 0, 0, 0.7)); }}
  /* External work: a dashed outline, as it takes no hours of the team */
  .gantt_task_line.external-task {{ border: 2px dashed rgba(0, 0, 0, 0.55); box-sizing: border-box; }}
  /* The dates of a story, epic or space in the compared plan: a thin striped line under its bar */
  .baseline-bar {{ position: absolute; height: 4px; background-color: #888; border-radius: 2px; pointer-events: none;
    background-image: repeating-linear-gradient(135deg, rgba(255,255,255,0.6) 0 2px, transparent 2px 5px); }}
  #changes-body p {{ margin: 0 0 6px; }}
  #changes-body ul {{ margin: 6px 0 0; }}
  #changes-body details {{ margin: 2px 0 6px; }}

  /* The workload section: the bars of each team member, and the capacity table */
  .workload-today {{ position: absolute; top: 0; bottom: 0; width: 1px; background: var(--today-color); z-index: 3; }}
  .workload-dot {{ display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 6px; vertical-align: middle; }}
  .workload-swatch {{ display: inline-block; width: 10px; height: 10px; margin-right: 4px; border-radius: 2px; }}
  /* The rows have the lines of the rows of the chart, and the bars the shape of its bars */
  .workload-row {{ position: absolute; left: 0; right: 0; box-sizing: border-box; border-bottom: var(--row-border); z-index: 1; }}
  .workload-piece {{ position: absolute; z-index: 2; box-sizing: border-box; border: var(--dhx-gantt-task-border);
    border-radius: var(--dhx-gantt-task-border-radius); }}
  #workload-canvas .workload-off {{ position: absolute; z-index: 0; }}
  .workload-work {{ background: {work_color}; }}
  .workload-off {{ background: {off_color}; }}
  .workload-free {{ background: {available_color}; }}
  .workload-piece, .workload-off, .workload-swatch {{ -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
  .capacity-cell {{ position: absolute; height: 32px; line-height: 32px; box-sizing: border-box; text-align: center;
    overflow: hidden; white-space: nowrap; border-right: var(--row-border); border-bottom: var(--row-border); }}
  .capacity-header {{ color: var(--muted-color); background: var(--panel-background); }}
  .capacity-total {{ font-weight: var(--bold-weight); }}

  /* The trend section */
  #trend-svg {{ width: 900px; max-width: 100%; height: auto; display: block; background: #fff; }}
  #trend-svg .grid, .budget-svg .grid {{ stroke: #e6e6e6; stroke-width: 1; }}
  .chart-svg .axis {{ font-size: var(--text-size); fill: var(--muted-color); }}  /* as the date header of the chart */
  #trend-svg .diagonal {{ stroke: #bbb; stroke-width: 1; stroke-dasharray: 4 4; }}
  #trend-svg polyline {{ fill: none; stroke-width: 2; }}
  #trend-svg .whole-plan polyline {{ stroke-width: 3; }}
  #trend-svg circle {{ stroke: #fff; stroke-width: 2; }}
  #trend-svg .trend-series {{ transition: opacity 0.15s; }}
  #trend-svg.highlighting .trend-series {{ opacity: 0.15; }}
  #trend-svg.highlighting .trend-series.active {{ opacity: 1; }}
  #trend-legend {{ margin: 8px 0; }}
  .trend-legend-item {{ cursor: default; }}
  .trend-legend-item .swatch {{ display: inline-block; width: 14px; height: 3px; margin-right: 6px; }}
  .trend-help {{ margin: 0; }}
  #trend table {{ margin-top: 6px; }}
  #trend tr.whole-plan-row td {{ font-weight: var(--bold-weight); }}

  /* The budget section */
  /* A card is as wide as its chart, which is drawn at its own size; in a narrower window both get smaller */
  .budget-grid {{ display: flex; flex-wrap: wrap; gap: 14px; }}
  .budget-legend .swatch {{ display: inline-block; position: relative; width: 18px; height: 0; margin-right: 6px; border-top: 3px solid; }}
  .budget-legend .swatch.circle::after, .budget-legend .swatch.square::after {{ content: ""; position: absolute; left: 6px; top: -4.5px; width: 6px; height: 6px; background: inherit; }}
  .budget-legend .swatch.circle::after {{ border-radius: 50%; }}
  .budget-legend .swatch.baseline {{ border-top: 2px dashed #52514e; }}
  .budget-legend .swatch.spent, .budget-legend .swatch.spent::after {{ border-color: #2a78d6; background: #2a78d6; }}
  .budget-legend .swatch.eac, .budget-legend .swatch.eac::after {{ border-color: #eb6834; background: #eb6834; }}
  .budget-card {{ flex: 0 1 562px; min-width: 0; box-sizing: border-box; padding: 8px 10px; background: #fff;
    border: 1px solid var(--border-color); border-radius: 6px; }}
  .budget-card[hidden] {{ display: none; }}
  .budget-title {{ font-weight: var(--bold-weight); }}
  .budget-summary {{ margin: 2px 0 4px; }}
  .budget-svg {{ width: 540px; max-width: 100%; height: auto; display: block; }}
  .budget-svg polyline {{ fill: none; stroke-width: 2; }}
  .budget-svg .budget-baseline {{ stroke: #52514e; stroke-width: 1.5; stroke-dasharray: 5 4; }}
  .budget-svg .budget-now {{ stroke: #999; stroke-width: 1; stroke-dasharray: 1 3; }}
  .budget-svg .budget-spent {{ stroke: #2a78d6; }}
  .budget-svg .budget-spent-dot {{ fill: #2a78d6; }}
  .budget-svg .budget-eac {{ stroke: #eb6834; }}
  .budget-svg .budget-eac-dot {{ fill: #eb6834; }}
  .budget-svg .budget-hover {{ fill: transparent; }}
  .budget-svg .budget-hover:hover {{ fill: rgba(0, 0, 0, 0.05); }}
{status_css}
</style>
</head>
<body>
<h2 class="page-title"><span>Gantt Chart — {date.today()}</span><a class="powered-by note" href="https://rolfchess.github.io/jira-smurf/" target="_blank" rel="noopener">powered by jira-smurf</a></h2>
<p id="print-range" hidden></p>
<div id="toolbar">
  <button id="refresh-button" class="button" hidden onclick="refreshChart()" title="Fetch the stories from Jira again and redraw the chart">Refresh from Jira</button>
  <button id="today-button" class="button icon-button" onclick="scrollToToday()" title="Today: scroll the timeline to the moment the chart was made" aria-label="Today"><svg class="icon" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path class="icon-today-line" d="M8 1.5v13"/><path d="M4.5 5.5L2 8l2.5 2.5M11.5 5.5L14 8l-2.5 2.5"/></svg></button>
  <div class="zoom-buttons">
    <button class="button" onclick="chooseZoom('day')">Day</button>
    <button class="button" onclick="chooseZoom('week')">Week</button>
    <button class="button" onclick="chooseZoom('month')">Month</button>
    <button class="button" onclick="chooseZoom('quarter')">Quarter</button>
    <button id="range-button" class="button"{date_filter_hidden} onclick="toggleRangeMenu()" aria-haspopup="dialog" aria-expanded="false"
      title="Show only the stories planned or done in a date range">Filtered</button>
    <button class="button" onclick="chooseZoom(null)">Fit All</button>
  </div>
  <div id="range-menu" hidden role="dialog" aria-label="Date ranges">
    <div id="range-list"></div>
    <form id="range-new" onsubmit="addRange(event)">
      <div class="note">New range</div>
      <div class="range-inputs">
        From <input type="date" id="range-from" class="input">
        to <input type="date" id="range-to" class="input">
        <button class="button" type="submit">Add</button>
      </div>
      <div id="range-error" class="note" hidden>Pick a From date, a to date or both</div>
    </form>
  </div>
  <div class="toggle-buttons">
    <label id="show-done-wrap" class="button icon-button toggle-button" title="Show done stories"><input type="checkbox" id="show-done" aria-label="Show done stories" onchange="applyFilters()"><svg class="icon" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M3 8.5l3 3 7-7"/></svg></label>
    <label id="show-critical-wrap" class="button icon-button toggle-button" title="Critical path: highlight the stories that set the end of the plan"><input type="checkbox" id="show-critical" aria-label="Critical path" onchange="toggleCritical()"><svg class="icon" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><circle class="icon-fill" cx="3" cy="4" r="2"/><circle class="icon-fill" cx="13" cy="12" r="2"/><path d="M3 6v2a2 2 0 0 0 2 2h6a2 2 0 0 1 2 2"/></svg></label>
  </div>
  <div id="compare-plan-wrap" hidden>
    <button id="compare-button" class="button icon-button" onclick="toggleCompareMenu()" aria-haspopup="menu" aria-expanded="false"
      aria-label="Compare with plan"><svg class="icon" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><rect x="1.5" y="2.5" width="8" height="4" rx="1"/><rect class="icon-fill" x="6.5" y="9.5" width="8" height="4" rx="1"/></svg><span id="compare-date"></span><svg class="caret" viewBox="0 0 10 10" width="8" height="8" aria-hidden="true"><path d="M2 3.5l3 3 3-3"/></svg></button>
    <div id="compare-menu" hidden role="menu" aria-label="Earlier plans"></div>
  </div>
  <div id="search-wrap">
    <input id="search-input" class="input" type="search" placeholder="Search stories, for example PROJ-123" oninput="onSearchTyping()" onkeydown="if(event.key==='Escape'){{this.value='';clearTimeout(searchTimer);onSearchInput();}}">
    <span id="search-count" class="note"></span>
  </div>
  <button id="pdf-button" class="button icon-button" onclick="exportPdf()" title="Export PDF: save the whole chart in the current view, with the charts below it, as a PDF" aria-label="Export PDF"><svg class="icon" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M8 2v8M4.5 6.5L8 10l3.5-3.5"/><path d="M2.5 11v2.5h11V11"/></svg></button>
</div>
<div id="refresh-error" hidden role="alert">
  <span id="refresh-error-text"></span>
  <button id="refresh-error-close" title="Close" aria-label="Close"
    onclick="document.getElementById('refresh-error').hidden = true">&times;</button>
</div>
<div id="member-filter"></div>
<div id="refresh-overlay" hidden role="status" aria-live="polite">
  <div class="spinner"></div>
  <div>Fetching the stories from Jira…</div>
</div>
<script>
// The refresh button works only on the page of "jira_smurf.py serve", which runs on this computer
if (location.protocol.startsWith("http") && ["localhost", "127.0.0.1"].includes(location.hostname)) {{
  document.getElementById("refresh-button").hidden = false;
}}
// The error of a failed refresh. For an HTML page, the message is its title and the detail its text.
function refreshError(response, text) {{
  const isHtml = (response.headers.get("Content-Type") || "").includes("html") || /^\\s*</.test(text);
  if (!isHtml) return new Error(text || response.statusText);
  const page = new DOMParser().parseFromString(text, "text/html");
  let body = "";
  if (page.body) {{
    page.body.querySelectorAll("script, style").forEach(element => element.remove());
    // A space after each element keeps the words of two blocks, such as a heading and a paragraph, apart
    page.body.querySelectorAll("*").forEach(element => element.after(" "));
    body = page.body.textContent.replace(/\\s+/g, " ").trim();
  }}
  const title = page.title.trim();
  const error = new Error(title || body || response.status + " " + response.statusText);
  error.detail = title ? body : "";
  return error;
}}
function refreshChart() {{
  const button = document.getElementById("refresh-button");
  const errorLine = document.getElementById("refresh-error");
  const errorText = document.getElementById("refresh-error-text");
  const overlay = document.getElementById("refresh-overlay");
  button.disabled = true;
  button.textContent = "Refreshing…";
  errorLine.hidden = true;
  overlay.hidden = false;
  fetch("refresh", {{method: "POST", headers: {{"X-Jira-Smurf": "refresh"}}}})
    .then(response => response.text().then(text => {{
      if (!response.ok) throw refreshError(response, text);
      location.reload();
    }}))
    .catch(error => {{
      overlay.hidden = true;
      button.disabled = false;
      button.textContent = "Refresh from Jira";
      const message = "Refresh failed: " + error.message.replace(/\\s+/g, " ").trim();
      errorText.textContent = message;
      errorText.title = error.detail ? message + "\\n\\n" + error.detail : message;
      errorLine.hidden = false;
    }});
}}
</script>
<div id="gantt-frame"><div id="gantt_here"></div></div>
{workload_section}
<details id="changes-summary" class="section" open hidden><summary><h3 id="changes-title"></h3></summary>
<div id="changes-body" class="section-body padded"></div></details>
{below_chart}
<script src="https://cdn.dhtmlx.com/gantt/9.0/dhtmlxgantt.js"></script>
<script>
gantt.plugins({{ marker: true }});
var WORKDAYS = new Set({workdays_json});  // the days of the week that are workdays, as numbers of Date.getDay()
var typeIconImages = {icon_images_json};  // {{icon address: data URI}} of the issue type icons from Jira
var showChanges = false;  // true while a plan is picked in the Compare with plan list
function signed(value, unit) {{
  var number = Math.round(Math.abs(value) * 10) / 10;
  return (value > 0 ? "+" : "\u2212") + number + unit;
}}
var MOVED_ROUNDING = {moved_rounding_json};  // the Moved column rounds to a multiple of this many working days
// "NEW" for a story that is not in the baseline, or the working days its end date moved.
function movedText(task) {{
  if (!showChanges) return "";
  if (task.is_new) return "<span class='delta-up'>NEW</span>";
  var moved = Math.round((task.moved_days || 0) / MOVED_ROUNDING) * MOVED_ROUNDING;
  if (!moved) return "";
  var cls = moved > 0 ? "delta-up" : "delta-down";
  return "<span class='" + cls + "'>" + signed(moved, "d") + "</span>";
}}
// The plans before today, newest first: {{date, stories: {{key: [start, end, progress, total hours,
// remaining hours, status]}}}}. End is the moment the work is done. A date without a time is at 00:00.
var earlierPlans = {plans_json};
var nowMoment = parseMoment({now_json});  // the moment the chart was made, where open work starts
var defaultComparePlan = {compare_date_json};  // the plan of --since, used when the address names none
var comparePlan = null;  // the plan picked in the Compare with plan list
// The working days from one moment to another, to one decimal: a part of a day counts as that part
function workingDaysBetween(from, to) {{
  var sign = 1;
  if (to < from) {{ var t = from; from = to; to = t; sign = -1; }}
  var days = 0;
  for (var d = gantt.date.day_start(new Date(from)); d < to; d = gantt.date.add(d, 1, "day")) {{
    if (!WORKDAYS.has(d.getDay()) || holidays.has(dayKey(d))) continue;
    var next = gantt.date.add(d, 1, "day");
    days += (Math.min(to, next) - Math.max(from, d)) / (next - d);
  }}
  return sign * Math.round(days * 10) / 10;
}}
// The moment of a YYYY-MM-DD or YYYY-MM-DD HH:MM text. A date without a time is at 00:00.
function parseMoment(text) {{
  return gantt.date.str_to_date("%Y-%m-%d %H:%i")(text.length > 10 ? text : text + " 00:00");
}}
// The last day of a bar that ends at the moment end
function lastDayOf(end) {{
  return gantt.date.day_start(new Date(end.getTime() - 60 * 1000));
}}
function formatHours(hours) {{
  return Math.round(hours * 10) / 10 + "h";
}}
// The latest plan on or before a date, or the oldest plan when there is none
function planOnOrBefore(day) {{
  var plans = earlierPlans.filter(function(plan) {{ return plan.date <= day; }});
  return plans.length ? plans[0] : earlierPlans[earlierPlans.length - 1];
}}
// Mark each task with its changes since the compared plan, as the Moved column, the striped lines,
// the info popup and the summary use them, and fill in the stories that are no longer in the plan.
// The table of the trend section compares the latest run with the compared plan, or with the oldest run
function showTrendTable() {{
  var table = document.getElementById("trend-table");
  if (!table) return;
  var run = comparePlan ? comparePlan.date : table.getAttribute("data-first-run");
  document.getElementById("trend-compare-head").textContent = "Planned end " + run;
  table.querySelectorAll("tr[data-runs]").forEach(function(row) {{
    var cells = JSON.parse(row.getAttribute("data-runs"))[run] || ["–", "–"];
    row.cells[1].textContent = cells[0];
    row.cells[3].textContent = cells[1];
  }});
}}
function applyComparison() {{
  showTrendTable();
  var plan = comparePlan;
  showChanges = !!plan;
  var parse = parseMoment;
  var today = dayKey(new Date());
  var fields = ["is_new", "base_start", "base_end", "base_open", "base_total", "hours_delta", "moved_days", "late",
                "in_compare"];
  var summary = {{ newStories: [], newHours: 0, grew: [], grewHours: 0, shrank: [], shrankHours: 0,
                   late: [], lateHours: 0, removed: [], removedHours: 0, end: null, remaining: 0 }};
  var removedGroup = null;
  gantt.eachTask(function(task) {{
    fields.forEach(function(field) {{ delete task[field]; }});
    if (task.removed && !task.parent) removedGroup = task;
    if (!plan || task.removed || task.is_epic || task.is_space || !task.story_key) return;
    // A story still in the plan
    summary.remaining += task.hours || 0;
    if (!summary.end || task.end_date > summary.end) summary.end = task.end_date;
    var base = plan.stories[task.story_key];
    if (!base) {{
      task.is_new = true;
      summary.newStories.push(task);
      summary.newHours += task.hours || 0;
      return;
    }}
    task.base_start = base[0];
    task.base_end = base[1];
    task.base_open = base[2] < 1;
    // For a done story, the bar shows the days it was worked on, so this is how much earlier or later
    // it finished than that plan said
    task.moved_days = workingDaysBetween(parse(base[1]), task.end_date);
    if (task.progress >= 1) return;
    if (base[3] !== null && base[3] !== undefined) {{
      var delta = (task.total_hours || 0) - base[3];
      if (Math.abs(delta) >= 0.5) {{
        task.base_total = base[3];
        task.hours_delta = delta;
        if (delta > 0) {{ summary.grew.push(task); summary.grewHours += delta; }}
        else {{ summary.shrank.push(task); summary.shrankHours += delta; }}
      }}
    }}
    if (base[2] < 1 && base[1] <= today) {{
      task.late = true;
      summary.late.push(task);
      summary.lateHours += task.hours || 0;
    }}
  }});
  // The open stories of the compared plan that are no longer in the plan, with their dates in that plan
  if (removedGroup) {{
    var first = null, last = null;
    gantt.eachTask(function(task) {{
      var base = plan && plan.stories[task.story_key];
      if (!base || base[2] >= 1) return;
      task.in_compare = true;
      task.start_date = parse(base[0]);
      task.end_date = parse(base[1]);
      task.status = base[5];
      task.effort = formatHours(base[4]);
      summary.removed.push(task);
      summary.removedHours += base[4];
      if (!first || task.start_date < first) first = task.start_date;
      if (!last || task.end_date > last) last = task.end_date;
    }}, removedGroup.id);
    if (first) {{
      removedGroup.in_compare = true;
      removedGroup.start_date = first;
      removedGroup.end_date = last;
      removedGroup.effort = formatHours(summary.removedHours);
    }}
  }}
  gantt.config.columns = gantt.config.columns.filter(function(column) {{ return column !== movedColumn; }});
  if (plan) gantt.config.columns.push(movedColumn);
  showChangesSummary(plan, summary);
}}
// The dates of each epic and space in the compared plan, from the same stories as its bar: those that the
// filters show. With done stories hidden, the line of an epic so starts where its first open story was
// planned, not where its done stories were. Call it after the filters set the dates of the bars.
function compareGroups() {{
  if (!comparePlan) return;
  var parse = parseMoment;
  function span(task, children, isShown) {{
    delete task.base_start;
    delete task.base_end;
    delete task.moved_days;
    var end = null;
    children.forEach(function(child) {{
      // An epic without stories is not planned and is not in a stored plan, so it counts in neither end
      if (!isShown(child) || child.roadmap) return;
      if (!end || child.end_date > end) end = child.end_date;
      if (!child.base_start) return;
      if (!task.base_start || child.base_start < task.base_start) task.base_start = child.base_start;
      if (!task.base_end || child.base_end > task.base_end) task.base_end = child.base_end;
    }});
    if (task.base_end && end) task.moved_days = workingDaysBetween(parse(task.base_end), end);
  }}
  function children(task) {{
    return gantt.getChildren(task.id).map(function(id) {{ return gantt.getTask(id); }});
  }}
  // The stories without an epic are a group, not one piece of work, so it gets no bar and no changes
  gantt.eachTask(function(task) {{
    if (task.is_epic && !task.roadmap && !task.no_bar) span(task, children(task), isStoryShown);
  }});
  gantt.eachTask(function(task) {{
    if (task.is_space) span(task, children(task), isTaskShownByFilters);
  }});
}}
// The section under the chart that explains how the plan changed since the compared plan. It keeps
// whether it is open or closed when another plan is compared.
function showChangesSummary(plan, s) {{
  var box = document.getElementById("changes-summary");
  var body = document.getElementById("changes-body");
  box.hidden = !plan;
  if (!plan) {{ body.innerHTML = ""; return; }}
  document.getElementById("changes-title").textContent = "Changes since the plan of " + planDay(plan.date);
  var parse = parseMoment;
  function escape(text) {{
    return String(text).replace(/[&<>"']/g, function(c) {{
      return {{"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}}[c];
    }});
  }}
  function storyList(stories) {{
    if (!stories.length) return "";
    return "<details><summary>Show stories</summary><ul>" + stories.map(function(task) {{
      // The text of a task is "KEY: title"
      return "<li><a href='{JIRA_URL}/browse/" + encodeURIComponent(task.story_key) + "' target='_blank'>" +
        escape(task.story_key) + "</a>" + escape(task.text.slice(task.story_key.length)) + "</li>";
    }}).join("") + "</ul></details>";
  }}
  function hours(value) {{
    return value ? signed(value, "h") : "0h";
  }}
  function row(label, stories, value) {{
    var noun = stories.length === 1 ? "story" : "stories";
    return "<li><b>" + stories.length + " " + label.replace("{{noun}}", noun) + "</b>: " + hours(value) +
      storyList(stories) + "</li>";
  }}
  var baseEnd = null, baseRemaining = 0;
  Object.keys(plan.stories).forEach(function(key) {{
    var base = plan.stories[key];
    if (!baseEnd || base[1] > baseEnd) baseEnd = base[1];
    baseRemaining += base[4];
  }});
  var lastDay = gantt.date.date_to_str("%Y-%m-%d");
  var endLine = "";
  if (baseEnd && s.end) {{
    var moved = workingDaysBetween(parse(baseEnd), s.end);
    endLine = "<p>The plan end moved from <b>" + lastDay(lastDayOf(parse(baseEnd))) + "</b> to <b>" +
      lastDay(lastDayOf(s.end)) + "</b> (" + (moved ? signed(moved, " working days") : "no change") +
      ").</p>";
  }}
  body.innerHTML = endLine +
    "<p>Remaining work went from " + formatHours(baseRemaining) + " to " + formatHours(s.remaining) + ".</p><ul>" +
    row("new {{noun}}", s.newStories, s.newHours) +
    row("{{noun}} with a larger estimate", s.grew, s.grewHours) +
    row("{{noun}} with a smaller estimate", s.shrank, s.shrankHours) +
    row("{{noun}} no longer in the plan", s.removed, -s.removedHours) +
    "<li><b>" + s.late.length + " " + (s.late.length === 1 ? "story" : "stories") +
    " planned to be done by now but still open</b>: " + formatHours(s.lateHours) + " remaining" +
    storyList(s.late) + "</li></ul>";
}}
// The list of earlier plans. The plan comes from ?compare= in the address, else from the saved
// settings, else from --since.
function initComparePlan() {{
  if (!earlierPlans.length) return;
  document.getElementById("compare-plan-wrap").hidden = false;
  var asked = new URLSearchParams(location.search).get("compare");
  if (asked === "none") comparePlan = null;
  else if (asked && /^\\d{{4}}-\\d{{2}}-\\d{{2}}$/.test(asked)) comparePlan = planOnOrBefore(asked);
  // A saved plan that is no longer in the list compares with none
  else if (typeof savedSettings.compare === "string") {{
    comparePlan = earlierPlans.find(function(plan) {{ return plan.date === savedSettings.compare; }}) || null;
  }}
  else if (defaultComparePlan) comparePlan = planOnOrBefore(defaultComparePlan);
  showComparePlan();
  applyComparison();
}}
// The button is blue and shows the date of the compared plan, or only its icon when no plan is compared
function showComparePlan() {{
  var button = document.getElementById("compare-button");
  button.classList.toggle("active", !!comparePlan);
  document.getElementById("compare-date").textContent = comparePlan ? planDay(comparePlan.date) : "";
  button.title = comparePlan
    ? "Compare with plan: showing the changes since the plan of " + planDay(comparePlan.date) + ". Click to pick another plan or none."
    : "Compare with plan: show the changes since an earlier plan, and its dates as a striped line under the bars";
}}
function planDay(date) {{
  return gantt.date.date_to_str("%j %M %Y")(gantt.date.str_to_date("%Y-%m-%d")(date));
}}
function chooseComparePlan(plan) {{
  closeCompareMenu();
  comparePlan = plan;
  showComparePlan();
  // Keep the choice in the address, so a reload or a shared link shows the same comparison
  try {{
    var url = new URL(location.href);
    url.searchParams.set("compare", plan ? plan.date : "none");
    history.replaceState(null, "", url);
  }} catch (e) {{}}
  applyComparison();
  applyFilters();
}}
// The list has None first, then the earlier plans, newest first
function openCompareMenu() {{
  var menu = document.getElementById("compare-menu");
  menu.innerHTML = "";
  var plans = earlierPlans.slice().sort(function(a, b) {{ return b.date.localeCompare(a.date); }});
  [null].concat(plans).forEach(function(plan) {{
    var item = document.createElement("button");
    item.type = "button";
    item.setAttribute("role", "menuitem");
    item.textContent = plan ? planDay(plan.date) : "None";
    if (plan === comparePlan) item.className = "chosen";
    item.onclick = function() {{ chooseComparePlan(plan); }};
    menu.appendChild(item);
    if (!plan) menu.appendChild(document.createElement("hr"));
  }});
  menu.hidden = false;
  document.getElementById("compare-button").setAttribute("aria-expanded", "true");
  (menu.querySelector(".chosen") || menu.querySelector("button")).focus();
}}
function closeCompareMenu() {{
  document.getElementById("compare-menu").hidden = true;
  document.getElementById("compare-button").setAttribute("aria-expanded", "false");
}}
function toggleCompareMenu() {{
  if (document.getElementById("compare-menu").hidden) openCompareMenu(); else closeCompareMenu();
}}
// A click outside the list or Escape closes it and leaves the comparison as it was
document.addEventListener("mousedown", function(e) {{
  if (!document.getElementById("compare-menu").hidden && !e.target.closest("#compare-plan-wrap")) closeCompareMenu();
}});
document.addEventListener("keydown", function(e) {{
  if (e.key === "Escape" && !document.getElementById("compare-menu").hidden) {{
    closeCompareMenu();
    document.getElementById("compare-button").focus();
  }}
}});
gantt.config.date_format = "%Y-%m-%d %H:%i";
// Bars start and end at any minute, so dhtmlx must not round them to whole days
gantt.config.duration_unit = "minute";
gantt.config.readonly = true;
gantt.config.grid_resize = true;
// The titles of all columns, and the columns after the Story column in their order, from [columns]
var columnTitles = {column_titles_json};
// Two arrows pressed together, and two arrows pulled apart
var collapseIcon = '<svg class="icon" viewBox="0 0 16 16" width="12" height="12" aria-hidden="true">' +
  '<path d="M4.5 2.5 8 6l3.5-3.5"/><path d="M4.5 13.5 8 10l3.5 3.5"/></svg>';
var expandIcon = '<svg class="icon" viewBox="0 0 16 16" width="12" height="12" aria-hidden="true">' +
  '<path d="M4.5 6 8 2.5 11.5 6"/><path d="M4.5 10 8 13.5 11.5 10"/></svg>';
var columnOrder = {column_order_json};
var shortDate = gantt.date.date_to_str("%d %M");
var columnDefs = {{
  status: {{name: "status", align: "left", width: 120}},
  points: {{name: "points", align: "center", width: 70,
    template: function(task) {{
      if (!task.points) return "";
      // Orange like the impl badge when the story is longer in implementation than its estimate
      var over = task.implementation_days != null && task.implementation_days > task.estimate_days;
      return "<span class='badge points-badge " + (over ? "badge-orange points-over" : "badge-green") + "'>" + task.points + "</span>";
    }} }},
  hours: {{name: "hours_estimate", align: "center", width: 70,
    template: function(task) {{ return task.hours_estimate || ""; }} }},
  sprint: {{name: "sprint", align: "center", width: 70,
    template: function(task) {{
      return task.sprint ? "<span title='" + task.sprint_name.replace(/'/g, "&#39;") + "'>" + task.sprint + "</span>" : "";
    }} }},
  assignee: {{name: "assignee", align: "left", width: 120,
    template: function(task) {{ return task.story_key && task.assignee ? escapeText(task.assignee) : ""; }} }},
  due: {{name: "due_date", align: "center", width: 80,
    template: function(task) {{
      return task.due_date ? shortDate(gantt.date.str_to_date("%Y-%m-%d")(task.due_date)) : "";
    }} }},
  start: {{name: "start", align: "center", width: 80,
    template: function(task) {{ return task.start_date && !task.no_bar ? shortDate(task.start_date) : ""; }} }},
  end: {{name: "end", align: "center", width: 80,
    template: function(task) {{ return task.end_date && !task.no_bar ? shortDate(lastDayOf(task.end_date)) : ""; }} }},
  remaining: {{name: "remaining", align: "center", width: 80,
    template: function(task) {{ return task.effort || ""; }} }}
}};
gantt.config.columns = [
  {{name: "text", width: 400, tree: true, resize: true,
    // The buttons sit at the left of the header, above the arrows that open and close each row
    label: "<span class='tree-buttons'>" +
      "<button class='button icon-button' title='Collapse all: close every epic and group' aria-label='Collapse all' " +
      "onclick='setAllOpen(false); event.stopPropagation();'>" + collapseIcon + "</button>" +
      "<button class='button icon-button' title='Expand all: open every epic and group' aria-label='Expand all' " +
      "onclick='setAllOpen(true); event.stopPropagation();'>" + expandIcon + "</button></span>" + columnTitles.story,
    template: function(task) {{
      var image = typeIconImages[task.icon_url];
      var icon = image ? "<img class='type-icon" + (task.is_space ? " space-avatar" : "") + "' src='" + image + "' alt=''>" :
        task.icon ? "<span class='type-icon'>" + task.icon + "</span>" : "";
      // The badges come before the name, so a long name does not hide them
      return icon + (task.badges_html || "") +
        "<span>" + task.text + "</span>";
    }} }}
].concat(columnOrder.map(function(key) {{
  return Object.assign({{label: columnTitles[key], resize: true}}, columnDefs[key]);
}}));
// Shown while a plan is compared
var movedColumn = {{name: "moved", label: columnTitles.moved, align: "center", width: 70, resize: true,
                   template: movedText}};
gantt.templates.tooltip_text = function(start, end, task) {{
  if (!task.text) return "";
  var fmt = gantt.date.date_to_str("%d %M %Y");
  var text = "<b>" + task.text + "</b><br/>" + fmt(start) + " – " + fmt(lastDayOf(end));
  if (task.critical) task.critical_reasons.forEach(function(reason) {{ text += "<br/>Critical path: " + reason; }});
  if (task.roadmap) text += "<br/>No stories yet. The bar shows the start and due date of the epic in Jira.";
  if (task.is_group) text += "<br/>Group: done when all its work is done";
  if (task.external) {{
    text += "<br/>External work: " + task.processing_days +
      " weekdays of processing time (Monday to Friday), without hours of the team";
  }} else if (task.unestimated) {{
    text += task.type === "project" || gantt.hasChild(task.id)
      ? "<br/>Some stories have no estimate in Jira, so the default hours are used for them"
      : "<br/>No estimate in Jira, so the default hours are used";
  }}
  if (task.time_spent) {{
    text += "<br/>Time spent in Jira: " + formatHours(task.time_spent) + " of " + formatHours(task.total_hours) +
      ", so " + Math.round(task.progress * 100) + "% done";
  }}
  if (task.jira_start_date) {{
    text += "<br/>Start date in Jira: " + fmt(gantt.date.str_to_date("%Y-%m-%d")(task.jira_start_date));
  }}
  if (task.due_date) {{
    var due = gantt.date.str_to_date("%Y-%m-%d")(task.due_date);
    text += "<br/>Due: " + fmt(due) + (end > gantt.date.add(due, 1, "day") ? " (planned to end later)" : "");
  }}
  if (!showChanges) return text;
  var since = comparePlan.date;
  if (task.is_new) text += "<br/>New since the plan of " + since;
  if (task.removed && task.parent) text += "<br/>In the plan of " + since + ", no longer in the plan";
  if (task.base_start) {{
    var parse = parseMoment;
    var baseEnd = lastDayOf(parse(task.base_end));
    text += "<br/>Plan of " + since + ": " + fmt(parse(task.base_start)) + " – " + fmt(baseEnd);
    if (task.moved_days) {{
      text += " (<span class='" + (task.moved_days > 0 ? "delta-up" : "delta-down") + "'>" +
        signed(task.moved_days, " working days") + "</span>)";
    }}
    // A story done since that plan: when it finished against that plan, and how long it took against its
    // estimate. Not against the days of that plan, which only has the remaining work of a story in progress.
    if (task.progress >= 1 && task.base_open) {{
      var took = workingDaysBetween(task.start_date, task.end_date);
      var days = function(n) {{ return n === 1 ? "1 working day" : n + " working days"; }};
      text += "<br/>Done " + (task.moved_days < 0 ? days(-task.moved_days) + " earlier than planned"
                              : task.moved_days > 0 ? days(task.moved_days) + " later than planned" : "on the planned day") +
        ". It took " + days(took) + "; its estimate is " + days(task.estimate_days) +
        (task.points ? " (" + task.points + " SP)" : "") + ".";
    }}
  }}
  if (task.hours_delta) text += "<br/>Estimate: " + task.base_total + "h → " + (task.base_total + task.hours_delta) + "h";
  if (task.late) text += "<br/>Planned to be done by now";
  return text;
}};
gantt.config.open_tree_initial_level = 1;
gantt.config.row_height = 32;
gantt.config.bar_height = 24;
gantt.config.fit_tasks = true;
gantt.config.show_progress = true;
// Holidays and days off in the date row of the header. At the day and week levels a day shows a flag on a
// holiday, and the initials of each team member who is off that day. A long absence is one bar across its days.
// At the month and quarter levels a week or month shows a flag when it has a holiday and the initials of the
// team members who are off in it. Only the team members that the Team member filter shows are marked.
var holidayDays = new Set({holidays_json});
var daysOff = {days_off_json};
var WORKLOAD = {workload_json};  // {{member: [[start, end, kind, hours, days]]}}, the pieces of the workload bars
var CAPACITY = {capacity_json};  // {{member: {{"YYYY-MM-DD": available hours}}}}, for the capacity table
var WORKLOAD_END = {workload_end} ? parseMoment({workload_end}) : null;  // the day after workload_until, or null
var DAYS_OFF_BAR_FROM = {header_visuals["days_off_bar_from"]};  // the working days off that make a bar in the date header
var HOLIDAY_ICON = {holiday_icon_json};  // the mark of a holiday in the date header, or "none"
var offByDay = {{}};  // {{"YYYY-MM-DD": [{{member, run}}]}} for the days off of short absences
var barLanes = 0;
daysOff.forEach(function(member) {{
  member.runs.forEach(function(run) {{
    if (run.lane !== null) {{ barLanes = Math.max(barLanes, run.lane + 1); return; }}
    run.days.forEach(function(day) {{ (offByDay[day] = offByDay[day] || []).push({{ member: member, run: run }}); }});
  }});
}});
var TOP_ROW = 24, BAR_LANE = 11;
// Without holiday flags and days off there is nothing to mark, so the date row has only the date
var MARK_ROW = HOLIDAY_ICON !== "none" || daysOff.length > 0;
var DAY_ROW = MARK_ROW ? 34 + barLanes * BAR_LANE : 26;  // date, marks and the bars of long absences
var SUMMARY_ROW = MARK_ROW ? 34 : 26;
var MAX_AVATARS = 3;
var isoDay = gantt.date.date_to_str("%Y-%m-%d");
var shortDay = gantt.date.date_to_str("%d %M");
var parseDay = gantt.date.str_to_date("%Y-%m-%d");
var HOLIDAY_MARKS = {{
  flag: "<svg class='holiday-flag' viewBox='0 0 12 14' width='11' height='13' aria-hidden='true'>" +
    "<path d='M1.5 1v12' stroke='currentColor' stroke-width='1.5' stroke-linecap='round'/>" +
    "<path d='M2.5 1.5h8l-2 3 2 3h-8z' fill='currentColor'/></svg>",
  star: "<svg class='holiday-flag' viewBox='0 0 14 14' width='12' height='12' aria-hidden='true'>" +
    "<path d='M7 1l1.8 3.9 4.2.5-3.1 2.9.8 4.2L7 10.4l-3.7 2.1.8-4.2L1 5.4l4.2-.5z' fill='currentColor'/></svg>",
  calendar: "<svg class='holiday-flag' viewBox='0 0 12 13' width='11' height='12' aria-hidden='true'>" +
    "<rect x='0.75' y='1.75' width='10.5' height='10.5' rx='1.5' fill='#fff' stroke='currentColor' stroke-width='1.5'/>" +
    "<rect x='0.75' y='1.75' width='10.5' height='3' fill='currentColor'/>" +
    "<rect x='4.5' y='7' width='3' height='3' fill='currentColor'/></svg>",
  dot: "<svg class='holiday-flag' viewBox='0 0 10 10' width='8' height='8' aria-hidden='true'>" +
    "<circle cx='5' cy='5' r='4' fill='currentColor'/></svg>",
  text: "<span class='holiday-flag holiday-text'>HOL</span>"
}};
var HOLIDAY_MARK = HOLIDAY_MARKS[HOLIDAY_ICON] || "";
function escapeText(text) {{
  return String(text).replace(/[&<>"']/g, function(c) {{
    return {{"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}}[c];
  }});
}}
function isMemberMarked(member) {{
  return Object.keys(selectedMembers).length === 0 || !!selectedMembers[member.name];
}}
function isWeekend(date) {{
  return !WORKDAYS.has(date.getDay());
}}
function avatarHtml(member) {{
  return "<span class='off-avatar' style='background:" + member.color + "'>" + escapeText(member.initials) + "</span>";
}}
// The avatars of the members, at most MAX_AVATARS and then "+N"
function avatarStack(members) {{
  var shown = members.length > MAX_AVATARS + 1 ? members.slice(0, MAX_AVATARS) : members;
  var html = shown.map(avatarHtml).join("");
  if (shown.length < members.length) html += "<span class='off-avatar off-more'>+" + (members.length - shown.length) + "</span>";
  return html;
}}
// The cell of the date row: the date, a line with the marks and, under it, the bars. tip is the text of the popup.
function markedCell(label, marks, tip, bars) {{
  if (!MARK_ROW) return label;
  return "<div class='marked-cell'><div class='marked-label'>" + label + "</div>" +
    "<div class='marked-marks'" + (tip ? " data-mark-tip='" + escapeText(tip) + "'" : "") + ">" + marks + "</div>" +
    (bars || "") + "</div>";
}}
function runText(member, run) {{
  var n = run.days.length;
  return member.name + ": off " + (run.first === run.last ? shortDay(parseDay(run.first)) :
    shortDay(parseDay(run.first)) + " to " + shortDay(parseDay(run.last))) + " (" + n + " working day" + (n === 1 ? "" : "s") + ")";
}}
// The bars of the long absences that go over this day. The initials are on the first day and on each Monday.
function dayBars(date, key) {{
  var html = "";
  daysOff.forEach(function(member) {{
    if (!isMemberMarked(member)) return;
    member.runs.forEach(function(run) {{
      if (run.lane === null || key < run.first || key > run.last) return;
      var cls = "off-bar" + (key === run.first ? " bar-first" : "") + (key === run.last ? " bar-last" : "");
      var label = key === run.first || date.getDay() === 1 ? escapeText(member.initials) : "";
      html += "<div class='" + cls + "' style='background:" + member.color + ";bottom:" + (2 + run.lane * BAR_LANE) + "px'" +
        " data-mark-tip='" + escapeText(runText(member, run)) + "'>" + label + "</div>";
    }});
  }});
  return html;
}}
// A weekend or a holiday in the date row is grey, as in the timeline under it
function holidayCellClass(date) {{
  return isWeekend(date) || holidayDays.has(isoDay(date)) ? "weekend" : "";
}}
function dayCell(format) {{
  var label = gantt.date.date_to_str(format);
  return function(date) {{
    var key = isoDay(date);
    var marks = "", tip = "";
    if (holidayDays.has(key) && !isWeekend(date)) {{
      if (HOLIDAY_ICON !== "none") {{
        marks = HOLIDAY_MARK;
        tip = "Holiday";
      }}
    }} else {{
      var members = (offByDay[key] || []).filter(function(off) {{ return isMemberMarked(off.member); }});
      marks = avatarStack(members.map(function(off) {{ return off.member; }}));
      tip = members.map(function(off) {{ return runText(off.member, off.run); }}).join("\\n");
    }}
    return markedCell(label(date), marks, tip, dayBars(date, key));
  }};
}}
// The cell of a week or month: a flag with the number of holidays, and the members with days off in it
function summaryCell(format, unit) {{
  var label = gantt.date.date_to_str(format);
  return function(date) {{
    var end = gantt.date.add(date, 1, unit);
    var holidays = [], offDays = {{}};
    for (var d = new Date(date); d < end; d = gantt.date.add(d, 1, "day")) {{
      var key = isoDay(d);
      if (holidayDays.has(key) && !isWeekend(d)) holidays.push(shortDay(d));
    }}
    // Per member the number of days off in this week or month, and the periods they are in, cut to it
    var from = isoDay(date), to = isoDay(gantt.date.add(end, -1, "day"));
    var offPeriods = {{}};
    daysOff.forEach(function(member) {{
      if (!isMemberMarked(member)) return;
      member.runs.forEach(function(run) {{
        var days = run.days.filter(function(day) {{ return day >= from && day <= to; }});
        if (!days.length) return;
        offDays[member.name] = (offDays[member.name] || 0) + days.length;
        var first = shortDay(parseDay(days[0])), last = shortDay(parseDay(days[days.length - 1]));
        (offPeriods[member.name] = offPeriods[member.name] || []).push(first === last ? first : first + " to " + last);
      }});
    }});
    var members = daysOff.filter(function(member) {{ return offDays[member.name]; }});
    var marks = "", tips = [];
    if (holidays.length && HOLIDAY_ICON !== "none") {{
      marks += HOLIDAY_MARK + (holidays.length > 1 ? "<span class='holiday-count'>" + holidays.length + "</span>" : "");
      tips.push((holidays.length > 1 ? "Holidays: " : "Holiday: ") + holidays.join(", "));
    }}
    marks += avatarStack(members);
    members.forEach(function(member) {{
      var n = offDays[member.name];
      tips.push(member.name + ": " + n + " day" + (n === 1 ? "" : "s") + " off (" + offPeriods[member.name].join(", ") + ")");
    }});
    return markedCell(label(date), marks, tips.join("\\n"));
  }};
}}
gantt.ext.zoom.init({{
  levels: [
    {{
      name: "day",
      scale_height: DAY_ROW,
      min_column_width: 80,
      scales: [{{ unit: "day", step: 1, format: dayCell("%d %M"), sticky: false, css: holidayCellClass }}]
    }},
    {{
      name: "week",
      scale_height: TOP_ROW + DAY_ROW,
      min_column_width: 50,
      scales: [
        {{ unit: "week", step: 1, format: "Week %W" }},
        {{ unit: "day", step: 1, format: dayCell("%j %D"), sticky: false, css: holidayCellClass }}
      ]
    }},
    {{
      name: "month",
      scale_height: TOP_ROW + SUMMARY_ROW,
      min_column_width: 120,
      scales: [
        {{ unit: "month", step: 1, format: "%F %Y" }},
        {{ unit: "week", step: 1, format: summaryCell("W%W", "week"), sticky: false }}
      ]
    }},
    {{
      name: "quarter",
      scale_height: TOP_ROW + SUMMARY_ROW,
      min_column_width: 90,
      scales: [
        {{ unit: "year", step: 1, format: "%Y" }},
        {{ unit: "month", step: 1, format: summaryCell("%M", "month"), sticky: false }}
      ]
    }}
  ]
}});
gantt.ext.zoom.setLevel("week"); // initial level before fit
// Open or close every epic, so the chart shows all stories or only the epics.
// The spaces stay open, so their epics stay in sight.
function setAllOpen(open) {{
  gantt.batchUpdate(function() {{
    gantt.eachTask(function(task) {{
      if (!gantt.hasChild(task.id)) return;
      if (open || task.is_space) gantt.open(task.id);
      else gantt.close(task.id);
    }});
  }});
}}
function setZoom(level) {{
  gantt.ext.zoom.setLevel(level);
  makeLabelRoom(false);
  // Fit All and a date range pick a level themselves, but their own button is the one to mark
  var active = isDateFiltering() ? "filtered" : chosenZoom || "fit all";
  document.querySelectorAll("#toolbar .zoom-buttons .button").forEach(function(b) {{
    b.classList.toggle("active", b.textContent.toLowerCase() === active);
  }});
}}
var LABEL_ROOM = 300;  // pixels after the last bar, for the text next to it such as the assignee and the end date
// Sets the end of the timeline LABEL_ROOM pixels after the last shown bar, at the current scale. With onlyGrow,
// the end does not move earlier. Returns true when the end moved.
function makeLabelRoom(onlyGrow) {{
  var project = shownDates();
  if (!project.end_date) return false;
  // A To date ends the timeline there: no room after it, but wider columns to fill the chart
  if (dateTo) {{
    var count = gantt.getScale().count;
    var fill = Math.floor(gantt.$task.offsetWidth / Math.max(1, count));
    if (fill <= gantt.config.min_column_width) return false;
    gantt.config.min_column_width = fill;
    gantt.render();
    return true;
  }}
  var start = gantt.config.start_date;
  var barsMs = gantt.date.add(project.end_date, 1, "day") - start;
  var scale = gantt.getScale();
  var columnMs = gantt.date.add(start, scale.step || 1, scale.unit) - start;
  var pixelsPerMs = gantt.config.min_column_width / columnMs;
  var area = gantt.$task.offsetWidth;
  var totalMs = barsMs + LABEL_ROOM / pixelsPerMs;
  // A timeline narrower than the chart gets wider columns, so keep LABEL_ROOM pixels of the chart width free
  if (totalMs * pixelsPerMs < area && area > LABEL_ROOM) totalMs = barsMs * area / (area - LABEL_ROOM);
  var end = new Date(start.getTime() + totalMs);
  // The workload section runs to the day after workload_until, which can be after the last bar
  if (WORKLOAD_END && end < WORKLOAD_END) end = WORKLOAD_END;
  if (onlyGrow && end <= gantt.config.end_date) return false;
  if (Math.abs(end - gantt.config.end_date) < 3600 * 1000) return false;
  gantt.config.end_date = end;
  gantt.render();
  // dhtmlx rounds the timeline out to whole columns, which can make stretched columns narrower than computed
  var barsEnd = new Date(start.getTime() + barsMs);
  for (var i = 0; i < 2; i++) {{
    var missing = LABEL_ROOM - (gantt.getScale().full_width - gantt.posFromDate(barsEnd));
    if (missing < 1) break;
    var msPerPixel = (gantt.config.end_date - start) / gantt.posFromDate(gantt.config.end_date);
    gantt.config.end_date = new Date(gantt.config.end_date.getTime() + missing * msPerPixel);
    gantt.render();
  }}
  return true;
}}
var chosenZoom = null;  // the level picked with a zoom button, or null to fit the chart to the shown stories
// The toolbar and team member settings in the local storage of the browser, per Jira project, or per
// page address when the project is not known
var SETTINGS_KEY = {settings_key_json} || "jira-smurf:" + location.pathname;
var savedSettings = {{}};
var settingsRestored = false;  // false while the page starts, so the first redraws do not overwrite the settings
function saveSettings() {{
  if (!settingsRestored) return;
  var compareWrap = document.getElementById("compare-plan-wrap");
  var settings = {{
    zoom: chosenZoom,
    showDone: document.getElementById("show-done").checked,
    dateFrom: rangeFrom,
    dateTo: rangeTo,
    ranges: dateRanges,
    critical: document.getElementById("show-critical").checked,
    members: Object.keys(selectedMembers),
    sections: {{}},
  }};
  document.querySelectorAll("details.section[id]").forEach(function(section) {{
    settings.sections[section.id] = section.open;
  }});
  if (!compareWrap.hidden) settings.compare = comparePlan ? comparePlan.date : "";
  try {{ localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings)); }} catch (e) {{}}
}}
// Sets the controls to the saved settings. A browser that blocks local storage keeps the defaults.
function restoreSettings() {{
  try {{ savedSettings = JSON.parse(localStorage.getItem(SETTINGS_KEY)) || {{}}; }} catch (e) {{ savedSettings = {{}}; }}
  if (typeof savedSettings !== "object") savedSettings = {{}};
  if (["day", "week", "month", "quarter"].indexOf(savedSettings.zoom) === -1) savedSettings.zoom = null;
  if (typeof savedSettings.showDone === "boolean") {{
    document.getElementById("show-done").checked = savedSettings.showDone;
  }}
  if (typeof savedSettings.critical === "boolean") {{
    document.getElementById("show-critical").checked = savedSettings.critical;
    showCritical = savedSettings.critical;
  }}
  // The Filtered button is hidden without show_date_filter, and then the saved ranges do not apply
  if (!document.getElementById("range-button").hidden) {{
    (Array.isArray(savedSettings.ranges) ? savedSettings.ranges : []).forEach(function(range) {{
      if (!range || !(isDay(range.from) || range.from === "") || !(isDay(range.to) || range.to === "")) return;
      if (range.from || range.to) dateRanges.push({{from: range.from, to: range.to}});
    }});
    var from = isDay(savedSettings.dateFrom) ? savedSettings.dateFrom : "";
    var to = isDay(savedSettings.dateTo) ? savedSettings.dateTo : "";
    if (from || to) {{
      if (!dateRanges.some(function(r) {{ return r.from === from && r.to === to; }})) dateRanges.push({{from: from, to: to}});
      setDateRange(from, to);
    }}
    sortRanges();
  }}
  (Array.isArray(savedSettings.members) ? savedSettings.members : []).forEach(function(name) {{
    if (typeof name === "string") selectedMembers[name] = true;
  }});
  var sections = savedSettings.sections && typeof savedSettings.sections === "object" ? savedSettings.sections : {{}};
  document.querySelectorAll("details.section[id]").forEach(function(section) {{
    if (typeof sections[section.id] === "boolean") section.open = sections[section.id];
  }});
}}
// The toggle event of a section does not bubble, so it is caught on the way down
document.addEventListener("toggle", function(e) {{
  if (e.target.matches && e.target.matches("details.section[id]")) saveSettings();
}}, true);
function chooseZoom(level) {{
  chosenZoom = level;
  // Another zoom button ends the date range
  if (isDateFiltering()) {{
    setDateRange("", "");
    applyFilters();
  }}
  saveSettings();
  if (!level) return zoomToFit();
  // Keep the date at the left edge of the view, so the shown work stays in sight. dhtmlx keeps the
  // date in the middle, which after zooming in from a long view can be far past the work.
  var leftDate = gantt.dateFromPos(gantt.getScrollState().x);
  setZoom(level);
  gantt.scrollTo(gantt.posFromDate(leftDate), null);
}}
var hideDone = false;
var selectedMembers = {{}};  // {{assignee: true}} for the team members whose stories are shown; empty shows all
var memberCounts = {{}};  // {{assignee: count element}} in the badges
var epicDates = {{}};  // {{epicId: {{start_date, end_date}}}} with the dates from all stories
var epicTotals = {{}};  // {{epicId: {{effort, points}}}} with the totals of all stories
var dateFrom = null;  // the first day of the date filter, or null
var dateTo = null;    // the day after the last day of the date filter, or null
function isDateFiltering() {{
  return !!(dateFrom || dateTo);
}}
function isFiltering() {{
  return hideDone || isDateFiltering() || Object.keys(selectedMembers).length > 0;
}}
// Whether a bar has time in the dates of the date filter
function isInDateRange(task) {{
  if (dateFrom && task.end_date <= dateFrom) return false;
  if (dateTo && task.start_date >= dateTo) return false;
  return true;
}}
// Whether the done and date filters show a story, apart from the team member filter.
function passesDoneAndDate(task) {{
  if (hideDone && task.progress >= 1) return false;
  return !isDateFiltering() || isInDateRange(task);
}}
function isStoryShown(task) {{
  if (!passesDoneAndDate(task)) return false;
  return Object.keys(selectedMembers).length === 0 || !!selectedMembers[task.assignee];
}}
var rangeFrom = "", rangeTo = "";  // the chosen date range as YYYY-MM-DD, or "" for an open end
var dateRanges = [];  // [{{from, to}}, ...]: the saved date ranges, as YYYY-MM-DD or "" for an open end
var parseDay = gantt.date.str_to_date("%Y-%m-%d");
var rangeDay = gantt.date.date_to_str("%j %M %Y");
function isDay(value) {{
  return typeof value === "string" && /^\\d{{4}}-\\d{{2}}-\\d{{2}}$/.test(value);
}}
function setDateRange(from, to) {{
  rangeFrom = from;
  rangeTo = to;
  dateFrom = from ? parseDay(from) : null;
  dateTo = to ? gantt.date.add(parseDay(to), 1, "day") : null;
}}
function rangeText(range) {{
  if (range.from && range.to) return rangeDay(parseDay(range.from)) + " – " + rangeDay(parseDay(range.to));
  return range.from ? "From " + rangeDay(parseDay(range.from)) : "Until " + rangeDay(parseDay(range.to));
}}
// The range as words, such as "1 Dec 2026 to 31 Dec 2026", "from 1 Jan 2027" or "until 31 Jan 2027"
function periodText(from, to) {{
  if (from && to) return rangeDay(parseDay(from)) + " to " + rangeDay(parseDay(to));
  return from ? "from " + rangeDay(parseDay(from)) : "until " + rangeDay(parseDay(to));
}}
function isChosenRange(range) {{
  return isDateFiltering() && range.from === rangeFrom && range.to === rangeTo;
}}
// Shows the stories of the range and fits the timeline to them
function chooseRange(range) {{
  closeRangeMenu();
  chosenZoom = null;
  setDateRange(range.from, range.to);
  applyFilters();
}}
function renderRangeMenu() {{
  var list = document.getElementById("range-list");
  list.innerHTML = "";
  if (!dateRanges.length) {{
    var empty = document.createElement("span");
    empty.className = "note";
    empty.textContent = "No saved ranges yet";
    list.appendChild(empty);
  }}
  dateRanges.forEach(function(range, i) {{
    var row = document.createElement("div");
    row.className = "range-row" + (isChosenRange(range) ? " active" : "");
    var pick = document.createElement("button");
    pick.type = "button";
    pick.className = "range-pick";
    pick.textContent = rangeText(range);
    pick.onclick = function() {{ chooseRange(range); }};
    var remove = document.createElement("button");
    remove.type = "button";
    remove.className = "range-remove";
    remove.innerHTML = "&times;";
    remove.title = "Delete this range";
    remove.setAttribute("aria-label", "Delete " + rangeText(range));
    remove.onclick = function() {{
      // Deleting the chosen range shows all dates again, fitted
      if (isChosenRange(range)) {{
        setDateRange("", "");
        applyFilters();
      }}
      dateRanges.splice(i, 1);
      saveSettings();
      renderRangeMenu();
    }};
    row.appendChild(pick);
    row.appendChild(remove);
    list.appendChild(row);
  }});
}}
function addRange(event) {{
  event.preventDefault();
  var from = document.getElementById("range-from").value;
  var to = document.getElementById("range-to").value;
  document.getElementById("range-error").hidden = !!(from || to);
  if (!from && !to) return;
  if (from && to && from > to) {{ var swap = from; from = to; to = swap; }}
  var range = dateRanges.find(function(r) {{ return r.from === from && r.to === to; }});
  if (!range) {{
    range = {{from: from, to: to}};
    dateRanges.push(range);
    sortRanges();
  }}
  document.getElementById("range-from").value = "";
  document.getElementById("range-to").value = "";
  chooseRange(range);
}}
// Ranges without a From date first, then by From date and To date
function sortRanges() {{
  dateRanges.sort(function(a, b) {{
    return a.from.localeCompare(b.from) || (a.to || "9999").localeCompare(b.to || "9999");
  }});
}}
function openRangeMenu() {{
  var menu = document.getElementById("range-menu");
  var button = document.getElementById("range-button");
  renderRangeMenu();
  document.getElementById("range-error").hidden = true;
  menu.hidden = false;
  var toolbar = document.getElementById("toolbar").getBoundingClientRect();
  var at = button.getBoundingClientRect();
  menu.style.left = Math.max(0, Math.min(at.left - toolbar.left, toolbar.width - menu.offsetWidth)) + "px";
  menu.style.top = (at.bottom - toolbar.top + 4) + "px";
  button.setAttribute("aria-expanded", "true");
  var first = menu.querySelector(".range-pick") || document.getElementById("range-from");
  first.focus();
}}
function closeRangeMenu() {{
  document.getElementById("range-menu").hidden = true;
  document.getElementById("range-button").setAttribute("aria-expanded", "false");
}}
function toggleRangeMenu() {{
  if (document.getElementById("range-menu").hidden) openRangeMenu(); else closeRangeMenu();
}}
// A click outside the menu or Escape closes it and leaves the chart as it was
document.addEventListener("mousedown", function(e) {{
  var menu = document.getElementById("range-menu");
  if (!menu.hidden && !menu.contains(e.target) && !e.target.closest("#range-button")) closeRangeMenu();
}});
document.addEventListener("keydown", function(e) {{
  if (e.key === "Escape" && !document.getElementById("range-menu").hidden) {{
    closeRangeMenu();
    document.getElementById("range-button").focus();
  }}
}});
function isTaskShown(task) {{
  if (task.removed) return showChanges && !!task.in_compare;
  // A search shows its matches and their epics, also when a filter hides them
  if (searchVisibleIds[task.id]) return true;
  return isTaskShownByFilters(task);
}}
// Whether the filters show a story or epic that is still in the plan, apart from a search.
function isTaskShownByFilters(task) {{
  if (!isFiltering()) return true;
  // An epic without stories has no team member
  if (task.roadmap) return Object.keys(selectedMembers).length === 0 && (!isDateFiltering() || isInDateRange(task));
  // A space is shown while one of its epics is
  if (task.is_space) return gantt.getChildren(task.id).some(function(id) {{
    return isTaskShownByFilters(gantt.getTask(id));
  }});
  if (gantt.hasChild(task.id)) return !!shownStoryDates(task.id);
  return isStoryShown(task);
}}
// Earliest start and latest end of the stories of an epic that pass the filters, or null.
function shownStoryDates(epicId) {{
  var start = null, end = null;
  gantt.eachTask(function(child) {{
    if (child.is_epic || !isStoryShown(child)) return;
    if (!start || child.start_date < start) start = child.start_date;
    if (!end || child.end_date > end) end = child.end_date;
  }}, epicId);
  return start ? {{ start_date: start, end_date: end }} : null;
}}
// Earliest start and latest end of the epics of a space that pass the filters, or null.
function shownEpicDates(spaceId) {{
  var start = null, end = null;
  gantt.getChildren(spaceId).forEach(function(id) {{
    var epic = gantt.getTask(id);
    if (!isTaskShownByFilters(epic)) return;
    if (!start || epic.start_date < start) start = epic.start_date;
    if (!end || epic.end_date > end) end = epic.end_date;
  }});
  return start ? {{ start_date: start, end_date: end }} : null;
}}
gantt.attachEvent("onBeforeTaskDisplay", function(id, task) {{
  return isTaskShown(task);
}});
// A click on an epic in the Story column opens or closes it, instead of selecting it and scrolling to its bar.
// The arrow in front of the epic does this already, so a click on the arrow is left to dhtmlx.
gantt.attachEvent("onTaskClick", function(id, e) {{
  var target = e && e.target;
  if (!target || !target.closest(".gantt_grid_data") || target.closest(".gantt_tree_icon")) return true;
  if (!gantt.hasChild(id)) return true;
  if (gantt.getTask(id).$open) gantt.close(id);
  else gantt.open(id);
  return false;
}});
// Remaining hours and points of the stories of an epic or space that pass the filters.
// The hours get a "?" when one of those stories has no estimate.
function shownStoryTotals(epicId) {{
  var hours = 0, points = 0, guess = false;
  gantt.eachTask(function(child) {{
    if (child.is_epic || !isStoryShown(child)) return;
    hours += child.hours || 0;
    points += child.points_value || 0;
    if (child.unestimated) guess = true;
  }}, epicId);
  return {{
    effort: Math.round(hours * 10) / 10 + "h" + (guess ? "?" : ""),
    points: points ? String(Math.round(points * 100) / 100) : "",
  }};
}}
// Show in each badge the number of stories of that member that pass the done and date filters.
function updateMemberCounts() {{
  var counts = {{}};
  gantt.eachTask(function(task) {{
    if (!task.assignee || !passesDoneAndDate(task)) return;
    counts[task.assignee] = (counts[task.assignee] || 0) + 1;
  }});
  Object.keys(memberCounts).forEach(function(name) {{
    memberCounts[name].textContent = counts[name] || 0;
  }});
}}
// One badge per assignee of the stories, "Unassigned" last. A click selects or deselects that member.
function buildMemberFilter() {{
  var counts = {{}};
  gantt.eachTask(function(task) {{
    if (task.assignee) counts[task.assignee] = (counts[task.assignee] || 0) + 1;
  }});
  // "External" and then "Unassigned" come last
  function rank(name) {{ return ["External", "Unassigned"].indexOf(name) + 1; }}
  var names = Object.keys(counts).sort(function(a, b) {{
    return rank(a) - rank(b) || a.localeCompare(b);
  }});
  Object.keys(selectedMembers).forEach(function(name) {{
    if (names.indexOf(name) === -1) delete selectedMembers[name];
  }});
  var bar = document.getElementById("member-filter");
  var label = document.createElement("span");
  label.className = "note";
  label.textContent = "Team member:";
  bar.appendChild(label);
  names.forEach(function(name) {{
    var badge = document.createElement("button");
    badge.className = "button pill member-badge";
    badge.textContent = name;
    var count = document.createElement("span");
    count.className = "count";
    memberCounts[name] = count;
    badge.appendChild(count);
    badge.classList.toggle("active", !!selectedMembers[name]);
    badge.onclick = function() {{
      if (selectedMembers[name]) delete selectedMembers[name]; else selectedMembers[name] = true;
      badge.classList.toggle("active", !!selectedMembers[name]);
      applyFilters();
    }};
    bar.appendChild(badge);
  }});
  var clear = document.createElement("button");
  clear.id = "member-clear";
  clear.className = "link-button";
  clear.textContent = "Show all";
  clear.onclick = function() {{
    selectedMembers = {{}};
    bar.querySelectorAll(".member-badge").forEach(function(b) {{ b.classList.remove("active"); }});
    applyFilters();
  }};
  bar.appendChild(clear);
}}
var showCritical = false;
function toggleCritical() {{
  showCritical = document.getElementById("show-critical").checked;
  saveSettings();
  gantt.render();
}}
function applyFilters() {{
  hideDone = !document.getElementById("show-done").checked;
  saveSettings();
  document.getElementById("range-button").title = isDateFiltering()
    ? "Showing " + rangeText({{from: rangeFrom, to: rangeTo}}) + ". Click to pick another range."
    : "Show only the stories planned or done in a date range";
  var budgetBlock = document.getElementById("budget");
  if (budgetBlock) {{
    var shownCards = 0;
    budgetBlock.querySelectorAll(".budget-card").forEach(function(card) {{
      card.hidden = hideDone && card.dataset.active !== "1";
      if (!card.hidden) shownCards++;
    }});
    budgetBlock.hidden = shownCards === 0;
  }}
  document.getElementById("member-clear").style.display = Object.keys(selectedMembers).length ? "" : "none";
  // The epics first, as a space takes its dates from them
  gantt.eachTask(function(task) {{
    if (!task.is_epic || task.removed || task.roadmap) return;
    if (!epicDates[task.id]) epicDates[task.id] = {{ start_date: task.start_date, end_date: task.end_date }};
    var dates = isFiltering() ? shownStoryDates(task.id) : null;
    // A "project" task takes its dates from all its children, so use a plain task while stories are hidden.
    task.type = dates ? "task" : "project";
    task.start_date = (dates || epicDates[task.id]).start_date;
    task.end_date = (dates || epicDates[task.id]).end_date;
    // The totals of the epic row count only the stories that are shown
    if (!epicTotals[task.id]) epicTotals[task.id] = {{ effort: task.effort, points: task.points }};
    var totals = isFiltering() ? shownStoryTotals(task.id) : epicTotals[task.id];
    task.effort = totals.effort;
    task.points = totals.points;
  }});
  gantt.eachTask(function(task) {{
    if (!task.is_space) return;
    if (!epicDates[task.id]) epicDates[task.id] = {{ start_date: task.start_date, end_date: task.end_date }};
    var dates = isFiltering() ? shownEpicDates(task.id) : null;
    task.type = dates ? "task" : "project";
    task.start_date = (dates || epicDates[task.id]).start_date;
    task.end_date = (dates || epicDates[task.id]).end_date;
    if (!epicTotals[task.id]) epicTotals[task.id] = {{ effort: task.effort, points: task.points }};
    var totals = isFiltering() ? shownStoryTotals(task.id) : epicTotals[task.id];
    task.effort = totals.effort;
    task.points = totals.points;
  }});
  compareGroups();
  updateMemberCounts();
  showShownDates();
}}
// Keep the timeline at the chosen zoom level, or fit it to the shown stories when no level is chosen
function showShownDates() {{
  if (!chosenZoom) {{
    zoomToFit();
    gantt.render();
    return;
  }}
  // Keep the timeline and the day at its left edge. The timeline only grows, so stories that
  // the filter shows again, such as done stories, are on it.
  var leftDate = gantt.dateFromPos(gantt.getScrollState().x);
  growTimeline();
  gantt.render();
  gantt.scrollTo(gantt.posFromDate(leftDate), null);
}}
function shownDates() {{
  var start = null, end = null;
  gantt.eachTask(function(task) {{
    // Stories that left the plan have old dates, so they do not count for the shown range
    if (!isTaskShown(task) || task.removed) return;
    if (!start || task.start_date < start) start = task.start_date;
    if (!end || task.end_date > end) end = task.end_date;
  }});
  // The date filter cuts the range to its dates, so bars that run past them do not widen the timeline
  if (start && dateFrom && start < dateFrom) start = dateFrom;
  if (end && dateTo) {{
    var lastDay = gantt.date.add(dateTo, -1, "day");
    if (end > lastDay) end = lastDay;
  }}
  return {{ start_date: start, end_date: end }};
}}
// Scrolls the timeline so that the current day is in the middle, and grows the timeline when it does not reach that day.
function scrollToToday() {{
  var today = gantt.date.day_start(nowMoment);
  // The marker goes at a quarter of the view from the left, so most of the view shows the future
  var before = gantt.$task.offsetWidth / 4;
  var after = gantt.$task.offsetWidth - before;
  // A timeline that does not reach the marker grows past it, so the marker can scroll to that place
  if (today < gantt.config.start_date || today >= gantt.config.end_date) {{
    var dayWidth = gantt.posFromDate(gantt.date.add(gantt.config.start_date, 1, "day")) -
      gantt.posFromDate(gantt.config.start_date);
    if (today < gantt.config.start_date) {{
      gantt.config.start_date = gantt.date.add(today, -Math.ceil(before / dayWidth), "day");
    }} else {{
      gantt.config.end_date = gantt.date.add(today, Math.ceil(after / dayWidth) + 1, "day");
    }}
    gantt.render();
  }}
  gantt.scrollTo(Math.max(0, gantt.posFromDate(nowMoment) - before), null);
}}
function zoomToFit() {{
  var project = shownDates();
  if (!project.start_date || !project.end_date) return;
  gantt.config.start_date = project.start_date;
  gantt.config.end_date = gantt.date.add(project.end_date, 1, "day");
  // Draw the shown rows first: their number decides whether the timeline has a vertical scrollbar
  gantt.render();
  var areaWidth = gantt.$task.offsetWidth;
  // The bars must fit in the space left after the text next to them
  var barsWidth = areaWidth - LABEL_ROOM;
  var levels = ["day", "week", "month", "quarter"];
  // Pick the most detailed level that fits, trying "day" first
  var best = "quarter";
  for (var i = 0; i < levels.length; i++) {{
    gantt.ext.zoom.setLevel(levels[i]);
    var cols = gantt.getScale().count;
    var minWidth = gantt.config.min_column_width || 50;
    if (cols * minWidth <= barsWidth) {{
      best = levels[i];
      break;
    }}
  }}
  setZoom(best);
  // A long range does not fit even at the widest level, so make its columns narrower
  for (var round = 0; round < 3; round++) {{
    var count = gantt.getScale().count;
    if (count * gantt.config.min_column_width <= areaWidth) break;
    gantt.config.min_column_width = Math.max(20, Math.floor(areaWidth / count));
    gantt.render();
    makeLabelRoom(false);
  }}
}}
var searchTerm = "";
var searchMatchIds = {{}};      // {{taskId: true}} for tasks whose own text matches
var searchVisibleIds = {{}};    // {{taskId: true}} for matches + their ancestors (kept un-dimmed)
function endsAfterDueDate(task) {{
  if (!task.due_date) return false;
  var dayAfterDue = gantt.date.add(gantt.date.str_to_date("%Y-%m-%d")(task.due_date), 1, "day");
  return task.end_date > dayAfterDue;
}}
function changeBarClass(task) {{
  if (!showChanges) return "";
  if (task.removed) return " change-removed";
  return task.late ? " change-late" : "";
}}
function changeRowClass(task) {{
  if (!showChanges) return "";
  if (task.removed && task.parent) return "change-removed-row";
  return task.is_new ? "change-new-row" : "";
}}
function joinClasses() {{
  return Array.prototype.filter.call(arguments, Boolean).join(" ");
}}
// True when a story under the epic or space is on the critical path
function hasCriticalStory(task) {{
  var found = false;
  gantt.eachTask(function(child) {{ if (child.is_story && child.critical) found = true; }}, task.id);
  return found;
}}
// True when the critical path is shown and the row is not on it: a story off the path, or an epic or
// space without a story on it
function isCriticalDim(task) {{
  if (!showCritical) return false;
  if (task.is_story) return !task.critical;
  return (task.is_epic || task.is_space) && !hasCriticalStory(task);
}}
gantt.templates.task_class = function(start, end, task) {{
  // Red for ending after the due date wins over yellow for being behind the baseline
  var pastDueDate = !task.removed && task.progress < 1 && endsAfterDueDate(task);
  var base = (task.progress >= 1 ? "clickable-task task-done" : "clickable-task") +
    (pastDueDate ? " due-late" : changeBarClass(task)) +
    (task.roadmap ? " roadmap-epic" : "") + (task.no_bar ? " no-bar" : "") + (task.is_space ? " space-bar" : "") +
    (task.external ? " external-task" : "");
  // A story on the critical path is outlined, and so is the epic it belongs to
  if (showCritical && (task.is_story ? task.critical : task.is_epic && hasCriticalStory(task))) base += " critical";
  if (isCriticalDim(task)) base += " critical-dim";
  if (!searchTerm || searchVisibleIds[task.id]) return base;
  return base + " search-dim";
}};
var statusClasses = {status_classes_json};  // {{lowercase status: CSS class}} for the row background
function statusRowClass(task) {{
  return statusClasses[(task.status || "").toLowerCase()] || "";
}}
function epicRowClass(task) {{
  // Not task.type: the filters turn an epic into a plain task while some of its stories are hidden
  return task.is_epic ? "epic-row" : task.is_space ? "space-row" : "";
}}
gantt.templates.task_row_class = function(start, end, task) {{
  return joinClasses(epicRowClass(task), statusRowClass(task), changeRowClass(task),
    searchTerm && searchMatchIds[task.id] ? "search-match-row" : "");
}};
gantt.templates.grid_row_class = function(start, end, task) {{
  var base = joinClasses(epicRowClass(task), task.progress >= 1 ? "task-done-row" : "",
    statusRowClass(task), changeRowClass(task), task.stripe_class || "", isCriticalDim(task) ? "critical-dim-row" : "");
  if (!searchTerm) return base;
  if (searchMatchIds[task.id]) return (base + " search-match-row").trim();
  if (searchVisibleIds[task.id]) return base;
  return (base + " search-dim-row").trim();
}};
function onSearchInput() {{
  var raw = document.getElementById("search-input").value.trim().toLowerCase();
  searchTerm = raw;
  document.getElementById("search-input").classList.toggle("searching", !!raw);
  searchMatchIds = {{}};
  searchVisibleIds = {{}};
  var countEl = document.getElementById("search-count");
  if (!raw) {{
    countEl.textContent = "";
    gantt.refreshData();
    return;
  }}
  var firstMatchId = null;
  var matchCount = 0;
  var hiddenCount = 0;
  var opened = {{}};
  // Each gantt.open() redraws the chart, so open the epics of all matches in one batch
  gantt.batchUpdate(function() {{
    gantt.eachTask(function(task) {{
      if (task.$search_text === undefined) {{
        task.$search_text = ((task.text || "") + " " + (task.story_key || "") + " " +
          (task.badges_text || "")).toLowerCase();
      }}
      if (task.$search_text.indexOf(raw) === -1) return;
      searchMatchIds[task.id] = true;
      searchVisibleIds[task.id] = true;
      matchCount++;
      if (!task.removed && !isTaskShownByFilters(task)) hiddenCount++;
      if (firstMatchId === null) firstMatchId = task.id;
      var p = gantt.getParent(task.id);
      while (p && p !== gantt.config.root_id && !opened[p]) {{
        opened[p] = true;
        searchVisibleIds[p] = true;
        gantt.open(p);
        p = gantt.getParent(p);
      }}
    }});
  }});
  countEl.textContent = (matchCount === 1 ? "1 match" : matchCount + " matches") +
    (hiddenCount ? " (" + hiddenCount + " hidden by filters)" : "");
  gantt.refreshData();
  // A match that a filter hides can be outside the timeline, for example a done story
  if (hiddenCount && growTimeline()) gantt.render();
  if (firstMatchId !== null) gantt.showTask(firstMatchId);
}}
// Make the timeline as wide as the shown stories, without making it smaller. Return true when it grew.
function growTimeline() {{
  var project = shownDates();
  var grown = false;
  if (project.start_date && project.start_date < gantt.config.start_date) {{
    gantt.config.start_date = project.start_date;
    grown = true;
  }}
  if (project.end_date) {{
    var end = gantt.date.add(project.end_date, 1, "day");
    if (end > gantt.config.end_date) {{
      gantt.config.end_date = end;
      grown = true;
    }}
  }}
  if (grown) gantt.render();
  if (makeLabelRoom(true)) grown = true;
  return grown;
}}
// Search when the typing pauses, not on every key
var searchTimer = null;
function onSearchTyping() {{
  clearTimeout(searchTimer);
  searchTimer = setTimeout(onSearchInput, 150);
}}
gantt.templates.task_text = function(start, end, task) {{
  if (task.removed || task.roadmap) return task.text;
  return task.text + " " + Math.round(task.progress * 100) + "%";
}};
gantt.templates.rightside_text = function(start, end, task) {{
  var parts = [];
  if (task.assignee) {{
    var name = task.assignee;
    if (task.auto_assigned) {{
      name += " <span class='badge badge-blue auto-badge' title='Not assigned in Jira: the planner picked the team member who is free first'>auto</span>";
    }}
    parts.push(name);
  }}
  if (task.age_days !== null && task.age_days !== undefined) {{
    var created = gantt.date.date_to_str("%d %M %Y")(gantt.date.str_to_date("%Y-%m-%d")(task.created));
    var days = task.age_days === 1 ? "1 day" : task.age_days + " days";
    parts[parts.length - 1] = (parts[parts.length - 1] || "") +
      " <span class='badge badge-grey age-badge' title='Created " + created + ", " + days + " ago'>" + task.age_days + "d</span>";
  }}
  if (task.implementation_days !== null && task.implementation_days !== undefined) {{
    var moved = gantt.date.date_to_str("%d %M %Y")(gantt.date.str_to_date("%Y-%m-%d")(task.implementation_date));
    var plural = function(n) {{ return n === 1 ? "1 working day" : n + " working days"; }};
    var diff = Math.round((task.implementation_days - task.estimate_days) * 10) / 10;
    var verdict = diff > 0 ? plural(diff) + " over the estimate"
                : diff < 0 ? plural(-diff) + " left in the estimate" : "exactly the estimate";
    var title = "Started in " + task.implementation_status + " on " + moved + ". " +
      plural(task.implementation_days) + " in " + task.implementation_status + " or a later status" +
      (task.implementation_parked ? ", not counting the days back in an earlier status" : "") +
      ". Estimate: " + plural(task.estimate_days) +
      (task.points ? " (" + task.points + " SP)" : "") + ", so " + verdict + ".";
    parts[parts.length - 1] = (parts[parts.length - 1] || "") +
      " <span class='badge impl-badge " + (diff > 0 ? "badge-orange impl-over" : "badge-green") + "' title='" + title + "'>impl " +
      task.implementation_days + "/" + task.estimate_days + "d</span>";
  }}
  // end is the day after the last day of the bar, as in the info popup
  parts.push(gantt.date.date_to_str("%d %M")(lastDayOf(end)));
  var text = parts.join(" \u2022 ");
  // The To date of the date filter ends the timeline without room after the bars, and cuts the bars that
  // run past it at its end. Text that does not fit after such a bar goes at the end of the timeline, over the bar.
  if (dateTo) {{
    var room = gantt.getScale().full_width - gantt.posFromDate(end);
    var textWidth = text.replace(/<[^>]*>/g, "").length * 6 + 16;
    if (room < textWidth) {{
      return "<span class='edge-label' style='right:" + (4 - room) + "px'>" + text + "</span>";
    }}
  }}
  return "<span style='font-size:11px;color:#666;'>" + text + "</span>";
}};
var holidays = new Set({holidays_json});
var dayKey = gantt.date.date_to_str("%Y-%m-%d");
gantt.templates.timeline_cell_class = function(task, date) {{
  var scale = gantt.getState().scale_unit;
  if (scale !== "day") return "";
  if (isWeekend(date) || holidays.has(dayKey(date))) return "weekend";
  return "";
}};
// Thin striped lines at the dates of the compared plan, under the bars, in the dark shade of the bar color.
function drawBaselineBars() {{
  var area = gantt.$task_data;
  if (!area) return;
  var layer = document.getElementById("baseline-layer");
  if (!layer || layer.parentNode !== area) {{
    layer = document.createElement("div");
    layer.id = "baseline-layer";
    area.appendChild(layer);
  }}
  layer.innerHTML = "";
  if (!showChanges) return;
  var parse = parseMoment;
  gantt.eachTask(function(task) {{
    if (!task.base_start || task.no_bar || !gantt.isTaskVisible(task.id)) return;
    var pos = gantt.getTaskPosition(task, parse(task.base_start), parse(task.base_end));
    var bar = document.createElement("div");
    bar.className = "baseline-bar";
    // The same shade as the done part of a bar: the bar color under 30% black
    if (task.color) bar.style.backgroundColor = "color-mix(in srgb, " + task.color + " 70%, black)";
    bar.style.left = pos.left + "px";
    bar.style.width = Math.max(pos.width, 2) + "px";
    // pos.top is the top of the row and the bar is centered in it
    bar.style.top = Math.round(pos.top + (pos.rowHeight + pos.height) / 2) + 1 + "px";
    layer.appendChild(bar);
  }});
}}
gantt.attachEvent("onDataRender", drawBaselineBars);
var DUE_MARKER = {due_marker_json};  // the mark of a due date, from MARKER_TYPES
var MARKER_SVG = {{
  // A thin dark outline keeps a yellow flag or star visible on a light row
  flag: "<svg viewBox='0 0 12 14' aria-hidden='true'><path d='M1.5 1v12' stroke='#333' stroke-width='1.5' " +
    "stroke-linecap='round'/><path d='M2.5 1.5h8l-2 3 2 3h-8z' fill='currentColor' stroke='rgba(0,0,0,0.45)' " +
    "stroke-width='0.8' stroke-linejoin='round'/></svg>",
  star: "<svg viewBox='0 0 14 14' aria-hidden='true'><path d='M7 1l1.8 3.9 4.2.5-3.1 2.9.8 4.2L7 10.4l-3.7 " +
    "2.1.8-4.2L1 5.4l4.2-.5z' fill='currentColor' stroke='rgba(0,0,0,0.45)' stroke-width='0.8' " +
    "stroke-linejoin='round'/></svg>"
}};
// Adds a mark of the given type, a color and a shape such as "red_flag", to layer, centered on the moment pos.left
// in the row of pos. A line is as tall as the row.
function addMarker(layer, type, pos, title) {{
  if (!type || type === "none") return;
  var parts = type.split("_"), shape = parts[1];
  var marker = document.createElement("div");
  marker.className = "bar-marker " + parts[0] + " " + shape;
  marker.title = title;
  marker.innerHTML = MARKER_SVG[shape] || "";
  layer.appendChild(marker);
  var line = shape === "line";
  var width = marker.offsetWidth, height = line ? pos.rowHeight : marker.offsetHeight;
  if (line) marker.style.height = height + "px";
  marker.style.left = Math.round(pos.left - width / 2) + "px";
  marker.style.top = Math.round(pos.top + (pos.rowHeight - height) / 2) + "px";
}}
// The mark of a due date at the end of the due day of each issue with a due date in Jira.
function drawDueMarkers() {{
  var area = gantt.$task_data;
  if (!area) return;
  var layer = document.getElementById("due-layer");
  if (!layer || layer.parentNode !== area) {{
    layer = document.createElement("div");
    layer.id = "due-layer";
    area.appendChild(layer);
  }}
  layer.innerHTML = "";
  var parse = gantt.date.str_to_date("%Y-%m-%d");
  gantt.eachTask(function(task) {{
    if (!task.due_date || !gantt.isTaskVisible(task.id)) return;
    var dayAfter = gantt.date.add(parse(task.due_date), 1, "day");
    addMarker(layer, DUE_MARKER, gantt.getTaskPosition(task, dayAfter, dayAfter), "Due " + task.due_date);
  }});
  // The mark at the end of a bar; for a group it is the moment all its work is done
  var fmt = gantt.date.date_to_str("%d %M %Y");
  gantt.eachTask(function(task) {{
    if (!task.end_marker || task.end_marker === "none" || !gantt.isTaskVisible(task.id)) return;
    var title = (task.is_group ? "All work done " : "Planned end ") + fmt(lastDayOf(task.end_date));
    addMarker(layer, task.end_marker, gantt.getTaskPosition(task, task.end_date, task.end_date), title);
  }});
}}
gantt.attachEvent("onDataRender", drawDueMarkers);
// The bars of the workload section, on the timeline of the chart: the names column is as wide as the
// grid and the bars as wide as the timeline, which they follow when it scrolls. Only the rows of the
// selected team members are shown.
// Time off of fewer than minDays working days is left out: the pieces on both sides of it join into
// one bar, and a different kind of piece starts where the time off ended
function joinOverTimeOff(pieces, minDays) {{
  var joined = [];
  pieces.forEach(function(piece) {{
    if (piece[2] === "off" && piece[4] < minDays) return;
    var last = joined[joined.length - 1];
    if (last && last[2] === piece[2]) {{
      last[1] = piece[1];
      last[3] += piece[3];
      return;
    }}
    if (last) last[1] = piece[0];
    joined.push(piece.slice());
  }});
  return joined;
}}
function drawWorkload() {{
  var section = document.getElementById("workload");
  if (!section || !gantt.$task) return;
  var names = document.getElementById("workload-names");
  var view = document.getElementById("workload-timeline");
  var canvas = document.getElementById("workload-canvas");
  names.style.width = gantt.$grid.getBoundingClientRect().width + "px";
  canvas.innerHTML = "";
  canvas.style.width = gantt.getScale().full_width + "px";
  var rowHeight = 32;
  var barHeight = Math.min(gantt.config.bar_height, rowHeight - 4);  // as the bars of the chart
  // In a scale of days, all time off is grey, as the weekends and holidays in the chart. In the other
  // scales, only time off long enough for a bar in the date header is.
  var showTimeOff = gantt.getState().scale_unit === "day";
  var parse = parseMoment;
  var shortDay = gantt.date.date_to_str("%d %M");
  var kindNames = {{ work: "work", off: "time off", available: "available" }};
  var row = 0;
  names.querySelectorAll(".row-label").forEach(function(label) {{
    var member = label.getAttribute("data-member");
    label.hidden = Object.keys(selectedMembers).length > 0 && !selectedMembers[member];
    if (label.hidden) return;
    var top = row++ * rowHeight;
    var line = document.createElement("div");
    line.className = "workload-row";
    line.style.top = top + "px";
    line.style.height = rowHeight + "px";
    canvas.appendChild(line);
    // Work and available time are bars, as in the chart; time off is a grey background, as the weekends
    var pieces = WORKLOAD[member] || [];
    (showTimeOff ? pieces : joinOverTimeOff(pieces, DAYS_OFF_BAR_FROM)).forEach(function(piece) {{
      var start = parse(piece[0]), end = parse(piece[1]);
      var left = gantt.posFromDate(start);
      var off = piece[2] === "off";
      var bar = document.createElement("div");
      bar.className = off ? "workload-off" : "workload-piece workload-" + (piece[2] === "available" ? "free" : "work");
      bar.style.left = left + "px";
      bar.style.width = Math.max(1, gantt.posFromDate(end) - left) + "px";
      bar.style.top = (off ? top : top + (rowHeight - barHeight) / 2) + "px";
      bar.style.height = (off ? rowHeight : barHeight) + "px";
      var first = shortDay(start), last = shortDay(lastDayOf(end));
      bar.title = member + ": " + kindNames[piece[2]] + ", " + (first === last ? first : first + " \u2013 " + last) +
        ", " + Math.round(piece[3] * 10) / 10 + " h";
      canvas.appendChild(bar);
    }});
  }});
  canvas.style.height = row * rowHeight + "px";
  var today = document.createElement("div");
  today.className = "workload-today";
  today.style.left = gantt.posFromDate(nowMoment) + "px";
  canvas.appendChild(today);
  drawCapacity();
  scrollWorkload();
}}
// The capacity table: a cell per column of the lowest scale of the chart, with the available hours of a
// member in that column, and a total row for the shown members. Columns without hours, as before now, are empty.
var CAPACITY_LABELS = {{ day: "%d %M", week: "W%W", month: "%M %Y" }};
function drawCapacity() {{
  var canvas = document.getElementById("capacity-canvas");
  if (!canvas) return;
  var names = document.getElementById("capacity-names");
  var view = document.getElementById("capacity-timeline");
  names.style.width = gantt.$grid.getBoundingClientRect().width + "px";
  canvas.innerHTML = "";
  canvas.style.width = gantt.getScale().full_width + "px";
  var scale = gantt.getScale();
  var dayKey = gantt.date.date_to_str("%Y-%m-%d");
  // Narrow day columns, as in the Week view, get the short dates of the date header of the chart
  var short = scale.unit === "day" && gantt.config.min_column_width < 80;
  var label = gantt.date.date_to_str(short ? "%j %D" : CAPACITY_LABELS[scale.unit] || "%d %M");
  var members = [];
  names.querySelectorAll(".row-label[data-member]").forEach(function(name) {{
    var member = name.getAttribute("data-member");
    name.hidden = Object.keys(selectedMembers).length > 0 && !selectedMembers[member];
    if (!name.hidden) members.push(member);
  }});
  var rowHeight = 32;  // as the rows of the workload
  function cell(left, width, row, text, css) {{
    var div = document.createElement("div");
    div.className = "capacity-cell" + (css ? " " + css : "");
    div.style.left = left + "px";
    div.style.width = width + "px";
    div.style.top = row * rowHeight + "px";
    div.textContent = text;
    canvas.appendChild(div);
  }}
  scale.trace_x.forEach(function(start, i) {{
    var end = scale.trace_x[i + 1] || gantt.date.add(start, scale.step, scale.unit);
    // Whole pixels, so the line between two cells is sharp
    var left = Math.round(gantt.posFromDate(start)), width = Math.round(gantt.posFromDate(end)) - left;
    cell(left, width, 0, label(start), "capacity-header");
    var total = null;
    members.forEach(function(member, row) {{
      var days = CAPACITY[member] || {{}};
      var hours = null;
      for (var day = new Date(start); day < end; day = gantt.date.add(day, 1, "day")) {{
        var value = days[dayKey(day)];
        if (value !== undefined) hours = (hours || 0) + value;
      }}
      cell(left, width, row + 1, hours === null ? "" : String(Math.round(hours)));
      if (hours !== null) total = (total || 0) + hours;
    }});
    cell(left, width, members.length + 1, total === null ? "" : String(Math.round(total)), "capacity-total");
  }});
  canvas.style.height = (members.length + 2) * rowHeight + "px";
}}
function scrollWorkload() {{
  var x = -gantt.getScrollState().x;
  ["workload-canvas", "capacity-canvas"].forEach(function(id) {{
    var canvas = document.getElementById(id);
    if (canvas) canvas.style.transform = "translateX(" + x + "px)";
  }});
}}
gantt.attachEvent("onGanttScroll", scrollWorkload);
// Swiping left or right over the workload bars or the capacity table scrolls them with the timeline of the chart
["workload-timeline", "capacity-timeline"].forEach(function(id) {{
  var view = document.getElementById(id);
  if (!view) return;
  view.addEventListener("wheel", function(event) {{
    var dx = event.deltaX || (event.shiftKey ? event.deltaY : 0);
    if (!dx) return;  // an up or down scroll scrolls the page
    event.preventDefault();
    gantt.scrollTo(gantt.getScrollState().x + dx, null);
  }}, {{ passive: false }});
  var touchX = null;
  view.addEventListener("touchstart", function(event) {{ touchX = event.touches[0].clientX; }}, {{ passive: true }});
  view.addEventListener("touchmove", function(event) {{
    if (touchX === null) return;
    var x = event.touches[0].clientX;
    gantt.scrollTo(gantt.getScrollState().x + touchX - x, null);
    touchX = x;
  }}, {{ passive: true }});
  view.addEventListener("touchend", function() {{ touchX = null; }});
}});
window.addEventListener("resize", drawWorkload);
gantt.attachEvent("onDataRender", drawWorkload);
// Make the chart as tall as its shown rows, but no taller than the window.
function fitHeight() {{
  if (printState) return;  // while printing, the chart is as large as all its rows
  var content = gantt.config.scale_height + gantt.getVisibleTaskCount() * gantt.config.row_height +
    (gantt.config.scroll_size || 20) + 2;
  var height = Math.max(150, Math.min(content, window.innerHeight - 110)) + "px";
  var container = document.getElementById("gantt_here");
  if (container.style.height === height) return;
  container.style.height = height;
  gantt.setSizes();
}}
gantt.attachEvent("onDataRender", fitHeight);
window.addEventListener("resize", fitHeight);
// Printing, also with Export PDF, puts the whole chart on one page: all shown rows and the whole
// timeline at the current zoom level, with the sections below the chart. Afterwards the page is put back.
var printState = null;  // the page before printing: {{height, title, x, y}}
var PDF_MAX_SIDE = 19000;  // px; PDF readers may not open a page side above 200 inches
var printPageStyle = document.createElement("style");
document.head.appendChild(printPageStyle);
function preparePrint() {{
  if (printState) return;
  var container = document.getElementById("gantt_here");
  var scroll = gantt.getScrollState();
  printState = {{ height: container.style.height, title: document.title, x: scroll.x, y: scroll.y }};
  var level = gantt.ext.zoom.getLevels()[gantt.ext.zoom.getCurrentLevel()];
  // The print dialog proposes the title as the file name, with the zoom button that is chosen and its date range
  if (isDateFiltering()) document.title = printState.title + " (Filtered " + periodText(rangeFrom, rangeTo) + ")";
  else if (level) document.title = printState.title + " (" + level.name + " view)";
  // The PDF has no zoom buttons, so a line under the title names the date range that is shown
  var rangeLine = document.getElementById("print-range");
  rangeLine.textContent = isDateFiltering() ? "Filtered for the period " + periodText(rangeFrom, rangeTo) : "";
  rangeLine.hidden = !isDateFiltering();
  var root = document.documentElement;
  root.classList.add("printing");
  gantt.config.autosize = "xy";
  gantt.render();
  // The sections below the chart get its width, so the page lays out as it will be printed
  document.body.style.width = container.offsetWidth + "px";
  var margin = parseFloat(getComputedStyle(document.body).marginLeft) || 0;
  var width = container.offsetWidth + 2 * margin;
  var height = Math.max(root.scrollHeight, document.body.getBoundingClientRect().bottom + window.scrollY + margin);
  var scale = Math.min(1, PDF_MAX_SIDE / width, PDF_MAX_SIDE / height);
  if (scale < 1) root.style.zoom = scale;
  printPageStyle.textContent = "@page {{ size: " + Math.ceil(width * scale) + "px " +
    Math.ceil(height * scale) + "px; margin: 0; }}";
}}
function restoreAfterPrint() {{
  if (!printState) return;
  var state = printState;
  printState = null;
  printPageStyle.textContent = "";
  document.getElementById("print-range").hidden = true;
  document.documentElement.style.zoom = "";
  document.documentElement.classList.remove("printing");
  document.body.style.width = "";
  document.title = state.title;
  gantt.config.autosize = false;
  var container = document.getElementById("gantt_here");
  container.style.width = "";
  container.style.height = state.height;
  // Only a new layout brings back the scrollbars that the automatic size took away
  gantt.resetLayout();
  attachMouseRuler();
  fitHeight();
  gantt.scrollTo(state.x, state.y);
}}
window.addEventListener("beforeprint", preparePrint);
window.addEventListener("afterprint", restoreAfterPrint);
function exportPdf() {{
  preparePrint();
  window.print();
}}
gantt.init("gantt_here");
// The frame of the chart cuts off the strips that dhtmlx keeps for its scrollbars, which are this wide
document.documentElement.style.setProperty("--gantt-scroll-size", (gantt.config.scroll_size || 0) + "px");
// The plan starts open work at the moment the chart was made, so the marker is there too
gantt.addMarker({{ start_date: nowMoment, css: "today-marker", text: gantt.date.date_to_str("%M-%d")(nowMoment) }});
// The mouse ruler: a vertical line under the mouse over the timeline, and at the same date over the
// workload bars. The mouse over either of them moves both lines. A new layout, as after printing, has a
// new timeline, so this runs again then.
function attachMouseRuler() {{
  var ruler = document.createElement("div");
  ruler.id = "mouse-ruler";
  var taskArea = gantt.$task;
  taskArea.style.position = "relative";
  taskArea.appendChild(ruler);
  var view = document.getElementById("workload-timeline");
  var workloadRuler = document.getElementById("workload-ruler");
  if (view && !workloadRuler) {{
    workloadRuler = document.createElement("div");
    workloadRuler.id = "workload-ruler";
    view.appendChild(workloadRuler);
  }}
  // x counts from the start of the whole timeline, not from its visible edge
  function showAt(x) {{
    var scrollX = gantt.getScrollState().x;
    // The ruler of the chart scrolls with the timeline
    ruler.style.left = (x - scrollX + taskArea.scrollLeft) + "px";
    ruler.style.display = "block";
    if (workloadRuler) {{
      workloadRuler.style.left = (x - scrollX) + "px";
      workloadRuler.style.display = "block";
    }}
  }}
  function hide() {{
    ruler.style.display = "none";
    if (workloadRuler) workloadRuler.style.display = "none";
  }}
  taskArea.addEventListener("mousemove", function(e) {{
    showAt(e.clientX - taskArea.getBoundingClientRect().left + gantt.getScrollState().x);
  }});
  taskArea.addEventListener("mouseleave", hide);
  if (view && !view.dataset.ruler) {{
    view.dataset.ruler = "1";  // the workload timeline stays after a new layout, so it gets its handlers once
    view.addEventListener("mousemove", function(e) {{
      showAt(e.clientX - view.getBoundingClientRect().left + gantt.getScrollState().x);
    }});
    view.addEventListener("mouseleave", hide);
  }}
}}
attachMouseRuler();
// The info popup of a story or epic. It shows over a bar and over the title in the Story column, but not
// over the text next to a bar or over a badge, which have their own tooltips. It is placed under the row
// and follows the mouse along the row.
(function() {{
  var container = document.getElementById("gantt_here");
  var popup = document.createElement("div");
  popup.id = "task-popup";
  popup.className = "gantt_tooltip";
  document.body.appendChild(popup);
  var shownId = null;
  function hide() {{
    popup.classList.remove("shown");
    shownId = null;
  }}
  // A mark of a holiday or of days off in the date header: its text, under the header
  function showMark(mark, e) {{
    var tip = mark.getAttribute("data-mark-tip");
    if (shownId !== tip) {{
      popup.innerHTML = "<div>" + escapeText(tip).replace(/\\n/g, "<br/>") + "</div>";
      popup.classList.add("shown");
      shownId = tip;
    }}
    var scaleBox = gantt.$task_scale.getBoundingClientRect();
    var left = Math.min(e.clientX + 12, window.innerWidth - popup.offsetWidth - 8);
    popup.style.left = Math.max(8, left) + "px";
    popup.style.top = scaleBox.bottom + 4 + "px";
  }}
  container.addEventListener("mousemove", function(e) {{
    var mark = e.target.closest("[data-mark-tip]");
    if (mark && mark.getAttribute("data-mark-tip")) return showMark(mark, e);
    var spot = e.target.closest(".gantt_task_line, .gantt_grid_data .gantt_cell[data-column-name='text']");
    if (!spot || e.target.closest(".gantt_side_content, .field-badge, .tree-buttons")) return hide();
    var id = spot.closest("[data-task-id]").getAttribute("data-task-id");
    if (!gantt.isTaskExists(id)) return hide();
    if (id !== shownId) {{
      var task = gantt.getTask(id);
      var html = gantt.templates.tooltip_text(task.start_date, task.end_date, task);
      if (!html) return hide();
      // One block, so that the column layout of gantt_tooltip does not turn each <br/> into a line of its own
      popup.innerHTML = "<div>" + html + "</div>";
      popup.classList.add("shown");
      shownId = id;
    }}
    var row = container.querySelector('.gantt_row[data-task-id="' + id + '"]') || spot;
    var rowBox = row.getBoundingClientRect();
    var gap = 4;
    var top = rowBox.bottom + gap;
    // Above the row when there is no room under it
    if (top + popup.offsetHeight > window.innerHeight) top = rowBox.top - gap - popup.offsetHeight;
    var left = Math.min(e.clientX + 12, window.innerWidth - popup.offsetWidth - 8);
    popup.style.left = Math.max(8, left) + "px";
    popup.style.top = top + "px";
  }});
  container.addEventListener("mouseleave", hide);
  gantt.attachEvent("onGanttScroll", hide);
}})();
// Mark both halves of the row under the mouse, the grid row and the timeline row, with row-hover
(function() {{
  var container = document.getElementById("gantt_here");
  var hoverId = null;
  function markRow(id) {{
    hoverId = id;
    container.querySelectorAll(".row-hover").forEach(function(el) {{ el.classList.remove("row-hover"); }});
    if (id === null) return;
    container.querySelectorAll('.gantt_row[data-task-id="' + id + '"], .gantt_task_row[data-task-id="' + id + '"]')
      .forEach(function(el) {{ el.classList.add("row-hover"); }});
  }}
  container.addEventListener("mouseover", function(e) {{
    var el = e.target.closest("[data-task-id]");
    var id = el ? el.getAttribute("data-task-id") : null;
    if (id !== hoverId) markRow(id);
  }});
  container.addEventListener("mouseleave", function() {{ markRow(null); }});
  // A redraw makes new row elements, so mark the row under the mouse again
  gantt.attachEvent("onDataRender", function() {{ if (hoverId !== null) markRow(hoverId); }});
}})();
gantt.parse({{ data: {tasks_json}, links: {links_json} }});
restoreSettings();
initComparePlan();
buildMemberFilter();
applyFilters();
if (savedSettings.zoom && !isDateFiltering()) chooseZoom(savedSettings.zoom);
settingsRestored = true;
saveSettings();
(function() {{
  var svg = document.getElementById("trend-svg");
  if (!svg) return;
  function highlight(epic) {{
    svg.classList.toggle("highlighting", !!epic);
    svg.querySelectorAll(".trend-series").forEach(function(g) {{
      g.classList.toggle("active", g.getAttribute("data-epic") === epic);
    }});
  }}
  document.querySelectorAll(".trend-legend-item, #trend-svg .trend-series").forEach(function(el) {{
    el.addEventListener("mouseenter", function() {{ highlight(el.getAttribute("data-epic")); }});
    el.addEventListener("mouseleave", function() {{ highlight(null); }});
  }});
}})();
document.getElementById("gantt_here").addEventListener("click", function(e) {{
  var bar = e.target.closest(".gantt_task_line");
  // The labels next to a bar are inside its element, but only the bar itself opens the story
  if (!bar || e.target.closest(".gantt_side_content")) return;
  var id = bar.getAttribute("task_id");
  if (!id) return;
  try {{
    var task = gantt.getTask(id);
    if (task.story_key) {{
      window.open("{JIRA_URL}/browse/" + task.story_key, "_blank");
    }}
  }} catch(ex) {{}}
}});
</script>
</body>
</html>""")


def discover_fields():
    """Fetch one story with all fields and print numeric fields to help find story points."""
    validate_config()
    jql = f"project = {JIRA_PROJECT} AND issuetype = Story ORDER BY key ASC"
    issues = search_all_issues(jql, "*all", limit=1)
    if not issues:
        print("No stories found in project.", file=sys.stderr)
        sys.exit(1)

    issue = issues[0]
    print(f"Fields for {issue['key']} — {issue['fields']['summary']}\n", file=sys.stderr)
    print(f"{'Field':<35} {'Value'}", file=sys.stderr)
    print(f"{'-'*35} {'-'*45}", file=sys.stderr)

    for key, val in sorted(issue["fields"].items()):
        if isinstance(val, (int, float)):
            print(f"{key:<35} {val}", file=sys.stderr)
    print(file=sys.stderr)
    print("Set JIRA_STORY_POINTS_FIELD in .env to the field name that contains your story points.", file=sys.stderr)


STORY_POINTS_FIELD_NAMES = ("story points", "story point estimate")
SPRINT_FIELD_TYPE = "com.pyxis.greenhopper.jira:gh-sprint"  # the schema type of the sprint field of Jira Software
TEAM_LOOKBACK_DAYS = 90
STATUS_CATEGORY_PROGRESS = {"new": 0, "done": 100}  # any other Jira status category is 50% done


def fetch_recent_assignees(days=TEAM_LOOKBACK_DAYS):
    """Return the display names of the active people assigned to issues of the project updated in the last days."""
    jql = f"project = {JIRA_PROJECT} AND assignee is not EMPTY AND updated >= -{days}d ORDER BY key ASC"
    names = set()
    for issue in search_all_issues(jql, "assignee"):
        assignee = issue["fields"].get("assignee") or {}
        # App accounts, such as automation bots, are not team members
        if (assignee.get("displayName") and assignee.get("active", True)
                and assignee.get("accountType", "atlassian") == "atlassian"):
            names.add(assignee["displayName"])
    return sorted(names, key=str.lower)


def fetch_project_statuses(issue_types=DEFAULT_ISSUE_TYPES):
    """Return the (name, category) of the statuses of the given issue types in the project.

    The category is the key of the Jira status category: "new", "indeterminate" or "done". The statuses
    are sorted by category in that order. Without such issue types, the statuses of all types are returned.
    """
    per_type = jira_get(f"project/{JIRA_PROJECT}/statuses")
    wanted = {name.lower() for name in issue_types}
    types = [t for t in per_type if t.get("name", "").lower() in wanted] or per_type
    statuses = {}
    for issue_type in types:
        for status in issue_type.get("statuses", []):
            statuses.setdefault(status["name"], (status.get("statusCategory") or {}).get("key", ""))
    order = ["new", "indeterminate", "done"]
    return sorted(statuses.items(), key=lambda item: order.index(item[1]) if item[1] in order else 1)


def fetch_open_epics():
    """Return the (key, summary) of the epics of the project that are not done, in Jira rank order."""
    jql = f"project = {JIRA_PROJECT} AND issuetype = Epic AND statusCategory != Done ORDER BY Rank ASC"
    return [(issue["key"], issue["fields"].get("summary") or "") for issue in search_all_issues(jql, "summary")]


def find_story_points_field(jira_fields):
    """Return the (id, name) of the Jira field "Story Points" or "Story point estimate", or None if there is none."""
    for wanted in STORY_POINTS_FIELD_NAMES:
        for field in jira_fields:
            if field.get("name", "").lower() == wanted:
                return field["id"], field["name"]
    return None


def find_sprint_field(jira_fields):
    """Return the (id, name) of the Jira Software sprint field, or of a field named "Sprint", or None if there is none."""
    for field in jira_fields:
        if (field.get("schema") or {}).get("custom") == SPRINT_FIELD_TYPE:
            return field["id"], field["name"]
    for field in jira_fields:
        if field.get("name", "").lower() == "sprint":
            return field["id"], field["name"]
    return None


def find_epic_link_field(jira_fields):
    """Return the (id, name) of the Epic Link field of Jira Software, or None if there is none."""
    for field in jira_fields:
        if (field.get("schema") or {}).get("custom") == EPIC_LINK_FIELD_TYPE:
            return field["id"], field["name"]
    return None


def find_components_field(jira_fields):
    """Return the (id, name) of a custom Jira field whose name has "component" in it, or None if there is none."""
    for field in jira_fields:
        if field.get("custom") and "component" in field.get("name", "").lower():
            return field["id"], field["name"]
    return None


def fetch_project_components():
    """Return the names of the components of the project, or [] with a warning if Jira does not give them."""
    try:
        return [c["name"] for c in jira_get(f"project/{JIRA_PROJECT}/components") if c.get("name")]
    except requests.RequestException as e:
        print(f"Warning: could not read the components of {JIRA_PROJECT} ({e})", file=sys.stderr)
        return []


def toml_string(text):
    """Return text as a quoted TOML string."""
    return json.dumps(text, ensure_ascii=False).replace("\x7f", "\\u007f")


def config_text(members, statuses, epics, story_points_field, sprint_field, run_date, components=(),
                components_field=None):
    """Return the text of a gantt.toml for the given team, statuses, epics, story points field and sprint field.

    components are the names of the components of the project, and components_field the (id, name) of a
    custom field for components, or None.
    """
    lines = [
        f"# This is the planning configuration for jira_smurf.py, made with --generate-config on {run_date}",
        f"# from the Jira project {JIRA_PROJECT}. Check each value. gantt.example.toml shows all settings.",
        "",
    ]
    if story_points_field:
        field_id, field_name = story_points_field
        lines += [f"# The story points are in the Jira field {field_id} ({field_name}). Set",
                  f"# JIRA_STORY_POINTS_FIELD={field_id} in .env to use it."]
    else:
        lines += ['# No Jira field named "Story Points" or "Story point estimate" was found. Run',
                  "# `python jira_smurf.py fields` to find the field, and set JIRA_STORY_POINTS_FIELD in .env."]
    if sprint_field:
        field_id, field_name = sprint_field
        lines += [f"# The sprints are in the Jira field {field_id} ({field_name}). Set",
                  f"# JIRA_SPRINT_FIELD={field_id} in .env to use it."]
    else:
        lines += ["# No sprint field was found in Jira, so the Sprint column stays empty. When there is one,",
                  "# find its ID in /rest/api/2/field of Jira and set JIRA_SPRINT_FIELD in .env."]
    if components_field:
        field_id, field_name = components_field
        lines += [f"# The Jira field {field_id} ({field_name}) may hold the components. To filter on it, set",
                  f"# JIRA_COMPONENTS_FIELD={field_id} in .env."]
    lines += [
        "",
        f'start_date = "{run_date}"       # first day in the plan, YYYY-MM-DD',
        'workdays = ["mon", "tue", "wed", "thu", "fri"]  # the working days of a normal week',
        "default_hours = 40              # estimate for stories without points",
        'issue_types = ["Story"]         # Jira issue types to plan and count in the velocity; bugs are normally overhead',
        "velocity = 8.0                  # hours per story point; measure it with `python jira_smurf.py velocity`",
        "holidays = []                   # days on which the whole team is unavailable, in YYYY-MM-DD format",
    ]
    if components:
        lines += [f"# Plan only the stories of some components. {JIRA_PROJECT} has: "
                  f"{', '.join(toml_string(name) for name in components)}",
                  f"# components = [{toml_string(components[0])}]"]
    else:
        lines += ['# components = ["Checkout"]      # plan only the stories of these Jira components']
    lines += [
        "",
        "[team]",
    ]
    if members:
        lines += [f"# These are the people assigned to issues of {JIRA_PROJECT} in the last {TEAM_LOOKBACK_DAYS} days, each",
                  "# with 8 hours on each workday. Remove the people outside the team and add the ones who are missing."]
        for name in members:
            lines += ["", f"[team.{toml_string(name)}]"] + [f"{day} = 8" for day in DEFAULT_WORKDAYS]
    else:
        lines += [f"# No one was assigned to issues of {JIRA_PROJECT} in the last {TEAM_LOOKBACK_DAYS} days. Add each",
                  '# member as [team."Display Name"], with their hours per weekday, such as mon = 8.']
    lines += ["", "[statuses]",
              "# These are the statuses of stories in Jira, as progress percentages: statuses in the To Do category",
              "# are at 0, statuses in the Done category at 100, and the others at 50."]
    lines += [f"{toml_string(name)} = {STATUS_CATEGORY_PROGRESS.get(category, 50)}" for name, category in statuses]
    lines += ["", "[epics]"]
    if epics:
        lines.append(f"# These are the epics of {JIRA_PROJECT} that are not done, in Jira rank order.")
        lines += [f"[epics.{key}] # {' '.join(summary.split())}" for key, summary in epics]
    else:
        lines.append(f"# {JIRA_PROJECT} has no epics that are not done. Add them as [epics.KEY].")
    return "\n".join(lines) + "\n"


def generate_config(path):
    """Write a planning configuration to path with the team, statuses, open epics, story points field and sprint field from Jira.

    Stops with an error when path already exists, so an existing configuration is never overwritten.
    """
    if os.path.exists(path):
        print(f"Error: {path} already exists. Move it away or give another file name, such as "
              f"--generate-config new.toml", file=sys.stderr)
        sys.exit(1)
    print(f"Fetching the team, statuses, open epics and fields of {JIRA_PROJECT}...", file=sys.stderr)
    with ThreadPoolExecutor(max_workers=PARALLEL_CALLS) as pool:
        members = pool.submit(fetch_recent_assignees)
        statuses = pool.submit(fetch_project_statuses)
        epics = pool.submit(fetch_open_epics)
        jira_fields = pool.submit(fetch_jira_fields)
        components = pool.submit(fetch_project_components)
        members, statuses, epics = members.result(), statuses.result(), epics.result()
        story_points_field = find_story_points_field(jira_fields.result())
        sprint_field = find_sprint_field(jira_fields.result())
        components_field = find_components_field(jira_fields.result())
        epic_link = find_epic_link_field(jira_fields.result())
        components = components.result()
    text = config_text(members, statuses, epics, story_points_field, sprint_field, date.today().isoformat(),
                       components, components_field)
    try:
        # Mode "x" fails when the file was created after the check above
        with open(path, "x", encoding="utf-8") as f:
            f.write(text)
    except FileExistsError:
        print(f"Error: {path} already exists, so it was not overwritten", file=sys.stderr)
        sys.exit(1)
    print(f"Wrote {path} with {len(members)} team {'member' if len(members) == 1 else 'members'}, "
          f"{len(statuses)} statuses and {len(epics)} open {'epic' if len(epics) == 1 else 'epics'}", file=sys.stderr)
    if not members:
        print(f"Warning: add the team members to [team] in {path} before you use it", file=sys.stderr)
    if story_points_field:
        print(f"Set JIRA_STORY_POINTS_FIELD={story_points_field[0]} in .env for the story points.", file=sys.stderr)
    if sprint_field:
        print(f"Set JIRA_SPRINT_FIELD={sprint_field[0]} in .env for the sprints.", file=sys.stderr)
    if components_field:
        print(f"Set JIRA_COMPONENTS_FIELD={components_field[0]} in .env if {components_field[1]} holds the "
              f"components to filter on.", file=sys.stderr)
    # Jira Cloud always uses customfield_10014, but each Data Center site has its own Epic Link field
    if not is_cloud():
        if epic_link:
            print(f"Set JIRA_EPIC_LINK_FIELD={epic_link[0]} in .env for the epics of the stories.", file=sys.stderr)
        else:
            print("Warning: Jira has no Epic Link field, so no story belongs to an epic", file=sys.stderr)


def run_gantt(config_path, history_dir=None, since=None):
    """Fetch the configured stories, schedule them and print a Gantt chart as HTML.

    With history_dir, the plan is also stored there as plan-YYYY-MM-DD.json, and the chart
    shows the trend over all snapshots. With since, the chart also shows the changes since an
    earlier snapshot: since is a date, or "last" for the latest snapshot before the current day.
    """
    config = load_gantt_config(config_path)

    # The Jira field list gives the id of the Start date field: an open story or epic with a Start date
    # is not planned before it. It also gives the names of the badge fields.
    jira_fields = fetch_jira_fields()
    start_date_field = find_start_date_field(jira_fields)

    # Fetch the stories of the epics, the single stories and the sprint stories, PARALLEL_CALLS calls
    # at a time. The results are added below in this order, as when they were fetched one by one.
    include_sprints = config.include_open_sprints or config.include_future_sprints
    # The processing time field marks external work, in any epic, group or sprint
    extra = [config.processing_time_field] if config.processing_time_field else []
    extra += list(dict.fromkeys(badge["field"] for badge in config.badges))
    with ThreadPoolExecutor(max_workers=PARALLEL_CALLS) as pool:
        if config.epics:
            print(f"Fetching the stories of {len(config.epics)} "
                  f"{'epic' if len(config.epics) == 1 else 'epics'}...", file=sys.stderr)
        epic_results = pool.map(lambda key: fetch_stories_for_epic(key, start_date_field, config.issue_types,
                                                                   extra),
                                config.epics)
        if config.stories:
            print(f"Fetching {len(config.stories)} individual stories...", file=sys.stderr)
        individual_result = pool.submit(fetch_stories_by_keys, config.stories, start_date_field=start_date_field,
                                        extra_fields=extra) if config.stories else None
        if include_sprints:
            print("Fetching sprint stories...", file=sys.stderr)
        sprint_result = (pool.submit(fetch_sprint_stories, config.include_open_sprints,
                                     config.include_future_sprints, start_date_field, config.issue_types, extra)
                         if include_sprints else None)
        epic_results = list(epic_results)

    # The groups of [epics], that is the issues that are not epics, and their work items in Jira
    groups = {}
    group_issues = {}
    if config.epics:
        print("Fetching the work items of the groups...", file=sys.stderr)
        groups = fetch_groups(config.epics, config.group_types, config.group_links)
        item_keys = list(dict.fromkeys(key for items in groups.values() for key in items))
        if item_keys:
            group_issues = fetch_stories_by_keys(item_keys, start_date_field=start_date_field, extra_fields=extra)

    # Expand epics into stories, and groups into their linked work items
    ordered_keys = []
    story_data = {}
    empty_epics = []
    found_components = set()  # the lowercase components of the fetched stories, to warn about unknown names
    item_group = {}  # {key of a work item of a group: key of its group}
    for epic_key, epic_issues in zip(config.epics, epic_results):
        items = [group_issues[key] for key in groups.get(epic_key, []) if key in group_issues]
        if not epic_issues and not items:
            empty_epics.append(epic_key)
            continue
        fetched = epic_issues + items
        found_components.update(name.lower() for issue in fetched for name in issue_components(issue["fields"]))
        epic_issues = [issue for issue in epic_issues if has_component(issue["fields"], config.components)]
        items = [issue for issue in items if has_component(issue["fields"], config.components)]
        if not epic_issues and not items:
            print(f"  Found {len(fetched)} stories in {epic_key}, none of them in the components", file=sys.stderr)
            continue
        if epic_issues:
            print(f"  Found {len(epic_issues)} stories in {epic_key}", file=sys.stderr)
        for issue in epic_issues:
            key = issue["key"]
            if key not in story_data:
                ordered_keys.append(key)
                story_data[key] = issue
        if items:
            print(f"  Found {len(items)} work {'item' if len(items) == 1 else 'items'} "
                  f"in group {epic_key}", file=sys.stderr)
        for issue in items:
            key = issue["key"]
            if key not in story_data:
                ordered_keys.append(key)
                story_data[key] = issue
            item_group.setdefault(key, epic_key)

    # Add individual stories
    if individual_result:
        individual = individual_result.result()
        for key in config.stories:
            if key in individual and key not in story_data:
                ordered_keys.append(key)
                story_data[key] = individual[key]

    # Add stories in open and future sprints
    if sprint_result:
        added = 0
        for issue in sprint_result.result():
            key = issue["key"]
            found_components.update(name.lower() for name in issue_components(issue["fields"]))
            if key not in story_data and has_component(issue["fields"], config.components):
                ordered_keys.append(key)
                story_data[key] = issue
                added += 1
        print(f"  Added {added} stories from sprints", file=sys.stderr)

    # A component name that no fetched story has is likely misspelled
    unknown = [name for name in config.components if name not in found_components]
    if unknown and (config.epics or sprint_result):
        print(f"Warning: no story of the epics and sprints has the {'component' if len(unknown) == 1 else 'components'} "
              f"{', '.join(unknown)}. Check the spelling in 'components', or JIRA_COMPONENTS_FIELD in .env when the "
              f"components are in a custom field.", file=sys.stderr)

    # Leave out the stories of the exclude list
    if config.exclude:
        excluded = [key for key in ordered_keys if is_excluded(key, config.exclude)]
        for key in excluded:
            ordered_keys.remove(key)
            del story_data[key]
        if excluded:
            print(f"Excluded {len(excluded)} {'story' if len(excluded) == 1 else 'stories'}: "
                  f"{', '.join(excluded)}", file=sys.stderr)

    # A done story of an earlier plan stays in the chart, even when the configuration no longer finds
    # it, such as a bug of a sprint that has closed. All of them come from Jira in one search.
    saved_snapshots = load_snapshots(history_dir) if history_dir else []
    earlier_keys = [key for key in earlier_story_keys(saved_snapshots, story_data, date.today())
                    if not is_excluded(key, config.exclude)]
    if earlier_keys:
        print(f"Checking {len(earlier_keys)} {'story' if len(earlier_keys) == 1 else 'stories'} "
              f"of earlier plans...", file=sys.stderr)
        earlier_issues = fetch_stories_by_keys(earlier_keys, warn_missing=False, start_date_field=start_date_field,
                                               extra_fields=extra)
        kept = 0
        for key in earlier_keys:
            issue = earlier_issues.get(key)
            status = (issue or {}).get("fields", {}).get("status", {}).get("name", "")
            if (issue and config.statuses.get(status.lower(), 0) >= 1.0
                    and has_component(issue["fields"], config.components)):
                ordered_keys.append(key)
                story_data[key] = issue
                kept += 1
        print(f"  Kept {kept} done {'story' if kept == 1 else 'stories'} of earlier plans", file=sys.stderr)

    # Fetch any dependency targets not already in the scheduled set
    dep_keys_needed = set()
    for deps in config.dependencies.values():
        for dep_key in deps:
            if dep_key not in story_data and not is_excluded(dep_key, config.exclude):
                dep_keys_needed.add(dep_key)
    if dep_keys_needed:
        print(f"Fetching {len(dep_keys_needed)} dependency stories...", file=sys.stderr)
        dep_issues = fetch_stories_by_keys(list(dep_keys_needed), start_date_field=start_date_field,
                                           extra_fields=extra)
        for key in dep_keys_needed:
            if key not in dep_issues or key in story_data:
                continue
            issue = dep_issues[key]
            status = issue["fields"].get("status", {}).get("name", "")
            progress = config.statuses.get(status.lower(), 0)
            if progress >= 1.0:
                print(f"  Dependency {key} is done ({status}), skipping", file=sys.stderr)
                continue
            ordered_keys.append(key)
            story_data[key] = issue

    # An open story that is blocked by an issue outside the plan waits for it, so that issue is planned too,
    # whatever its component or issue type. This repeats for the blockers of these blockers.
    if config.dependency_links:
        checked = set()
        while True:
            open_issues = [issue for key, issue in story_data.items() if key not in checked
                           and config.statuses.get(issue["fields"].get("status", {}).get("name", "").lower(), 0) < 1.0]
            checked.update(issue["key"] for issue in open_issues)
            blocker_keys = sorted(key for key in outside_blockers(open_issues, config.dependency_links)
                                  if key not in story_data and not is_excluded(key, config.exclude))
            if not blocker_keys:
                break
            print(f"Fetching {len(blocker_keys)} blocking {'issue' if len(blocker_keys) == 1 else 'issues'} "
                  f"outside the plan...", file=sys.stderr)
            blockers = fetch_stories_by_keys(blocker_keys, warn_missing=False, start_date_field=start_date_field,
                                             extra_fields=extra)
            for key in blocker_keys:
                issue = blockers.get(key)
                status = (issue or {}).get("fields", {}).get("status", {}).get("name", "")
                if issue and config.statuses.get(status.lower(), 0) < 1.0:
                    ordered_keys.append(key)
                    story_data[key] = issue

    # Add the dependencies from Jira links to those of the configuration file
    if config.dependency_links:
        linked = link_dependencies(list(story_data.values()), config.dependency_links)
        count = sum(len(firsts) for firsts in linked.values())
        if count:
            print(f"Found {count} {'dependency' if count == 1 else 'dependencies'} in Jira links", file=sys.stderr)
        for key, firsts in linked.items():
            current = config.dependencies.get(key, [])
            config.dependencies[key] = current + sorted(firsts - set(current))

    # A story does not wait for an excluded story
    if config.exclude:
        config.dependencies = {key: [dep for dep in deps if not is_excluded(dep, config.exclude)]
                               for key, deps in config.dependencies.items()}

    # Resolve epics and attach to issue dicts
    epic_cache = {}
    for issue in story_data.values():
        issue["_epic"] = resolve_epic_for_issue(issue, epic_cache)
        parent = issue["fields"].get("parent")
        issue["_epic_key"] = (parent.get("key", "") if parent
                              else issue["fields"].get("customfield_10014", ""))
    # A work item of a group belongs to that group, whatever its parent is
    for key, group_key in item_group.items():
        if key in story_data:
            story_data[key]["_epic_key"] = group_key
    # An issue with a processing time is external work, in weekdays without hours of the team
    if config.processing_time_field:
        for issue in story_data.values():
            if processing_days(issue["fields"], config.processing_time_field) is not None:
                issue["_external"] = True

    # Read the start and due dates of the epics. An epic without stories is shown with these dates.
    epic_keys = list(dict.fromkeys(list(config.epics) + [issue["_epic_key"] for issue in story_data.values()
                                                         if issue.get("_epic_key")]))
    field_names = {field["id"]: field.get("name", field["id"]) for field in jira_fields if field.get("id")}
    for badge in config.badges:
        if jira_fields and badge["field"] not in field_names:
            print(f"Warning: badge field {badge['field']} is not a field in Jira, "
                  f"so no issue gets this badge", file=sys.stderr)
    for issue in story_data.values():
        issue["_badges"] = issue_badges(issue["fields"], config.badges, field_names)
    epics_info = {}
    if epic_keys:
        print(f"Fetching the dates of {len(epic_keys)} epics...", file=sys.stderr)
        epics_info = fetch_epics(epic_keys, start_date_field, config.badges, field_names)
    for key in groups:
        if key in epics_info:
            epics_info[key]["group"] = True
    for key, group_key in item_group.items():
        if key in story_data:
            story_data[key]["_epic"] = epics_info.get(group_key, {}).get("name", group_key)

    # An open story is not planned before its Start date in Jira, or without one, that of its epic
    for issue in story_data.values():
        story_start = (issue["fields"].get(start_date_field) or "")[:10] if start_date_field else ""
        epic_start = epics_info.get(issue.get("_epic_key", ""), {}).get("start", "")
        issue["_start_date"] = story_start or epic_start
        issue["_own_start_date"] = story_start

    # The status history is needed for the done stories, and for the open stories that are at the
    # implementation status or a later one: only those can have spent time there
    def progress_of(key):
        return config.statuses.get(story_data[key]["fields"].get("status", {}).get("name", "").lower(), 0)

    def is_external(key):
        return story_data[key].get("_external", False)

    done_keys = [key for key in ordered_keys if progress_of(key) >= 1.0]
    open_keys = []
    if config.implementation_status:
        impl_progress = config.statuses[config.implementation_status.lower()]
        open_keys = [key for key in ordered_keys
                     if impl_progress <= progress_of(key) < 1.0 and not is_external(key)]
    # External work that started runs its processing time from the day it started
    started_external = [key for key in ordered_keys if is_external(key)
                        and 0 < progress_of(key) < 1.0 and progress_of(key) >= config.work_start_progress]
    status_changes = {}
    history_keys = done_keys + open_keys + started_external
    if history_keys:
        print(f"Fetching the status history of {len(done_keys)} done and {len(history_keys) - len(done_keys)} open "
              f"{'story' if len(history_keys) == 1 else 'stories'}...", file=sys.stderr)
        status_changes = fetch_all_status_changes([story_data[key] for key in history_keys])
    for key in started_external:
        day = work_start_day(status_changes.get(key, []), config.statuses, config.work_start_progress)
        if day:
            story_data[key]["_external_started"] = day.isoformat()

    # Place done stories on the days they were worked on, from their status history
    done_dates = {}
    for key in done_keys:
        dates = work_dates(status_changes[key], config.statuses)
        if dates:
            done_dates[key] = dates
    missing = len(done_keys) - len(done_dates)
    if missing:
        print(f"  {missing} done {'story has' if missing == 1 else 'stories have'} no change to a done status "
              f"in the history, so the plan start is used", file=sys.stderr)

    # The weekly Spent and EAC of each charted epic. A done story left the ETC on the day it was done.
    # With components, the budget charts are left out: the hours logged on an epic also cover its other stories
    budget = []
    if config.visuals["show_budget"] and not config.components:
        # A group is no epic, so it has no worklogs of its own and no budget chart
        budget_keys = [key for key in config.epics if key in epics_info and key not in groups]
        if budget_keys:
            print(f"Fetching the worklogs of {len(budget_keys)} {'epic' if len(budget_keys) == 1 else 'epics'}...",
                  file=sys.stderr)
            worklog_hours = fetch_epic_worklog_hours(budget_keys)
            # External work takes no hours of the team, so it is not in the budget
            stories_by_epic = {epic_key: [story_data[key] for key in ordered_keys
                                          if story_data[key].get("_epic_key") == epic_key and not is_external(key)]
                               for epic_key in budget_keys}
            done_days = {}
            for epic_stories in stories_by_epic.values():
                for story in epic_stories:
                    if story["key"] in done_keys:
                        found = work_dates(status_changes[story["key"]], config.statuses)
                        done_days[story["key"]] = found[1] if found else date.fromisoformat(
                            story["fields"]["created"][:10])
            budget = budget_series_list(epics_info, stories_by_epic, done_days, worklog_hours,
                                        config.velocity, date.today(), config.estimate_source)
            unestimated = [key for series in budget
                           if series["status"].lower() in config.budget_statuses for key in series["unestimated"]]
            if unestimated:
                print(f"Warning: {len(unestimated)} open {'story' if len(unestimated) == 1 else 'stories'} of "
                      f"charted epics {'has' if len(unestimated) == 1 else 'have'} no estimate, so the budget charts "
                      f"count {'it' if len(unestimated) == 1 else 'them'} as 0 hours: {', '.join(unestimated)}",
                      file=sys.stderr)

    # Find the stretches open stories spent in the implementation status or a later one
    for key in open_keys:
        stretches = implementation_stretches(status_changes[key], config.implementation_status, config.statuses)
        if stretches:
            story_data[key]["_implementation_date"] = stretches[0][0].isoformat()
            story_data[key]["_implementation_stretches"] = [
                [start.isoformat(), end.isoformat() if end else ""] for start, end in stretches]

    # The planner takes stories in this order
    schedule_keys = ordered_keys
    if config.use_backlog_order and ordered_keys:
        print("Fetching the backlog order...", file=sys.stderr)
        positions = fetch_backlog_order(ordered_keys)
        schedule_keys = sorted(ordered_keys, key=lambda key: positions.get(key, len(positions)))

    now = datetime.now()
    scheduled = schedule_stories(config, story_data, schedule_keys, done_dates, now)
    # The story rows follow the Jira rank with use_backlog_order, else the configuration file
    row_position = {key: i for i, key in enumerate(schedule_keys)}
    scheduled.sort(key=lambda s: row_position[s["key"]])
    print(f"Scheduled {len(scheduled)} stories.", file=sys.stderr)
    compare_date = None
    snapshots = []
    if history_dir:
        today = date.today()
        current = plan_snapshot(scheduled, config.statuses, today)
        snapshots = [snap for snap in saved_snapshots if snap["date"] != current["date"]]
        snapshots.append(current)
        if since:
            baseline = pick_baseline(snapshots, today, None if since == "last" else since)
            if baseline:
                compare_date = baseline["date"]
                print(f"Comparing with the snapshot of {compare_date}.", file=sys.stderr)
            else:
                print(f"No earlier snapshot in {history_dir}, so there are no changes to show.", file=sys.stderr)
        os.makedirs(history_dir, exist_ok=True)
        snapshot_path = os.path.join(history_dir, f"plan-{current['date']}.json")
        with open(snapshot_path, "w", encoding="utf-8") as f:
            json.dump(current, f, indent=1)
        print(f"Wrote {snapshot_path}", file=sys.stderr)

    # Stories that left the plan come from older snapshots, which may not have their issue type
    removed = removed_stories(snapshots, {s["key"] for s in scheduled}, date.today())
    if removed:
        untyped = [r for r in removed if not r.get("issue_type_icon_url")]
        if untyped:
            found = fetch_stories_by_keys([r["key"] for r in untyped], warn_missing=False)
            for r in untyped:
                if r["key"] not in found:
                    print(f"Warning: story {r['key']} is no longer in Jira, so it has no type icon", file=sys.stderr)
                issue_type = (found.get(r["key"], {}).get("fields", {}).get("issuetype")) or {}
                r["issue_type"] = issue_type.get("name", "")
                r["issue_type_icon_url"] = issue_type.get("iconUrl", "")

    roadmap_epics = []
    for key in empty_epics:
        info = epics_info.get(key)
        if info and not has_component({COMPONENTS_FIELD: info.get("components", ())}, config.components):
            continue
        if not info or not (info["start"] or info["due"]):
            print(f"Warning: epic {key} has no stories and no start or due date, skipping", file=sys.stderr)
            continue
        if info["start"] and info["due"] and info["start"] > info["due"]:
            print(f"Warning: epic {key} starts after its due date, showing only its due date", file=sys.stderr)
            info = dict(info, start=info["due"])
        print(f"  Epic {key} has no stories yet, showing its dates from Jira", file=sys.stderr)
        roadmap_epics.append(info)

    # The epic rows follow the configuration file, or with use_backlog_order their Jira rank. With
    # group_by_space, they are sorted by the name of their Jira space first, so each space has its epics together.
    epic_order = list(config.epics)
    if config.use_backlog_order and epic_keys:
        print("Fetching the rank of the epics...", file=sys.stderr)
        epic_positions = fetch_backlog_order(epic_keys)

        def epic_sort_key(key):
            rank = epic_positions.get(key, len(epic_positions))
            if not config.group_by_space:
                return rank
            space = epics_info.get(key, {}).get("space", "")
            return (space == "", space.lower(), rank)
        epic_order = sorted(epic_keys, key=epic_sort_key)

    # Put the Jira issue type icons into the page, so it shows them without a Jira login
    epic_icon_url = find_epic_icon_url(story_data.values())
    icon_urls = [s["issue_type_icon_url"] for s in scheduled if s["issue_type_icon_url"]]
    icon_urls += [info["issue_type_icon_url"] for info in epics_info.values()
                  if info.get("group") and info.get("issue_type_icon_url")]
    icon_urls += [r["issue_type_icon_url"] for r in removed if r.get("issue_type_icon_url")]
    if epic_icon_url:
        icon_urls.append(epic_icon_url)
    # The avatars of the spaces, for their header rows
    if config.use_backlog_order and config.group_by_space:
        icon_urls += [info["space_avatar"] for info in epics_info.values() if info.get("space_avatar")]
    icon_images = {}
    if icon_urls:
        print(f"Downloading {len(set(icon_urls))} issue type icons...", file=sys.stderr)
        icon_images = fetch_icon_images(icon_urls)

    workload_until = workload_until_date(config.workload_until, now.date())
    if workload_until is not None and workload_until < now.date():
        print(f"Warning: workload_until {workload_until} is in the past, so the workload section is left out",
              file=sys.stderr)
    write_gantt_html(scheduled, config.statuses, config.dependencies, config.holidays, config.status_colors,
                     compare_date, snapshots, removed, icon_images, epic_icon_url, epics_info, roadmap_epics,
                     epic_order,
                     config.visuals, group_by_space=config.use_backlog_order and config.group_by_space,
                     keep_story_order=config.use_backlog_order, team=config.team, workdays=config.workdays,
                     now=now, show_age=config.show_age, columns=config.columns, budget=budget,
                     budget_statuses=config.budget_statuses,
                     workload=(workload_days(scheduled, config.team, config.workdays, now, workload_until)
                               if config.visuals["show_workload"] else None),
                     workload_segments=(workload_segments(scheduled, config.team, now, workload_until)
                                        if config.visuals["show_workload"] else None),
                     workload_until=workload_until, end_markers=config.end_markers)


def run_velocity(config_path, weeks):
    """Print the hours per story point of the team in each of the last full weeks, and in total.

    The hours are the team hours from the configuration file, without days off and holidays.
    The points are those of stories assigned to a team member that moved to a done status.
    A story with only an Original estimate counts as its hours divided by the configured velocity.
    A story without either counts as its hours in default_hours divided by that velocity.
    """
    config = load_gantt_config(config_path)
    end = date.today() - timedelta(days=date.today().weekday())  # Monday of the current week
    start = end - timedelta(weeks=weeks)

    print(f"Fetching the stories finished from {start} to {end - timedelta(days=1)}...", file=sys.stderr)
    week_starts = [start + timedelta(weeks=i) for i in range(weeks)]
    points = {w: 0.0 for w in week_starts}
    pointed = {w: 0 for w in week_starts}
    unpointed = {w: 0 for w in week_starts}
    unpointed_types = {}  # the number of issues without points per issue type, such as {"Bug": 2}
    from_hours = 0  # finished stories without points that count by their Original estimate
    extra = [config.processing_time_field] if config.processing_time_field else []
    for issue in fetch_finished_stories(start, end, config.issue_types, extra):
        fields = issue["fields"]
        if get_assignee(fields) not in config.team:
            continue
        # External work with a processing time is not work of the team
        if config.processing_time_field and fields.get(config.processing_time_field) is not None:
            continue
        done = date.fromisoformat((fields.get("statuscategorychangedate") or "")[:10] or start.isoformat())
        week = done - timedelta(days=done.weekday())
        if week not in points:
            continue
        story_points = get_story_points_numeric(fields)
        hours_estimate = get_hours_estimate(fields)
        if story_points is None and hours_estimate is not None:
            pointed[week] += 1
            from_hours += 1
            story_points = hours_estimate / config.velocity
        elif story_points is None:
            unpointed[week] += 1
            issue_type = (fields.get("issuetype") or {}).get("name") or "Story"
            unpointed_types[issue_type] = unpointed_types.get(issue_type, 0) + 1
            story_points = default_hours_for(fields, config) / config.velocity
        else:
            pointed[week] += 1
        points[week] += story_points

    def team_hours(first_day):
        return sum(hours_on(first_day + timedelta(days=i), avail)
                   for avail in config.team.values() for i in range(7))

    def ratio(hours, pts):
        return f"{hours / pts:.1f}" if pts else "-"

    print(f"{'Week':<10}  {'Hours':>6}  {'Stories':>7}  {'Points':>6}  {'Hours/point':>11}  {'No points':>9}")
    total_hours = total_points = total_pointed = total_unpointed = 0
    for week in week_starts:
        hours = team_hours(week)
        iso_year, iso_week, _ = week.isocalendar()
        label = f"{iso_year}-W{iso_week:02d}"
        print(f"{label:<10}  {hours:>6g}  {pointed[week]:>7}  {points[week]:>6.1f}  "
              f"{ratio(hours, points[week]):>11}  {unpointed[week]:>9}")
        total_hours += hours
        total_points += points[week]
        total_pointed += pointed[week]
        total_unpointed += unpointed[week]
    print(f"{'Total':<10}  {total_hours:>6g}  {total_pointed:>7}  {total_points:>6.1f}  "
          f"{ratio(total_hours, total_points):>11}  {total_unpointed:>9}")
    print()
    if total_points:
        print(f"Velocity over the last {weeks} weeks: {total_hours / total_points:.1f} hours per story point. "
              f"{config_path} uses {config.velocity}.")
    else:
        print(f"No stories with story points were finished in the last {weeks} weeks.")
    if from_hours:
        print(f"{from_hours} finished {'story' if from_hours == 1 else 'stories'} had an Original estimate but no "
              f"story points. {'It counts' if from_hours == 1 else 'Each counts'} as its estimated hours divided by "
              f"velocity {config.velocity:g}.")
    if total_unpointed:
        order = [name.lower() for name in config.issue_types]
        names = sorted(unpointed_types, key=lambda name: order.index(name.lower()) if name.lower() in order else len(order))
        counts = [f"{unpointed_types[name]} finished {issue_type_noun(name, unpointed_types[name])}" for name in names]
        listed = counts[0] if len(counts) == 1 else ", ".join(counts[:-1]) + " and " + counts[-1]
        rules = []
        for name in names:
            hours = config.default_hours_by_type.get(name.lower())
            if hours is not None:
                rules.append(f"A {name} counts as {hours / config.velocity:.1f} points: its {hours:g} hours in default_hours "
                             f"divided by velocity {config.velocity:g}.")
        default = (f"{config.default_hours / config.velocity:.1f} points: "
                   f"default_hours {config.default_hours:g} divided by velocity {config.velocity:g}.")
        if not rules:
            rules.append(f"Each counts as {default}")
        elif any(name.lower() not in config.default_hours_by_type for name in names):
            rules.append(f"The others count as {default}")
        print(f"{listed} had no story points. {' '.join(rules)}")


def run_export(fmt, config_path=None):
    """Fetch all stories of the project and print them as CSV or as an HTML table.

    The columns, their titles and the colors of the HTML rows come from [columns] and [status_colors]
    of config_path, or of gantt.toml when no path is given and that file exists.
    """
    for name in ("JIRA_EXCLUDE_STATUSES", "JIRA_HIGHLIGHT_RULES"):
        if os.environ.get(name):
            print(f"Warning: {name} in .env is no longer read; the export has every story, "
                  f"and the HTML export takes its colors from [status_colors] in gantt.toml",
                  file=sys.stderr)
    status_colors, columns = {}, DEFAULT_COLUMNS
    if config_path or os.path.exists("gantt.toml"):
        config = load_gantt_config(config_path or "gantt.toml")
        status_colors, columns = config.status_colors, config.columns
    print(f"Fetching stories from {JIRA_PROJECT}...", file=sys.stderr)
    issues = fetch_stories()
    print(f"Found {len(issues)} stories.", file=sys.stderr)

    # Build rows and resolve epics
    epic_cache = {}
    rows = []
    for issue in issues:
        key = issue["key"]
        status = issue["fields"].get("status", {}).get("name", "")
        epic_name = resolve_epic_for_issue(issue, epic_cache)

        hours = get_hours_estimate(issue["fields"])
        rows.append({
            "epic": epic_name,
            "story_id": key,
            "title": issue["fields"]["summary"],
            "status": status,
            "sprint": get_sprint(issue["fields"]),
            "points": get_story_points(issue["fields"]),
            "hours": "" if hours is None else f"{hours:g}".replace(".", ","),
            "assignee": get_assignee(issue["fields"]),
        })

    if fmt == "html":
        # Sort by sprint first (empty sprint last), then epic, then story key
        rows.sort(key=lambda r: (r["sprint"] == "", r["sprint"], r["epic"], r["story_id"]))
        write_html(rows, columns["export"], status_colors, columns["titles"])
    else:
        # CSV: sort by epic, then story key
        rows.sort(key=lambda r: (r["epic"], r["story_id"]))
        writer = csv.writer(sys.stdout, delimiter=";")
        writer.writerow([columns["titles"][name] for name in columns["export"]])
        writer.writerows([row[name] for name in columns["export"]] for row in rows)


def write_html(rows, columns, status_colors=None, titles=None):
    """Write rows as an HTML table with the story ID linked to Jira, each row in the color of its status.

    columns are the names of the columns in their order, and titles maps a name to its title, by default
    COLUMN_TITLES. status_colors maps a lowercase status name to a CSS color; rows of other statuses
    have no color.
    """
    titles = titles or COLUMN_TITLES
    status_colors = status_colors or {}
    status_classes = {name: f"status-color-{i}" for i, name in enumerate(status_colors)}
    print('<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">')
    print(f"<title>Stories of {html.escape(JIRA_PROJECT)} — {date.today()}</title>")
    print("<style>")
    print(PAGE_CSS)
    print("  .table tr:has(td):hover { background: var(--hover-background); }")
    for name, cls in status_classes.items():
        print(f"  .table tr.{cls} {{ background: {status_colors[name]}; }}")
    print("</style>")
    print("</head><body>")
    print('<table class="table">')
    print("<tr>" + "".join(f"<th>{html.escape(titles[c])}</th>" for c in columns) + "</tr>")
    for row in rows:
        cls = status_classes.get(str(row.get("status", "")).lower())
        print(f'<tr class="{cls}">' if cls else "<tr>", end="")
        for col in columns:
            val = html.escape(str(row[col]))
            if col == "story_id":
                url = f"{JIRA_URL}/browse/{row[col]}"
                print(f'<td><a href="{html.escape(url)}">{val}</a></td>', end="")
            else:
                print(f"<td>{val}</td>", end="")
        print("</tr>")
    print("</table>")
    print("</body></html>")


class _Tee(io.TextIOBase):
    """Write to several streams at once."""

    def __init__(self, *streams):
        self.streams = streams

    def write(self, text):
        for stream in self.streams:
            stream.write(text)
        return len(text)

    def flush(self):
        for stream in self.streams:
            stream.flush()


def build_gantt_page(config_path, history_dir=None, since=None):
    """Run the gantt command and return (HTML of the chart, None), or (None, error message)."""
    page, log = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(page), contextlib.redirect_stderr(_Tee(sys.stderr, log)):
            run_gantt(config_path, history_dir, since)
    except (Exception, SystemExit) as e:
        # Errors in the configuration print a message and exit; Jira errors raise an exception
        lines = [line for line in log.getvalue().splitlines() if line.strip()]
        if isinstance(e, (requests.ConnectionError, requests.Timeout)):
            message = network_error_message(e)
        elif isinstance(e, SystemExit) and lines:
            message = lines[-1]
        else:
            message = f"{type(e).__name__}: {e}"
        print(f"Refresh failed: {message}", file=sys.stderr)
        return None, message
    return page.getvalue(), None


def run_serve(config_path, history_dir, since, port, open_browser):
    """Serve the Gantt chart on localhost. Its refresh button fetches the stories from Jira again.

    With history_dir, each refresh also stores a plan snapshot and the chart as
    gantt-YYYY-MM-DD.html there, like generate-gantt.sh does.
    """
    state = {"page": None}
    lock = threading.Lock()

    def refresh():
        page, error = build_gantt_page(config_path, history_dir, since)
        if page is None:
            return error
        state["page"] = page
        if history_dir:
            path = os.path.join(history_dir, f"gantt-{date.today()}.html")
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(page)
            print(f"Wrote {path}", file=sys.stderr)
        return None

    class Handler(http.server.BaseHTTPRequestHandler):
        def send_text(self, status, text, content_type="text/plain"):
            body = text.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if urllib.parse.urlsplit(self.path).path not in ("/", "/index.html"):
                self.send_text(404, "Not found")
            elif state["page"] is None:
                self.send_text(503, "The chart is not ready. See the terminal for the error, "
                                    "then click refresh or restart the server.")
            else:
                self.send_text(200, state["page"], "text/html")

        def do_POST(self):
            # The custom header keeps other web sites from starting a refresh: browsers do not
            # send it across sites without a CORS answer, which this server never gives.
            if self.path != "/refresh" or self.headers.get("X-Jira-Smurf") != "refresh":
                self.send_text(404, "Not found")
                return
            if not lock.acquire(blocking=False):
                # A refresh is already running; wait for it instead of starting another one
                with lock:
                    pass
                self.send_text(200, "ok")
                return
            try:
                error = refresh()
            finally:
                lock.release()
            if error:
                self.send_text(500, error)
            else:
                self.send_text(200, "ok")

        def log_message(self, format, *args):
            pass  # keep the terminal for the progress of the refresh

    if history_dir:
        os.makedirs(history_dir, exist_ok=True)
    print("Building the chart...", file=sys.stderr)
    refresh()

    # Only this computer can open the chart: it shows Jira data, fetched with your token
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://localhost:{port}/"
    print(f"Serving the Gantt chart at {url} — press Ctrl+C to stop", file=sys.stderr)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
    finally:
        server.server_close()


def parse_since(value):
    """Return the --since value as a date, or "last" when it is "last"."""
    if value == "last":
        return value
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{value}' is not a date in the form YYYY-MM-DD")


def build_parser():
    parser = argparse.ArgumentParser(
        prog="jira_smurf.py",
        description="Export Jira Cloud stories as CSV or HTML, or plan them in a Gantt chart.",
    )
    parser.add_argument("--generate-config", metavar="FILE", nargs="?", const="gantt.toml",
                        help="write a planning configuration with the team, statuses and open epics from Jira "
                             "to FILE (default: gantt.toml); an existing file is never overwritten")
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

    csv_parser = subparsers.add_parser("csv", help="export all stories of the project as CSV")
    csv_parser.add_argument("-o", "--output", metavar="FILE", help="write to FILE instead of standard output")
    csv_parser.add_argument("-c", "--config", metavar="FILE",
                            help="planning configuration with the columns in [columns] "
                                 "(default: gantt.toml, when it exists)")

    html_parser = subparsers.add_parser("html", help="export all stories of the project as an HTML table")
    html_parser.add_argument("-o", "--output", metavar="FILE", help="write to FILE instead of standard output")
    html_parser.add_argument("-c", "--config", metavar="FILE",
                             help="planning configuration with the columns in [columns] and the row colors "
                                  "in [status_colors] (default: gantt.toml, when it exists)")

    gantt_parser = subparsers.add_parser("gantt", help="schedule the configured stories and write a Gantt chart")
    gantt_parser.add_argument("-c", "--config", metavar="FILE", default="gantt.toml",
                              help="planning configuration (default: gantt.toml)")
    gantt_parser.add_argument("-o", "--output", metavar="FILE", help="write to FILE instead of standard output")
    gantt_parser.add_argument("--history", metavar="DIR",
                              help="store a snapshot of the plan in DIR, and show the changes and the trend "
                                   "from the snapshots there")
    gantt_parser.add_argument("--since", metavar="YYYY-MM-DD", nargs="?", const="last", type=parse_since,
                              help="compare with the latest snapshot on or before this date when the chart opens; "
                                   "without a date, with the latest snapshot before the current day")

    serve_parser = subparsers.add_parser("serve", help="serve the Gantt chart on localhost, with a button to refresh it from Jira")
    serve_parser.add_argument("-c", "--config", metavar="FILE", default="gantt.toml",
                              help="planning configuration (default: gantt.toml)")
    serve_parser.add_argument("--history", metavar="DIR",
                              help="on each refresh, store a snapshot of the plan and the chart in DIR, and show "
                                   "the changes and the trend from the snapshots there")
    serve_parser.add_argument("--since", metavar="YYYY-MM-DD", nargs="?", const="last", type=parse_since,
                              help="compare with the latest snapshot on or before this date when the chart opens; "
                                   "without a date, with the latest snapshot before the current day")
    serve_parser.add_argument("--port", metavar="N", type=int, default=8000, help="port to listen on (default: 8000)")
    serve_parser.add_argument("--no-open", action="store_true", help="do not open the chart in the browser")

    velocity_parser = subparsers.add_parser("velocity", help="measure the hours per story point of the last weeks")
    velocity_parser.add_argument("-c", "--config", metavar="FILE", default="gantt.toml",
                                 help="planning configuration with the team (default: gantt.toml)")
    velocity_parser.add_argument("--weeks", metavar="N", type=int, default=8,
                                 help="number of full weeks to look back, not counting the current week (default: 8)")

    subparsers.add_parser("fields", help="list the numeric fields of one story, to find the story points field")
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    if args.generate_config and args.command:
        parser.error("--generate-config cannot be combined with a command")
    if not args.generate_config and not args.command:
        parser.error("choose a command, or use --generate-config")
    if getattr(args, "since", None) and not args.history:
        parser.error("--since needs --history")
    if args.command == "velocity" and args.weeks < 1:
        parser.error("--weeks must be 1 or more")
    validate_config()

    if args.generate_config:
        generate_config(args.generate_config)
        return
    if args.command == "fields":
        discover_fields()
        return
    if args.command == "velocity":
        run_velocity(args.config, args.weeks)
        return
    if args.command == "serve":
        run_serve(args.config, args.history, args.since, args.port, not args.no_open)
        return

    output = open(args.output, "w", encoding="utf-8", newline="") if args.output else sys.stdout
    try:
        with contextlib.redirect_stdout(output):
            if args.command == "gantt":
                run_gantt(args.config, args.history, args.since)
            else:
                run_export(args.command, getattr(args, "config", None))
    finally:
        if args.output:
            output.close()
    if args.output:
        print(f"Wrote {args.output}", file=sys.stderr)


if __name__ == "__main__":
    try:
        main()
    except (requests.ConnectionError, requests.Timeout) as e:
        print(network_error_message(e), file=sys.stderr)
        sys.exit(1)
