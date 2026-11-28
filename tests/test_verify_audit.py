import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from issuepilot.audit import AuditTrail, verify_audit_report  # noqa: E402
from issuepilot.cli import main as cli_main  # noqa: E402


def _make_trace(n_events=5):
    d = tempfile.mkdtemp()
    path = os.path.join(d, "trace.jsonl")
    audit = AuditTrail(path, os.path.join(d, "status.json"), "run-v", "001")
    for i in range(n_events):
        audit.log("INFO", "agent", "event %d" % i, "test")
    return path


class VerifyAuditTests(unittest.TestCase):
    def test_intact_chain(self):
        path = _make_trace(5)
        ok, n, message = verify_audit_report(path)
        self.assertTrue(ok)
        self.assertEqual(n, 5)
        self.assertEqual(message, "CHAIN INTACT (5 events)")

    def test_tampered_event_detected_at_right_index(self):
        path = _make_trace(5)
        with open(path) as fh:
            lines = fh.read().splitlines()
        rec = json.loads(lines[2])
        rec["summary"] = "forged summary"
        lines[2] = json.dumps(rec, ensure_ascii=False)
        with open(path, "w") as fh:
            fh.write("\n".join(lines) + "\n")
        ok, _n, message = verify_audit_report(path)
        self.assertFalse(ok)
        self.assertEqual(message, "TAMPERED at event 3")

    def test_tampered_link_detected(self):
        path = _make_trace(4)
        with open(path) as fh:
            lines = fh.read().splitlines()
        rec = json.loads(lines[3])
        rec["prev_hash"] = "f" * 64
        lines[3] = json.dumps(rec, ensure_ascii=False)
        with open(path, "w") as fh:
            fh.write("\n".join(lines) + "\n")
        ok, _n, message = verify_audit_report(path)
        self.assertFalse(ok)
        self.assertEqual(message, "TAMPERED at event 4")

    def test_missing_file(self):
        ok, _n, message = verify_audit_report("/nonexistent/trace.jsonl")
        self.assertFalse(ok)
        self.assertIn("not found", message)

    def test_cli_verify_audit(self):
        path = _make_trace(3)
        out = io.StringIO()
        with redirect_stdout(out):
            rc = cli_main(["--verify-audit", path])
        self.assertEqual(rc, 0)
        self.assertIn("CHAIN INTACT (3 events)", out.getvalue())


if __name__ == "__main__":
    unittest.main()
