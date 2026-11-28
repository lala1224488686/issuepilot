import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from issuepilot.agent import parse_issue  # noqa: E402
from issuepilot.ghfetch import fetch_to_file, issue_to_markdown, parse_spec  # noqa: E402

CANNED = {
    "title": "slugify keeps capital letters",
    "body": "slugify('Hello World') should be 'hello-world'.",
    "state": "open",
    "html_url": "https://github.com/octo/demo/issues/7",
}


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
        return False


def _fake_opener(req, timeout=None):
    assert req.full_url == "https://api.github.com/repos/octo/demo/issues/7"
    return _Resp(json.dumps(CANNED).encode("utf-8"))


class GhFetchTests(unittest.TestCase):
    def test_parse_spec(self):
        self.assertEqual(parse_spec("octo/demo#7"), ("octo", "demo", 7))
        for bad in ("demo#7", "octo/demo", "octo/demo#x", ""):
            with self.assertRaises(ValueError):
                parse_spec(bad)

    def test_markdown_conversion(self):
        md = issue_to_markdown(CANNED, "octo", "demo", 7)
        self.assertTrue(md.startswith("# slugify keeps capital letters"))
        self.assertIn("hello-world", md)
        self.assertIn("https://github.com/octo/demo/issues/7", md)

    def test_fetch_to_file_round_trips_into_parse_issue(self):
        d = tempfile.mkdtemp()
        path = fetch_to_file("octo/demo#7", d, opener=_fake_opener)
        self.assertEqual(os.path.basename(path), "7-github-issue.md")
        issue = parse_issue(path)
        self.assertEqual(issue["id"], "7")
        self.assertEqual(issue["title"], "slugify keeps capital letters")

    def test_pull_request_rejected(self):
        def pr_opener(req, timeout=None):
            data = dict(CANNED)
            data["pull_request"] = {"url": "https://api.github.com/x"}
            return _Resp(json.dumps(data).encode("utf-8"))
        with self.assertRaises(ValueError):
            fetch_to_file("octo/demo#7", tempfile.mkdtemp(), opener=pr_opener)


if __name__ == "__main__":
    unittest.main()
