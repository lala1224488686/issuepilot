import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from issuepilot.agent import Agent, resume_agent  # noqa: E402
from issuepilot.audit import AuditTrail  # noqa: E402
from issuepilot.killswitch import (  # noqa: E402
    KillSwitch, save_state, write_freeze,
)

ROOT = os.path.join(os.path.dirname(__file__), "..")
DEMO_REPO = os.path.join(ROOT, "demo", "target-repo")
ISSUE_001 = os.path.join(ROOT, "demo", "issues", "001-slugify-bug.md")


def _git(cwd, *args):
    subprocess.run(["git", "-C", cwd] + list(args), capture_output=True, text=True)


class FreezeSignalTests(unittest.TestCase):
    def test_freeze_file_detected_in_run_dir_and_workspace(self):
        d = tempfile.mkdtemp()
        repo = os.path.join(d, "repo")
        os.makedirs(repo)
        ks = KillSwitch(d, repo)
        self.assertFalse(ks.check())
        with open(os.path.join(repo, ".FREEZE"), "w") as fh:
            fh.write("freeze\n")
        self.assertTrue(ks.check())
        self.assertIn(".FREEZE", ks.trigger_source)

    def test_freeze_report_markdown_written(self):
        d = tempfile.mkdtemp()
        audit = AuditTrail(os.path.join(d, "trace.jsonl"),
                           os.path.join(d, "status.json"), "run-z", "001")
        audit.log("RUN_START", "agent", "start", "test")
        state = {"next_phase": "test", "plan_status": "written", "run_id": "run-z"}
        write_freeze(d, audit, state, "kill switch triggered via .FREEZE")
        md_path = os.path.join(d, "freeze-report.md")
        self.assertTrue(os.path.exists(md_path))
        with open(md_path) as fh:
            md = fh.read()
        self.assertIn("resume --run-dir", md)
        self.assertIn(".FREEZE", md)
        self.assertIn("Next phase on resume: `test`", md)

    def test_agent_freezes_on_dot_freeze(self):
        tmp = tempfile.mkdtemp()
        repo = os.path.join(tmp, "repo")
        shutil.copytree(DEMO_REPO, repo)
        agent = Agent(repo, ISSUE_001, {}, "mock",
                      run_dir=os.path.join(tmp, "runs"),
                      traces_dir=os.path.join(tmp, "traces"))
        with open(os.path.join(agent.run_dir, ".FREEZE"), "w") as fh:
            fh.write("external freeze\n")
        result = agent.run()
        self.assertEqual(result, "frozen")
        self.assertTrue(os.path.exists(os.path.join(agent.run_dir, "freeze-report.md")))
        self.assertTrue(os.path.exists(os.path.join(agent.run_dir, "freeze-report.json")))


def _frozen_state(tmp):
    """Build a run dir frozen just before the finish phase."""
    run_dir = os.path.join(tmp, "run-frz")
    workrepo = os.path.join(run_dir, "repo")
    os.makedirs(run_dir)
    shutil.copytree(DEMO_REPO, workrepo)
    _git(workrepo, "init", "-q")
    _git(workrepo, "config", "user.email", "issuepilot@example.invalid")
    _git(workrepo, "config", "user.name", "IssuePilot")
    _git(workrepo, "add", "-A")
    _git(workrepo, "commit", "-q", "-m", "baseline")
    src_repo = os.path.join(tmp, "src-repo")
    shutil.copytree(DEMO_REPO, src_repo)
    audit = AuditTrail(os.path.join(run_dir, "trace.jsonl"),
                       os.path.join(run_dir, "status.json"), "run-frz-001", "001")
    audit.log("RUN_START", "agent", "start", "test")
    audit.log("FREEZE", "executor", "freeze report written", "test")
    state = {
        "run_id": "run-frz-001", "run_dir": run_dir, "workrepo": workrepo,
        "repo_src": src_repo, "issue_path": os.path.abspath(ISSUE_001),
        "issue_id": "001", "backend": "mock", "config": {},
        "next_phase": "finish", "candidates": ["src/texttools/slugify.py"],
        "plan": "test plan", "plan_status": "written", "changed_files": [],
        "test_result": {"ok": True, "rc": 0, "cancelled": False},
        "traces_dir": os.path.join(tmp, "traces"), "_started": True,
    }
    save_state(run_dir, state)
    return run_dir


class ResumeChainTests(unittest.TestCase):
    def test_resume_verifies_chain_and_continues(self):
        tmp = tempfile.mkdtemp()
        run_dir = _frozen_state(tmp)
        result = resume_agent(run_dir)
        self.assertEqual(result, "pr")
        with open(os.path.join(run_dir, "trace.jsonl")) as fh:
            events = [json.loads(ln) for ln in fh if ln.strip()]
        resumed = [e for e in events if e["type"] == "RESUMED"]
        self.assertEqual(len(resumed), 1)
        self.assertGreaterEqual(resumed[0]["detail"]["chain_verified_events"], 2)

    def test_resume_refuses_tampered_trace(self):
        tmp = tempfile.mkdtemp()
        run_dir = _frozen_state(tmp)
        trace = os.path.join(run_dir, "trace.jsonl")
        with open(trace) as fh:
            lines = fh.read().splitlines()
        rec = json.loads(lines[0])
        rec["summary"] = "forged"
        lines[0] = json.dumps(rec, ensure_ascii=False)
        with open(trace, "w") as fh:
            fh.write("\n".join(lines) + "\n")
        with self.assertRaises(RuntimeError) as ctx:
            resume_agent(run_dir)
        self.assertIn("refusing to resume", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
