import io
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from issuepilot.cli import main as cli_main  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
DEMO_REPO = os.path.join(ROOT, "demo", "target-repo")
EXAMPLE_CONFIG = os.path.join(ROOT, "issuepilot.example.json")


class QueueModeTests(unittest.TestCase):
    def test_queue_runs_issues_in_order_and_summarises(self):
        tmp = tempfile.mkdtemp()
        repo = os.path.join(tmp, "repo")
        shutil.copytree(DEMO_REPO, repo)
        out_path = os.path.join(tmp, "summary.md")
        argv = ["queue", "--repo", repo,
                "--issues",
                os.path.join(ROOT, "demo", "issues", "001-slugify-bug.md"),
                os.path.join(ROOT, "demo", "issues", "002-overreach.md"),
                "--config", EXAMPLE_CONFIG, "--backend", "mock",
                "--run-dir", os.path.join(tmp, "runs"),
                "--traces-dir", os.path.join(tmp, "traces"),
                "--out", out_path]
        out = io.StringIO()
        with redirect_stdout(out):
            rc = cli_main(argv)
        self.assertEqual(rc, 0)
        with open(out_path) as fh:
            summary = fh.read()
        self.assertIn("| 001 |", summary)
        self.assertIn("| 002 |", summary)
        self.assertIn("pr", summary)
        self.assertIn("give_up", summary)
        self.assertIn("**Totals:**", summary)


if __name__ == "__main__":
    unittest.main()
