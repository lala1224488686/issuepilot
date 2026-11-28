import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from issuepilot.audit import AuditTrail  # noqa: E402
from issuepilot.killswitch import (  # noqa: E402
    KillSwitch, load_state, request_stop, write_freeze,
)


class KillSwitchTests(unittest.TestCase):
    def test_stop_file_detected(self):
        d = tempfile.mkdtemp()
        ks = KillSwitch(d)
        self.assertFalse(ks.check())
        path = request_stop(run_dir=d)
        self.assertTrue(os.path.exists(path))
        self.assertTrue(ks.check())

    def test_freeze_writes_report_and_state(self):
        d = tempfile.mkdtemp()
        audit = AuditTrail(os.path.join(d, "trace.jsonl"),
                           os.path.join(d, "status.json"), "run-z", "001")
        audit.log("RUN_START", "agent", "start", "test")
        audit.note_files(["src/texttools/slugify.py"])
        state = {"next_phase": "test", "plan_status": "written", "run_id": "run-z"}
        freeze_path, state_path = write_freeze(d, audit, state, "test freeze")
        with open(freeze_path) as fh:
            freeze = json.load(fh)
        self.assertEqual(freeze["frozen_at_step"], 1)
        self.assertEqual(freeze["changed_files"], ["src/texttools/slugify.py"])
        self.assertEqual(freeze["phase"], "test")
        loaded = load_state(d)
        self.assertEqual(loaded["next_phase"], "test")
        self.assertTrue(os.path.exists(state_path))

    def test_wait_or_stop_returns_early(self):
        import time
        d = tempfile.mkdtemp()
        ks = KillSwitch(d)
        request_stop(run_dir=d)
        t0 = time.time()
        self.assertTrue(ks.wait_or_stop(30))
        self.assertLess(time.time() - t0, 5)


if __name__ == "__main__":
    unittest.main()
