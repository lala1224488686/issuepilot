import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from issuepilot.audit import AuditTrail, verify_chain  # noqa: E402


class AuditChainTests(unittest.TestCase):
    def _make(self):
        d = tempfile.mkdtemp()
        trace = os.path.join(d, "trace.jsonl")
        audit = AuditTrail(trace, os.path.join(d, "status.json"), "run-x", "001")
        audit.log("RUN_START", "agent", "start", "test")
        audit.log("PLAN", "model", "plan", "test", cost_tokens=10)
        audit.log("PATCH_INTENT", "executor", "intent", "test")
        audit.log("PATCH_APPLIED", "executor", "applied", "test")
        audit.log("RUN_END", "agent", "end", "test")
        return trace

    def test_chain_verifies(self):
        ok, n, err = verify_chain(self._make())
        self.assertTrue(ok, err)
        self.assertEqual(n, 5)

    def test_tamper_detected(self):
        trace = self._make()
        with open(trace) as fh:
            lines = fh.read().splitlines()
        rec = json.loads(lines[1])
        rec["summary"] = "tampered"
        lines[1] = json.dumps(rec)
        with open(trace, "w") as fh:
            fh.write("\n".join(lines) + "\n")
        ok, _n, _err = verify_chain(trace)
        self.assertFalse(ok)

    def test_status_snapshot(self):
        d = tempfile.mkdtemp()
        status = os.path.join(d, "status.json")
        audit = AuditTrail(os.path.join(d, "t.jsonl"), status, "run-y", "002")
        audit.set_phase("patch")
        audit.log("INFO", "agent", "hi", "test", cost_tokens=7)
        with open(status) as fh:
            snap = json.load(fh)
        self.assertEqual(snap["step"], 1)
        self.assertEqual(snap["tokens_used"], 7)
        self.assertEqual(snap["phase"], "patch")


if __name__ == "__main__":
    unittest.main()
