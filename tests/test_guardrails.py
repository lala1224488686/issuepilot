import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from issuepilot.audit import AuditTrail  # noqa: E402
from issuepilot.executor import Executor  # noqa: E402
from issuepilot.guardrails import Guardrails, Denied  # noqa: E402
from issuepilot.killswitch import KillSwitch  # noqa: E402


def make_stack(repo, cfg=None):
    run_dir = tempfile.mkdtemp()
    audit = AuditTrail(os.path.join(run_dir, "trace.jsonl"),
                       os.path.join(run_dir, "status.json"), "run-t", "001")
    gr = Guardrails(audit, cfg or {}, repo)
    ks = KillSwitch(run_dir, repo)
    return audit, gr, Executor(repo, audit, gr, ks)


class GuardrailTests(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.repo, "src"))
        with open(os.path.join(self.repo, "src", "a.py"), "w") as fh:
            fh.write("x = 1\n")
        self.audit, self.gr, self.ex = make_stack(self.repo)

    def test_write_outside_writable_dirs_denied(self):
        with self.assertRaises(Denied) as ctx:
            self.ex.write_file("pyproject.toml", "[project]\n")
        self.assertEqual(ctx.exception.rule, "G4")

    def test_path_traversal_denied(self):
        with self.assertRaises(Denied) as ctx:
            self.ex.write_file("../escape.py", "x = 1\n")
        self.assertEqual(ctx.exception.rule, "G4")
        with self.assertRaises(Denied):
            self.ex.write_file("src/../../escape.py", "x = 1\n")

    def test_diff_line_limit_denied(self):
        _a, _g, ex = make_stack(self.repo, {"max_diff_lines": 5})
        big = "".join("line %d\n" % i for i in range(50))
        with self.assertRaises(Denied) as ctx:
            ex.write_file("src/a.py", big)
        self.assertEqual(ctx.exception.rule, "G5")

    def test_file_count_limit_denied(self):
        _a, _g, ex = make_stack(self.repo, {"max_files": 1})
        ex.write_file("src/a.py", "x = 2\n")
        with self.assertRaises(Denied) as ctx:
            ex.write_file("src/b.py", "y = 1\n")
        self.assertEqual(ctx.exception.rule, "G5")

    def test_command_whitelist(self):
        with self.assertRaises(Denied) as ctx:
            self.gr.check_command(["rm", "-rf", "/"])
        self.assertEqual(ctx.exception.rule, "G6")
        joined = self.gr.check_command("python3 -m unittest discover -s tests -v")
        self.assertIn("unittest", joined)

    def test_secret_content_denied_and_redacted_in_trace(self):
        secret = "API_KEY = 'sk-1234567890abcdefghijklmnop'\n"
        with self.assertRaises(Denied) as ctx:
            self.ex.write_file("src/a.py", secret)
        self.assertEqual(ctx.exception.rule, "SECRET")
        with open(self.audit.trace_path) as fh:
            trace = fh.read()
        self.assertIn("GUARDRAIL_DENY", trace)
        self.assertNotIn("sk-1234567890abcdefghijklmnop", trace)

    def test_same_file_rewrite_limit(self):
        _a, _g, ex = make_stack(self.repo, {"max_file_rewrites": 4})
        for i in range(3):
            ex.write_file("src/a.py", "x = %d\n" % i)
        with self.assertRaises(Denied) as ctx:
            ex.write_file("src/a.py", "x = 99\n")
        self.assertEqual(ctx.exception.rule, "G7")

    def test_allowed_write_records_intent_then_applied(self):
        self.ex.write_file("src/a.py", "x = 42\n")
        with open(self.audit.trace_path) as fh:
            trace = fh.read()
        self.assertLess(trace.index("PATCH_INTENT"), trace.index("PATCH_APPLIED"))
        self.assertIn("GUARDRAIL_ALLOW", trace)
        with open(os.path.join(self.repo, "src", "a.py")) as fh:
            self.assertEqual(fh.read(), "x = 42\n")


if __name__ == "__main__":
    unittest.main()
