"""Tests that the tool works with Jira Data Center: it finds out the type of site, logs in, searches, and
turns the answers into the Cloud form."""
import io
import os
import tempfile
import unittest
from datetime import date
from unittest import mock

import requests

from tests.helpers import js
import import_hours as ih


def answer(status=200, data=None):
    """Return a fake requests answer with the given status and JSON data."""
    resp = mock.Mock(status_code=status, content=b"{}" if data is not None else b"")
    resp.json.return_value = data
    if status >= 400:
        resp.raise_for_status.side_effect = requests.HTTPError(response=resp)
    else:
        resp.raise_for_status.return_value = None
    return resp


class SiteCase(unittest.TestCase):
    """Sets the Jira settings for one test and puts the Cloud settings of the other tests back afterwards."""
    url = "https://jira.example.com"
    cloud = False
    epic_link = "customfield_10100"

    def setUp(self):
        names = ("JIRA_URL", "JIRA_EMAIL", "JIRA_USERNAME", "JIRA_DEPLOYMENT", "EPIC_LINK_SETTING",
                 "_cloud", "_api_url", "_epic_link_field")
        saved = {name: getattr(js, name) for name in names}
        self.addCleanup(lambda: [setattr(js, name, value) for name, value in saved.items()])
        js.JIRA_URL, js.JIRA_USERNAME, js.JIRA_DEPLOYMENT, js.EPIC_LINK_SETTING = self.url, "", "", ""
        js._cloud, js._api_url, js._epic_link_field = self.cloud, None, self.epic_link


class DetectionTest(SiteCase):
    cloud = None

    def test_setting_wins(self):
        js.JIRA_DEPLOYMENT = "datacenter"
        with mock.patch.object(js.requests, "get") as get:
            self.assertFalse(js.is_cloud())
        get.assert_not_called()

    def test_atlassian_net_is_cloud_without_a_call(self):
        js.JIRA_URL = "https://shop.atlassian.net"
        with mock.patch.object(js.requests, "get") as get:
            self.assertTrue(js.is_cloud())
        get.assert_not_called()

    def test_server_info_names_the_deployment(self):
        with mock.patch.object(js.requests, "get", return_value=answer(data={"deploymentType": "Server"})) as get:
            self.assertFalse(js.is_cloud())
        self.assertEqual(get.call_args.args[0], "https://jira.example.com/rest/api/2/serverInfo")

    def test_server_info_behind_a_login_means_data_center(self):
        with mock.patch.object(js.requests, "get", return_value=answer(401)):
            self.assertFalse(js.is_cloud())

    def test_unreachable_server_gets_the_network_message(self):
        with mock.patch.object(js.requests, "get", side_effect=requests.ConnectionError("refused")):
            with self.assertRaises(requests.ConnectionError):
                js.is_cloud()

    def test_other_errors_ask_for_the_setting(self):
        with mock.patch.object(js.requests, "get", return_value=answer(500)), \
                mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            js.is_cloud()


class LoginTest(SiteCase):
    def test_personal_access_token(self):
        self.assertEqual(js.jira_auth(), {"headers": {"Authorization": "Bearer demo"}})

    def test_username_and_password(self):
        js.JIRA_USERNAME = "alice"
        self.assertEqual(js.jira_auth(), {"auth": ("alice", "demo")})

    def test_requests_use_api_version_2_on_the_site(self):
        with mock.patch.object(js.requests, "request", return_value=answer(data={"ok": 1})) as request:
            js.jira_request("GET", "myself")
        self.assertEqual(request.call_args.args[:2], ("GET", "https://jira.example.com/rest/api/2/myself"))

    def test_email_is_not_required(self):
        with mock.patch.dict("os.environ", {"JIRA_EMAIL": ""}):
            js.validate_config()

    def test_cloud_still_needs_the_email(self):
        js._cloud = True
        with mock.patch.dict("os.environ", {"JIRA_EMAIL": ""}), mock.patch("sys.stderr"), \
                self.assertRaises(SystemExit):
            js.validate_config()

    def test_an_unknown_deployment_is_an_error(self):
        js.JIRA_DEPLOYMENT = "mainframe"
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            js.validate_config()


