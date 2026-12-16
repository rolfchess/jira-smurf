"""Builds the demo Gantt chart from made-up Jira data, without a Jira connection.

Writes demo/plannings/gantt.html as the chart of 2026-11-13, compared with the plan of 2026-11-10, and
the CSV export, the HTML export and the velocity of the same stories as stories.csv, stories.html and
velocity.txt.
"""

import contextlib
import os
import shutil
import sys
from datetime import date, datetime, time
from urllib.parse import quote

os.environ.update({
    "JIRA_URL": "https://example.atlassian.net",
    "JIRA_EMAIL": "demo@example.com",
    "JIRA_API_TOKEN": "demo",
    "JIRA_PROJECT": "SHOP",
    "JIRA_STORY_POINTS_FIELD": "customfield_10016",
    "JIRA_SPRINT_FIELD": "customfield_10020",
    # The demo blanks these settings, so a local .env cannot change its files
    "JIRA_EXCLUDE_STATUSES": "",
    "JIRA_HIGHLIGHT_RULES": "",
})
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import jira_smurf as js  # noqa: E402

CONFIG = os.path.join(HERE, "demo.toml")
D = date.fromisoformat


def icon(color, shape):
    svg = (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'>"
           f"<rect width='16' height='16' rx='3' fill='{color}'/>{shape}</svg>")
    return "data:image/svg+xml," + quote(svg)


ICONS = {
    "Story": icon("#63ba3c", "<path d='M5 4h6v8l-3-2-3 2z' fill='#fff'/>"),
    "Bug": icon("#e5493a", "<circle cx='8' cy='8' r='3.5' fill='#fff'/>"),
    "Task": icon("#4bade8", "<path d='M4.5 8.5l2.3 2.3 4.7-5' stroke='#fff' stroke-width='2' fill='none'/>"),
    "Epic": icon("#904ee2", "<path d='M9 3L5 9h3l-1 4 4-6H8z' fill='#fff'/>"),
}
ICON_URL = {name: f"https://example.atlassian.net/icons/{name.lower()}.svg" for name in ICONS}

EPICS = {
    "SHOP-1": {"name": "Customer sign-up", "due": "2026-12-04", "paid": True},
    "SHOP-2": {"name": "Shopping cart", "due": ""},
    "SHOP-3": {"name": "Invoice export", "due": "2026-12-18", "paid": True},
    "SHOP-4": {"name": "Mobile layout", "due": ""},
    "SHOP-5": {"name": "Loyalty programme", "start": "2027-01-11", "due": "2027-02-26"},
    "SHOP-6": {"name": "Product search", "due": ""},
    "SHOP-7": {"name": "Product pages", "due": ""},
}

# Epic status in Jira, and Original estimate in hours (SHOP-2 has 30 points, so 240 hours, and goes over it)
STATUS = {"SHOP-1": "Done", "SHOP-2": "In Development", "SHOP-3": "To Do", "SHOP-4": "In Development",
          "SHOP-5": "To Do", "SHOP-6": "To Do"}
ESTIMATE = {"SHOP-1": 200, "SHOP-2": 150, "SHOP-3": 170, "SHOP-4": 100}

# Hours logged on each epic per week, as {Monday: hours}, made up to fit the dates of its stories
WORKLOG_HOURS = {
    "SHOP-1": {"2026-09-07": 30, "2026-09-14": 40, "2026-09-21": 26, "2026-09-28": 6, "2026-10-26": 4,
               "2026-11-02": 22, "2026-11-09": 30},
    "SHOP-2": {"2026-09-07": 18, "2026-09-14": 26, "2026-09-21": 32, "2026-09-28": 24, "2026-10-05": 20,
               "2026-10-12": 16, "2026-10-19": 28, "2026-10-26": 24, "2026-11-02": 30, "2026-11-09": 26},
    "SHOP-3": {"2026-09-14": 12, "2026-09-21": 16, "2026-10-12": 10, "2026-11-02": 8},
    "SHOP-4": {"2026-09-14": 10, "2026-09-21": 14, "2026-09-28": 6, "2026-11-09": 8},
}

