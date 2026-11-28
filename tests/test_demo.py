import io
import os
import sys
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from issuepilot.cli import main as cli_main  # noqa: E402


class DemoModeTests(unittest.TestCase):
    def test_demo_runs_self_repair_and_prints_audit_summary(self):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = cli_main(["demo"])
        text = out.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn("AUDIT SUMMARY", text)
        self.assertIn("REPAIR_ATTEMPT", text)
        self.assertIn("CHAIN INTACT", text)
        self.assertIn("result          : pr", text)


if __name__ == "__main__":
    unittest.main()