class CloudSearchTest(SiteCase):
    url = "https://example.atlassian.net"
    cloud = True
    epic_link = js.CLOUD_EPIC_LINK_FIELD

    def test_pages_with_a_token_in_a_post(self):
        # In a GET the JQL is part of the address, and a long key list makes Jira answer 414
        keys = [f"SHOP-{n}" for n in range(1, 1001)]
        pages = [{"issues": [{"key": "SHOP-1", "fields": {}}], "nextPageToken": "t2"},
                 {"issues": [{"key": "SHOP-2", "fields": {}}]}]
        with mock.patch.object(js, "jira_post", side_effect=pages) as post, \
                mock.patch.object(js, "jira_get") as get:
            issues = js.search_keys(keys, "summary", order_by="Rank ASC")
        get.assert_not_called()
        self.assertEqual([issue["key"] for issue in issues], ["SHOP-1", "SHOP-2"])
        first, second = (call.args for call in post.call_args_list)
        self.assertEqual(first[0], "search/jql")
        self.assertIn("SHOP-1000", first[1]["jql"])
        self.assertEqual(first[1]["fields"], ["summary"])
        self.assertNotIn("nextPageToken", first[1])
        self.assertEqual(second[1]["nextPageToken"], "t2")


class SearchTest(SiteCase):
    def test_pages_with_start_at_in_a_post(self):
        pages = [{"issues": [{"key": "SHOP-1", "fields": {}}], "total": 2},
                 {"issues": [{"key": "SHOP-2", "fields": {}}], "total": 2}]
        with mock.patch.object(js, "jira_post", side_effect=pages) as post:
            issues = js.search_all_issues("project = SHOP", "summary,customfield_10014")
        self.assertEqual([issue["key"] for issue in issues], ["SHOP-1", "SHOP-2"])
        first, second = (call.args for call in post.call_args_list)
        self.assertEqual(first[0], "search")
        self.assertEqual(first[1]["fields"], ["summary", "customfield_10100"])
        self.assertEqual((first[1]["startAt"], second[1]["startAt"]), (0, 1))

    def test_limit(self):
        with mock.patch.object(js, "jira_post", return_value={"issues": [{"key": "SHOP-1", "fields": {}}],
                                                              "total": 5}) as post:
            self.assertEqual(len(js.search_all_issues("project = SHOP", "summary", limit=1)), 1)
        self.assertEqual(post.call_args.args[1]["maxResults"], 1)

    def test_answers_come_in_the_cloud_form(self):
        sprint = ("com.atlassian.greenhopper.service.sprint.Sprint@1f2e[id=3,rapidViewId=1,state=ACTIVE,"
                  "name=Sprint 3,startDate=2026-12-01T09:00:00.000Z,endDate=<null>,goal=Fix login, state=later]")
        page = {"issues": [{"key": "SHOP-1", "fields": {"customfield_10100": "SHOP-9", js.SPRINT_FIELD: [sprint]}}],
                "total": 1}
        with mock.patch.object(js, "jira_post", return_value=page):
            fields = js.search_all_issues("project = SHOP", "summary")[0]["fields"]
        self.assertEqual(fields["customfield_10014"], "SHOP-9")
        self.assertNotIn("customfield_10100", fields)
        self.assertEqual(fields[js.SPRINT_FIELD], [{
            "id": 3, "rapidViewId": "1", "state": "active", "name": "Sprint 3",
            "startDate": "2026-12-01T09:00:00.000Z", "endDate": None, "goal": "Fix login, state=later"}])
        self.assertEqual(js.get_sprint(fields), "Sprint 3")
        self.assertTrue(js.in_active_sprint(fields))

    def test_the_cloud_form_is_left_alone(self):
        sprint = {"id": 3, "name": "Sprint 3", "state": "active"}
        fields = {js.SPRINT_FIELD: [sprint, "unreadable"]}
        js.cloud_fields(fields)
        self.assertEqual(fields[js.SPRINT_FIELD], [sprint])

    def test_a_single_issue_comes_in_the_cloud_form(self):
        with mock.patch.object(js, "jira_request", return_value={"key": "SHOP-1",
                                                                 "fields": {"customfield_10100": "SHOP-9"}}) as req:
            issue = js.jira_get("issue/SHOP-1", {"fields": "summary,customfield_10014"})
        self.assertEqual(issue["fields"], {"customfield_10014": "SHOP-9"})
        self.assertEqual(req.call_args.kwargs["params"]["fields"], "summary,customfield_10100")