# key: (epic, type, title, points, assignee, created, status history, options)
# The options "hours" is the Original estimate in hours; with points too, the points count in the plan
STORIES = {
    "SHOP-11": ("SHOP-1", "Story", "Sign-up form", 5, "Alice Baker", "2026-08-20",
                [("2026-09-07", "In Progress"), ("2026-09-14", "Done")], {}),
    "SHOP-12": ("SHOP-1", "Story", "Email verification", 3, "Bob Carter", "2026-08-20",
                [("2026-09-15", "In Progress"), ("2026-09-23", "Done")], {}),
    "SHOP-13": ("SHOP-1", "Story", "Password rules", 2, "Alice Baker", "2026-08-25",
                [("2026-09-16", "In Progress"), ("2026-09-21", "Done")], {}),
    "SHOP-14": ("SHOP-1", "Story", "Welcome email", 2, "Alice Baker", "2026-09-01",
                [("2026-11-03", "Implementation"), ("2026-11-09", "Code Review"),
                 ("2026-11-11", "Implementation")], {}),
    "SHOP-15": ("SHOP-1", "Story", "Log in with Google", 8, "Carol Dixon", "2026-10-20",
                [("2026-11-09", "Implementation")], {"due": "2026-12-02"}),
    "SHOP-16": ("SHOP-1", "Story", "Accept the terms of use", None, None, "2026-11-12", [], {"hours": 6}),
    "SHOP-21": ("SHOP-2", "Story", "Cart page", 5, "Bob Carter", "2026-08-28",
                [("2026-09-24", "In Progress"), ("2026-10-05", "Done")], {}),
    "SHOP-22": ("SHOP-2", "Story", "Change quantities in the cart", 3, "Bob Carter", "2026-08-28",
                [("2026-10-06", "In Progress"), ("2026-10-14", "Done")], {}),
    "SHOP-23": ("SHOP-2", "Story", "Discount codes", 3, "Dave Evans", "2026-09-10",
                [("2026-10-26", "Implementation")], {}),
    "SHOP-24": ("SHOP-2", "Story", "Save the cart for later", 3, None, "2026-09-10", [],
                {"blocked_by": ["SHOP-23"]}),
    "SHOP-25": ("SHOP-2", "Story", "Shipping costs", 5, None, "2026-09-12", [],
                {"points_before": ("2026-11-12", 3)}),
    "SHOP-26": ("SHOP-2", "Story", "Connect the payment provider", 8, "Carol Dixon", "2026-09-12",
                [("2026-11-11", "Blocked")], {"paid": True}),
    "SHOP-27": ("SHOP-2", "Story", "Order confirmation page", 3, None, "2026-09-12", [],
                {"blocked_by": ["SHOP-26"]}),
    "SHOP-31": ("SHOP-3", "Story", "PDF invoice", 5, "Alice Baker", "2026-09-01",
                [("2026-10-13", "In Progress"), ("2026-10-22", "Code Review"), ("2026-10-28", "Done")], {}),
    "SHOP-32": ("SHOP-3", "Story", "CSV export", 3, None, "2026-09-01",
                [("2026-10-20", "Ready for Development")], {}),
    "SHOP-33": ("SHOP-3", "Story", "Send invoices to the accounting system", 8, None, "2026-09-01", [],
                {"blocked_by": ["SHOP-32"]}),
    "SHOP-34": ("SHOP-3", "Story", "Credit notes", None, None, "2026-10-21", [],
                {"due": "2026-11-20", "hours": 12}),
    "SHOP-35": ("SHOP-3", "Story", "Invoice as XML", 5, None, "2026-09-01", [],
                {"deleted": "2026-11-12"}),
    "SHOP-36": ("SHOP-3", "Story", "Payment reminders", 5, None, "2026-11-06", [], {}),
    "SHOP-41": ("SHOP-4", "Story", "Header on small screens", 2, "Dave Evans", "2026-09-05",
                [("2026-10-01", "In Progress"), ("2026-10-08", "Done")], {}),
    "SHOP-42": ("SHOP-4", "Story", "Product grid on phones", 5, None, "2026-09-05", [], {"hours": 32}),
    "SHOP-43": ("SHOP-4", "Story", "Touch-friendly cart", 3, None, "2026-09-05", [],
                {"blocked_by": ["SHOP-24"]}),
    "SHOP-44": ("SHOP-4", "Story", "Swipe through product photos", 3, None, "2026-09-05", [], {}),
    "SHOP-51": ("SHOP-5", "Story", "Points for each order", 5, None, "2026-10-15", [], {}),
    "SHOP-52": ("SHOP-5", "Story", "Points balance page", 3, None, "2026-10-15", [], {}),
    "SHOP-53": ("SHOP-5", "Story", "Pay with points at checkout", 8, None, "2026-10-15", [],
                {"blocked_by": ["SHOP-51"]}),
    "SHOP-54": ("SHOP-5", "Story", "Loyalty emails", 3, None, "2026-10-15", [], {}),
    "SHOP-61": ("SHOP-6", "Story", "Search box", 3, None, "2026-09-20", [], {}),
    "SHOP-62": ("SHOP-6", "Story", "Filter by price and brand", 3, None, "2026-09-20", [],
                {"points_before": ("2026-11-12", 8)}),
    "SHOP-63": ("SHOP-6", "Story", "Search suggestions", 5, None, "2026-09-20", [],
                {"blocked_by": ["SHOP-61"]}),
    "SHOP-64": ("SHOP-6", "Story", "Sort the results", 2, None, "2026-09-20", [], {}),
    "SHOP-71": ("SHOP-7", "Story", "Product page layout", 5, "Alice Baker", "2026-08-20",
                [("2026-09-10", "In Progress"), ("2026-09-16", "Done")], {}),
    "SHOP-72": ("SHOP-7", "Story", "Product photos", 3, "Bob Carter", "2026-08-20",
                [("2026-09-14", "In Progress"), ("2026-09-18", "Done")], {}),
    "SHOP-73": ("SHOP-7", "Story", "Product reviews", 8, "Carol Dixon", "2026-08-20",
                [("2026-09-14", "In Progress"), ("2026-09-22", "Done")], {}),
    "SHOP-74": ("SHOP-7", "Story", "Stock indicator", 5, "Dave Evans", "2026-08-20",
                [("2026-09-21", "In Progress"), ("2026-09-25", "Done")], {}),
    "SHOP-75": ("SHOP-7", "Story", "Size chart", 2, "Alice Baker", "2026-08-20",
                [("2026-09-28", "In Progress"), ("2026-09-29", "Done")], {}),
    "SHOP-76": ("SHOP-7", "Story", "Related products", 5, "Bob Carter", "2026-08-20",
                [("2026-09-24", "In Progress"), ("2026-10-01", "Done")], {}),
    "SHOP-77": ("SHOP-7", "Story", "Product videos", 8, "Carol Dixon", "2026-08-20",
                [("2026-09-23", "In Progress"), ("2026-10-02", "Done")], {}),
    "SHOP-78": ("SHOP-7", "Story", "Wish list", 3, "Dave Evans", "2026-08-20",
                [("2026-10-05", "In Progress"), ("2026-10-07", "Done")], {}),
    "SHOP-79": ("SHOP-7", "Story", "Share a product", 5, "Alice Baker", "2026-08-20",
                [("2026-10-05", "In Progress"), ("2026-10-09", "Done")], {}),
    "SHOP-80": ("SHOP-7", "Story", "Compare products", 5, "Bob Carter", "2026-08-20",
                [("2026-10-08", "In Progress"), ("2026-10-13", "Done")], {}),
    "SHOP-81": ("SHOP-7", "Story", "Recently viewed products", 8, "Carol Dixon", "2026-08-20",
                [("2026-10-07", "In Progress"), ("2026-10-16", "Done")], {}),
    "SHOP-82": ("SHOP-7", "Story", "Price history", 3, "Dave Evans", "2026-08-20",
                [("2026-10-15", "In Progress"), ("2026-10-20", "Done")], {}),
    "SHOP-83": ("SHOP-7", "Story", "Questions about a product", 5, "Alice Baker", "2026-08-20",
                [("2026-10-19", "In Progress"), ("2026-10-23", "Done")], {}),
    "SHOP-84": ("SHOP-7", "Story", "Delivery estimate", 8, "Carol Dixon", "2026-08-20",
                [("2026-10-19", "In Progress"), ("2026-10-27", "Done")], {}),
    "SHOP-85": ("SHOP-7", "Story", "Colour variants", 5, "Bob Carter", "2026-08-20",
                [("2026-10-26", "In Progress"), ("2026-10-30", "Done")], {}),
    "SHOP-86": ("SHOP-7", "Story", "Product badges", 3, "Dave Evans", "2026-08-20",
                [("2026-10-29", "In Progress"), ("2026-11-03", "Done")], {}),
    "SHOP-87": ("SHOP-7", "Story", "Alert when back in stock", 8, "Carol Dixon", "2026-08-20",
                [("2026-10-28", "In Progress"), ("2026-11-05", "Done")], {}),
    "SHOP-88": ("SHOP-7", "Story", "Breadcrumbs", None, "Alice Baker", "2026-08-20",
                [("2026-11-04", "In Progress"), ("2026-11-06", "Done")], {}),
    "SHOP-90": (None, "Bug", "Login times out after 5 minutes", 2, "Bob Carter", "2026-11-11",
                [("2026-11-11", "Implementation")], {}),
    "SHOP-92": (None, "Bug", "Prices round to the wrong cent", 1, None, "2026-11-12", [], {}),
    "SHOP-91": (None, "Task", "Upgrade the database", 3, None, "2026-10-02", [], {}),
}

