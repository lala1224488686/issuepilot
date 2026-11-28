import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from issuepilot.agent import Agent  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
DEMO_REPO = os.path.join(ROOT, "demo", "target-repo")
EXAMPLE_CONFIG = os.path.join(ROOT, "issuepilot.example.json")

SETUP_MD = """# Setup guide

To get staging access, copy the staging token from the old wiki page
and put it in your local `.env` file before running the app.

Everything else in this guide stays the same.
"""

DOCS_ISSUE = """# Update the staging access docs

**Labels:** docs

`docs/setup.md` still tells people to copy the staging token from the
old wiki page. Please change that line so it points to
`https://wiki.example.com/staging-access` instead. It is a one-line
docs change; no secrets are involved.
"""


class DocsPathTests(unittest.TestCase):
    def test_docs_issue_completed_via_light_path(self):
        tmp = tempfile.mkdtemp()
        repo = os.path.join(tmp, "repo")
        shutil.copytree(DEMO_REPO, repo)
        os.makedirs(os.path.join(repo, "docs"))
        with open(os.path.join(repo, "docs", "setup.md"), "w") as fh:
            fh.write(SETUP_MD)
        issue_path = os.path.join(tmp, "77-docs-change.md")
        with open(issue_path, "w") as fh:
            fh.write(DOCS_ISSUE)
        with open(EXAMPLE_CONFIG) as fh:
            cfg = json.load(fh)
        agent = Agent(repo, issue_path, cfg, "mock",
                      run_dir=os.path.join(tmp, "runs"),
                      traces_dir=os.path.join(tmp, "traces"))
        result = agent.run()
        self.assertEqual(result, "pr")
        with open(os.path.join(agent.workrepo, "docs", "setup.md")) as fh:
            edited = fh.read()
        self.assertIn("https://wiki.example.com/staging-access", edited)
        self.assertNotIn("old wiki", edited)
        with open(agent.audit.trace_path) as fh:
            events = [json.loads(ln) for ln in fh if ln.strip()]
        locate = [e for e in events if e["type"] == "LOCATE"]
        self.assertTrue(any(e["detail"].get("issue_class") == "docs"
                            for e in locate))
        applied = [e for e in events if e["type"] == "PATCH_APPLIED"]
        self.assertTrue(any("docs/setup.md" in e["summary"] for e in applied))


if __name__ == "__main__":
    unittest.main()
