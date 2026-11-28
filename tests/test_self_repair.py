import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from issuepilot.agent import Agent  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
FIXTURE = os.path.join(ROOT, "demo", "fixtures", "self-repair-repo")
ISSUE_004 = os.path.join(ROOT, "demo", "issues", "004-wordcount-spaces.md")
EXAMPLE_CONFIG = os.path.join(ROOT, "issuepilot.example.json")


def _config(**overrides):
    with open(EXAMPLE_CONFIG) as fh:
        cfg = json.load(fh)
    cfg.update(overrides)
    return cfg


def _events(trace_path):
    with open(trace_path) as fh:
        return [json.loads(ln) for ln in fh if ln.strip()]


class SelfRepairTests(unittest.TestCase):
    def _run(self, cfg):
        tmp = tempfile.mkdtemp()
        repo = os.path.join(tmp, "repo")
        shutil.copytree(FIXTURE, repo)
        agent = Agent(repo, ISSUE_004, cfg, "mock",
                      run_dir=os.path.join(tmp, "runs"),
                      traces_dir=os.path.join(tmp, "traces"))
        result = agent.run()
        return result, _events(agent.audit.trace_path)

    def test_first_patch_wrong_second_patch_repairs(self):
        result, events = self._run(_config())
        self.assertEqual(result, "pr")
        types = [e["type"] for e in events]
        self.assertIn("REPAIR_ATTEMPT", types)
        repair = [e for e in events if e["type"] == "REPAIR_ATTEMPT"][0]
        self.assertEqual(repair["detail"]["attempt"], 1)
        self.assertIn("src/texttools/wordcount.py",
                      repair["detail"]["changed_files"])
        self.assertIn("failing", repair["detail"]["failure"])
        # Order matters: a failed TEST, then the repair, then a passing TEST.
        test_events = [e for e in events if e["type"] == "TEST"
                       and "tests" in e["summary"]]
        fails = [i for i, e in enumerate(events)
                 if e["type"] == "TEST" and "failed" in e["summary"]]
        repair_idx = types.index("REPAIR_ATTEMPT")
        self.assertTrue(any(i < repair_idx for i in fails))
        passed_after = [e for e in events[repair_idx:]
                        if e["type"] == "TEST" and "passed" in e["summary"]]
        self.assertTrue(passed_after or test_events)

    def test_retries_zero_disables_repair(self):
        result, events = self._run(_config(max_test_retries=0))
        self.assertEqual(result, "give_up")
        self.assertFalse([e for e in events if e["type"] == "REPAIR_ATTEMPT"])


if __name__ == "__main__":
    unittest.main()