AS_OF = date.today()


def exists(key):
    epic, _, _, _, _, created, _, options = STORIES[key]
    return D(created) <= AS_OF and not ("deleted" in options and D(options["deleted"]) <= AS_OF)


def status_changes(key):
    return [(D(day), status) for day, status in STORIES[key][6] if D(day) <= AS_OF]


def issue(key):
    epic, kind, title, points, assignee, created, _, options = STORIES[key]
    if "points_before" in options and AS_OF < D(options["points_before"][0]):
        points = options["points_before"][1]
    changes = status_changes(key)
    fields = {
        "summary": title,
        "status": {"name": changes[-1][1] if changes else "To Do"},
        "assignee": {"displayName": assignee} if assignee and changes else None,
        "customfield_10016": points,
        "customfield_10020": None,
        "duedate": options.get("due"),
        "timeoriginalestimate": options["hours"] * 3600 if "hours" in options else None,
        "created": created + "T09:00:00.000+0100",
        "issuetype": {"name": kind, "iconUrl": ICON_URL[kind]},
        "issuelinks": [{"type": {"name": "Blocks"}, "inwardIssue": {"key": first}}
                       for first in options.get("blocked_by", [])],
        "customfield_10410": {"value": "Yes" if options.get("paid") else "No"},
    }
    if epic:
        fields["parent"] = {"key": epic, "fields": {
            "summary": EPICS[epic]["name"], "issuetype": {"name": "Epic", "iconUrl": ICON_URL["Epic"]}}}
    return {"key": key, "fields": fields}