class EpicLinkTest(SiteCase):
    epic_link = None

    def test_a_failed_lookup_is_tried_again_in_the_next_run(self):
        fields = [{"id": "customfield_10100", "schema": {"custom": "com.pyxis.greenhopper.jira:gh-epic-link"}}]
        with mock.patch.object(js, "jira_request", side_effect=[requests.ConnectionError("down"), fields]), \
                mock.patch("sys.stderr"):
            self.assertEqual(js.epic_link_field(), "")
            self.assertEqual(js.epic_link_field(), "customfield_10100")

    def test_the_parent_is_not_the_epic(self):
        js._epic_link_field = "customfield_10100"
        fields = {"parent": {"key": "SHOP-5", "fields": {"summary": "A story"}}, "customfield_10100": "SHOP-9"}
        js.cloud_fields(fields)
        self.assertEqual(fields, {"customfield_10014": "SHOP-9"})

    def test_the_field_is_found_by_its_type(self):
        fields = [{"id": "summary", "schema": {}},
                  {"id": "customfield_10100", "schema": {"custom": "com.pyxis.greenhopper.jira:gh-epic-link"}}]
        with mock.patch.object(js, "jira_request", return_value=fields):
            self.assertEqual(js.epic_link_field(), "customfield_10100")

    def test_the_setting_wins(self):
        js.EPIC_LINK_SETTING = "customfield_12345"
        with mock.patch.object(js, "jira_request") as request:
            self.assertEqual(js.epic_link_field(), "customfield_12345")
        request.assert_not_called()

    def test_a_missing_field_is_reported(self):
        with mock.patch.object(js, "jira_request", return_value=[]), mock.patch("sys.stderr"):
            self.assertEqual(js.epic_link_field(), "")

    def test_epics_are_not_searched_by_parent(self):
        with mock.patch.object(js, "search_all_issues", return_value=[{"key": "SHOP-1"}]) as search:
            js.fetch_stories_for_epic("SHOP-9")
        self.assertTrue(search.call_args_list[0].args[0].startswith('"Epic Link" = SHOP-9'))


class SearchKeysTest(SiteCase):
    def test_unknown_keys_are_left_out(self):
        refused = requests.HTTPError(response=mock.Mock(status_code=400))
        searches = [refused, [{"key": "SHOP-1", "fields": {}}]]

        def fake_get(path, params=None):
            if path == "issue/SHOP-2":
                raise requests.HTTPError(response=mock.Mock(status_code=404))
            return {"key": "SHOP-1"}

        with mock.patch.object(js, "search_all_issues", side_effect=searches) as search, \
                mock.patch.object(js, "jira_get", side_effect=fake_get):
            issues = js.search_keys(["SHOP-1", "SHOP-2"], "summary", order_by="Rank ASC")
        self.assertEqual([issue["key"] for issue in issues], ["SHOP-1"])
        self.assertEqual(search.call_args.args[0], "key in (SHOP-1) ORDER BY Rank ASC")

    def test_other_errors_are_raised(self):
        with mock.patch.object(js, "search_all_issues",
                               side_effect=requests.HTTPError(response=mock.Mock(status_code=500))):
            with self.assertRaises(requests.HTTPError):
                js.search_keys(["SHOP-1"], "summary")

    def test_a_long_list_is_searched_in_parts_unless_it_is_sorted(self):
        keys = [f"SHOP-{n}" for n in range(1, 151)]
        with mock.patch.object(js, "search_all_issues", return_value=[]) as search:
            js.search_keys(keys, "summary")
            self.assertEqual(search.call_count, 2)
            js.search_keys(keys, "summary", order_by="Rank ASC")
            self.assertEqual(search.call_count, 3)


class HistoryTest(SiteCase):
    histories = [{"created": "2026-12-01T10:00:00.000+0100", "items": [{"field": "status", "toString": "In Progress"}]},
                 {"created": "2026-12-03T10:00:00.000+0100", "items": [{"field": "status", "toString": "Done"}]}]

    def test_one_issue_uses_expand(self):
        with mock.patch.object(js, "jira_request", return_value={"changelog": {"histories": self.histories}}) as req:
            changes = js.fetch_status_changes("SHOP-1")
        self.assertEqual(req.call_args.kwargs["params"]["expand"], "changelog")
        self.assertEqual(changes, [(date(2026, 12, 1), "In Progress"), (date(2026, 12, 3), "Done")])

    def test_many_issues_come_from_a_search(self):
        page = {"issues": [{"key": "SHOP-1", "changelog": {"histories": self.histories}}], "total": 1}
        with mock.patch.object(js, "jira_post", return_value=page) as post:
            changes = js.fetch_all_status_changes([{"id": "1", "key": "SHOP-1"}])
        self.assertEqual(post.call_args.args[1]["expand"], ["changelog"])
        self.assertEqual(changes["SHOP-1"][-1], (date(2026, 12, 3), "Done"))


