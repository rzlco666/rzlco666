#!/usr/bin/env python3
"""Tests for scripts/update-activity.py."""

import importlib.util
import io
import json
import os
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import URLError

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "update-activity.py")
SPEC = importlib.util.spec_from_file_location("update_activity", SCRIPT)
update_activity = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(update_activity)

START = update_activity.START
END = update_activity.END


def push_event(created="2026-12-11T17:19:31Z"):
    return {
        "type": "PushEvent",
        "created_at": created,
        "repo": {"name": "rzlco666/strut-stack-react"},
        "payload": {},
    }


def pr_event(number, action="opened", merged=False, created="2026-12-01T10:00:00Z"):
    payload_action = "closed" if action == "merged" else action
    return {
        "type": "PullRequestEvent",
        "created_at": created,
        "repo": {"name": "rzlco666/lugas"},
        "payload": {
            "action": payload_action,
            "pull_request": {
                "number": number,
                "merged": merged or action == "merged",
                "html_url": f"https://github.com/rzlco666/lugas/pull/{number}",
            },
        },
    }


def release_event(tag="v1.1.0", created="2026-11-11T08:00:00Z"):
    return {
        "type": "ReleaseEvent",
        "created_at": created,
        "repo": {"name": "rzlco666/lugas"},
        "payload": {
            "action": "published",
            "release": {
                "tag_name": tag,
                "html_url": f"https://github.com/rzlco666/lugas/releases/tag/{tag}",
            },
        },
    }


class FakeResponse:
    def __init__(self, payload):
        self._payload = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def readme_with_markers(body="1. old item"):
    return f"# Profile\n\n{START}\n{body}\n{END}\n"


class UpdateActivityTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.readme = os.path.join(self.tmpdir.name, "README.md")
        with open(self.readme, "w", encoding="utf-8") as f:
            f.write(readme_with_markers())
        self.readme_patch = patch.object(update_activity, "README", self.readme)
        self.readme_patch.start()

    def tearDown(self):
        self.readme_patch.stop()
        self.tmpdir.cleanup()

    def read_readme(self):
        with open(self.readme, encoding="utf-8") as f:
            return f.read()

    def test_qualifying_events_update_readme_and_exit_0(self):
        events = [
            push_event(),
            pr_event(12, action="merged", created="2026-12-10T12:00:00Z"),
            release_event(),
        ]
        with patch.object(update_activity, "fetch_events", return_value=events):
            with patch("sys.stdout", new_callable=io.StringIO) as stdout:
                code = update_activity.main()
        self.assertEqual(code, 0)
        content = self.read_readme()
        self.assertIn("Merged PR [#12]", content)
        self.assertIn("Published release [v1.1.0]", content)
        self.assertIn("updated activity: 2 items", stdout.getvalue())

    def test_fetch_paginates_until_qualifying_events_are_found(self):
        page1 = [push_event() for _ in range(100)]
        page2 = [pr_event(7, action="opened", created="2026-11-20T09:00:00Z")]
        requested = []

        def fake_urlopen(req, timeout=30):
            url = req.full_url
            requested.append(url)
            if "page=2" in url:
                return FakeResponse(page2)
            if "page=3" in url:
                return FakeResponse([])
            return FakeResponse(page1)

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            events = update_activity.fetch_events(token=None)

        self.assertTrue(any("per_page=100" in url for url in requested))
        self.assertTrue(any("page=2" in url for url in requested))
        items = update_activity.build_items(events)
        self.assertEqual(len(items), 1)
        self.assertIn("Opened PR [#7]", items[0])

    def test_empty_events_leave_readme_unchanged_and_exit_0(self):
        original = self.read_readme()
        with patch.object(update_activity, "fetch_events", return_value=[push_event()]):
            with patch("sys.stdout", new_callable=io.StringIO) as stdout:
                with patch("sys.stderr", new_callable=io.StringIO):
                    code = update_activity.main()
        self.assertEqual(code, 0)
        self.assertEqual(self.read_readme(), original)
        self.assertIn("no activity items found; leaving README unchanged", stdout.getvalue())

    def test_api_error_returns_exit_1(self):
        original = self.read_readme()
        with patch.object(
            update_activity, "fetch_events", side_effect=URLError("timed out")
        ):
            with patch("sys.stderr", new_callable=io.StringIO) as stderr:
                code = update_activity.main()
        self.assertEqual(code, 1)
        self.assertEqual(self.read_readme(), original)
        self.assertIn("failed to fetch GitHub events", stderr.getvalue())

    def test_missing_markers_return_exit_1(self):
        with open(self.readme, "w", encoding="utf-8") as f:
            f.write("# Profile without markers\n")
        events = [pr_event(3, action="opened")]
        with patch.object(update_activity, "fetch_events", return_value=events):
            with patch("sys.stderr", new_callable=io.StringIO) as stderr:
                code = update_activity.main()
        self.assertEqual(code, 1)
        self.assertEqual(self.read_readme(), "# Profile without markers\n")
        self.assertIn("activity markers not found in README.md", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