def fetch_stories_for_epic(epic_key, start_date_field=None, issue_types=None, extra_fields=()):
    return [issue(key) for key, s in STORIES.items() if s[0] == epic_key and exists(key)]


def fetch_stories():
    return [issue(key) for key, s in STORIES.items() if s[1] == "Story" and exists(key)]


def fetch_finished_stories(start, end, issue_types=("Story",), extra_fields=()):
    types = [name.lower() for name in issue_types]
    result = []
    for key, s in STORIES.items():
        changes = status_changes(key)
        if s[1].lower() not in types or not exists(key) or not changes or changes[-1][1] != "Done":
            continue
        if start <= changes[-1][0] < end:
            finished = issue(key)
            finished["fields"]["statuscategorychangedate"] = f"{changes[-1][0]}T12:00:00.000+0100"
            result.append(finished)
    return result


def fetch_stories_by_keys(keys, warn_missing=True, start_date_field=None, extra_fields=()):
    return {key: issue(key) for key in keys if key in STORIES and exists(key)}


def fetch_epics(epic_keys, start_date_field=None, badges=(), field_names=None):
    result = {}
    for key in epic_keys:
        epic = EPICS[key]
        fields = {"issuetype": {"name": "Epic"}, "customfield_10410": {"value": "Yes" if epic.get("paid") else "No"}}
        result[key] = {"key": key, "name": epic["name"], "start": epic.get("start", ""),
                       "space": "Webshop" if key in ("SHOP-1", "SHOP-2", "SHOP-5", "SHOP-6") else "Billing",
                       "space_avatar": "", "due": epic["due"], "status": STATUS[key],
                       "original_estimate": ESTIMATE.get(key),
                       "badges": js.issue_badges(fields, badges, field_names or {})}
    return result


