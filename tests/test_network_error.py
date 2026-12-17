"""Tests the short message shown when Jira cannot be reached."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import requests

from tests.helpers import js

URL = "https://example.atlassian.net/rest/api/3/search/jql?jql=parent+%3D+X-1"


def failed(error_class):
    """Return an error of error_class for a request to URL, as requests raises it."""
    return error_class("Max retries exceeded", request=requests.Request("GET", URL).prepare())


class NetworkErrorMessageTest(unittest.TestCase):
    def test_names_the_server_that_cannot_be_reached(self):
        self.assertEqual(js.network_error_message(failed(requests.ConnectionError)),
                         "Cannot reach example.atlassian.net. Check your network or VPN and try again.")

    def test_a_timeout_says_the_server_did_not_answer(self):
        for error_class in (requests.ReadTimeout, requests.ConnectTimeout):
            self.assertEqual(js.network_error_message(failed(error_class)),
                             "example.atlassian.net did not answer in time. Check your network or VPN and try again.")

    def test_without_a_request_it_names_the_jira_server(self):
        self.assertIn("Cannot reach example.atlassian.net.", js.network_error_message(requests.ConnectionError("x")))

    def test_a_refresh_in_serve_reports_the_short_message(self):
        with mock.patch.object(js, "run_gantt", side_effect=failed(requests.ConnectionError)), \
                mock.patch("sys.stderr"):
            page, error = js.build_gantt_page("plan.toml")
        self.assertIsNone(page)
        self.assertEqual(error, "Cannot reach example.atlassian.net. Check your network or VPN and try again.")

    def test_the_command_line_prints_one_line_without_a_traceback(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with tempfile.TemporaryDirectory() as tmp:
            # A port that nothing listens on, so the connection is refused at once
            env = dict(os.environ, JIRA_URL="https://127.0.0.1:9", HOME=tmp)
            result = subprocess.run([sys.executable, os.path.join(root, "jira_smurf.py"), "fields"],
                                    cwd=tmp, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("Traceback", result.stderr)
        self.assertIn("Cannot reach 127.0.0.1. Check your network or VPN and try again.", result.stderr)


if __name__ == "__main__":
    unittest.main()