class VelocityTest(SiteCase):
    def test_done_dates_come_from_the_resolution_or_the_last_status_change(self):
        issues = [{"key": "SHOP-1", "id": "1", "fields": {"resolutiondate": "2026-12-02T10:00:00.000+0100"}},
                  {"key": "SHOP-2", "id": "2", "fields": {}},
                  {"key": "SHOP-3", "id": "3", "fields": {"resolutiondate": "2026-10-01T10:00:00.000+0100"}},
                  {"key": "SHOP-4", "id": "4", "fields": {}}]
        for issue in issues:
            js.cloud_fields(issue["fields"])
        changes = {"SHOP-2": [(date(2026, 12, 4), "Done")], "SHOP-4": []}
        with mock.patch.object(js, "search_all_issues", return_value=issues) as search, \
                mock.patch.object(js, "fetch_all_status_changes", return_value=changes), mock.patch("sys.stderr"):
            found = js.fetch_finished_stories(date(2026, 11, 30), date(2026, 12, 7))
        self.assertIn('status CHANGED DURING ("2026-11-30", "2026-12-07")', search.call_args.args[0])
        # SHOP-3 was done before this week and SHOP-4 has no date, so both are left out
        self.assertEqual([issue["key"] for issue in found], ["SHOP-1", "SHOP-2"])


class IconTest(SiteCase):
    def test_the_login_goes_only_to_the_own_site(self):
        image = answer(data=None)
        image.headers, image.content = {"Content-Type": "image/png"}, b"png"
        with mock.patch.object(js.requests, "get", return_value=image) as get:
            js.fetch_icon_images(["https://jira.example.com/icon.png", "https://other.example.org/icon.png"])
        calls = {call.args[0]: call.kwargs for call in get.call_args_list}
        self.assertIn("headers", calls["https://jira.example.com/icon.png"])
        self.assertNotIn("headers", calls["https://other.example.org/icon.png"])
        self.assertNotIn("auth", calls["https://other.example.org/icon.png"])


class GenerateConfigTest(SiteCase):
    def test_a_first_configuration_is_written_from_data_center(self):
        fields = [{"id": "customfield_10002", "name": "Story Points", "schema": {}},
                  {"id": "customfield_10101", "name": "Sprint", "schema": {"custom": js.SPRINT_FIELD_TYPE}},
                  {"id": "customfield_10100", "name": "Epic Link", "schema": {"custom": js.EPIC_LINK_FIELD_TYPE}}]
        statuses = [{"name": "Story", "statuses": [{"name": "To Do", "statusCategory": {"key": "new"}},
                                                   {"name": "Done", "statusCategory": {"key": "done"}}]}]

        def fake(method, path, params=None, body=None, timeout=30):
            if (method, path) == ("POST", "search"):
                if "issuetype = Epic" in body["jql"]:
                    return {"issues": [{"key": "SHOP-9", "fields": {"summary": "Checkout"}}], "total": 1}
                # Data Center sends no accountType for a person
                return {"issues": [{"key": "SHOP-1", "fields": {"assignee": {"displayName": "Alice Baker",
                                                                             "active": True}}}], "total": 1}
            return {"field": fields, "project/SHOP/statuses": statuses, "project/SHOP/components": []}[path]

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(js, "jira_request", side_effect=fake), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            path = os.path.join(tmp, "gantt.toml")
            js.generate_config(path)
            text = open(path).read()
        self.assertIn('"Alice Baker"', text)
        self.assertIn("SHOP-9", text)
        self.assertIn("JIRA_STORY_POINTS_FIELD=customfield_10002", err.getvalue())
        self.assertIn("JIRA_SPRINT_FIELD=customfield_10101", err.getvalue())
        self.assertIn("JIRA_EPIC_LINK_FIELD=customfield_10100", err.getvalue())


class WorklogTest(SiteCase):
    def test_the_comment_is_plain_text(self):
        row = mock.Mock(started=js.datetime(2026, 12, 1, 9, 0, tzinfo=js.timezone.utc), hours=1.5)
        with mock.patch.object(ih, "comment_for", return_value="Work #12"):
            self.assertEqual(ih._worklog_body(row)["comment"], "Work #12")

    def test_plain_text_comments_are_read(self):
        self.assertEqual(ih._adf_text("Work #12"), "Work #12")


if __name__ == "__main__":
    unittest.main()