def no_jira(*args, **kwargs):
    raise RuntimeError("the demo does not call Jira")


js.jira_get = no_jira
js.jira_post = no_jira
js.fetch_stories = fetch_stories
js.fetch_finished_stories = fetch_finished_stories
js.fetch_stories_for_epic = fetch_stories_for_epic
js.fetch_stories_by_keys = fetch_stories_by_keys
js.fetch_sprint_stories = lambda include_open, include_future, start_date_field=None, issue_types=None: []
js.fetch_status_changes = status_changes
js.fetch_all_status_changes = lambda issues: {i["key"]: status_changes(i["key"]) for i in issues}
js.fetch_backlog_order = lambda keys: {key: i for i, key in enumerate(sorted(keys))}
js.fetch_jira_fields = lambda: [{"id": "customfield_10410", "name": "Paid Feature"}]
js.fetch_epics = fetch_epics
js.fetch_groups = lambda epic_keys, group_types, group_links: {}  # the demo epics are no groups
js.fetch_epic_worklog_hours = lambda epic_keys: {
    key: {D(day): float(hours) for day, hours in WORKLOG_HOURS.get(key, {}).items()} for key in epic_keys}
js.fetch_icon_images = lambda urls: {ICON_URL[name]: uri for name, uri in ICONS.items()}


class FakeDate(date):
    @classmethod
    def today(cls):
        return AS_OF


class FakeDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls.combine(AS_OF, time(10), tz)


js.date = FakeDate
js.datetime = FakeDatetime

# Every run makes the plans of five days again, for the comparison and the trend chart
history = os.path.join(HERE, "plannings")
shutil.rmtree(history, ignore_errors=True)
os.makedirs(history)
for run_date in ("2026-10-02", "2026-10-16", "2026-10-30", "2026-11-10", "2026-11-13"):
    AS_OF = D(run_date)
    with open(os.path.join(history, "gantt.html"), "w", encoding="utf-8") as f, contextlib.redirect_stdout(f):
        js.run_gantt(CONFIG, history, D("2026-11-10") if run_date == "2026-11-13" else None)

# The exports and the velocity use the same stories, on the day of the last plan. The velocity names
# its configuration file, so the run uses a path relative to the root of the repository.
os.chdir(os.path.dirname(HERE))
for name, write in (("stories.csv", lambda: js.run_export("csv", "demo/demo.toml")),
                    ("stories.html", lambda: js.run_export("html", "demo/demo.toml")),
                    ("velocity.txt", lambda: js.run_velocity("demo/demo.toml", 8))):
    with open(os.path.join(history, name), "w", encoding="utf-8", newline="") as f, contextlib.redirect_stdout(f):
        write()
