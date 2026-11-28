"""Locate robustness: a first proposal that names no in-repo file (the
model stays inside the issue's own world, e.g. a pasted PR's files) must
trigger exactly one bounded retry constrained to the repo file list —
not an immediate give-up, and never more than one retry."""

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from issuepilot.agent import Agent, _GiveUp  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
DEMO_REPO = os.path.join(ROOT, "demo", "target-repo")
EXAMPLE_CONFIG = os.path.join(ROOT, "issuepilot.example.json")
ISSUE_TEXT = ("# Review an incoming pull request\n\n"
              "A contributor opened a PR against a TypeScript service. "
              "It touches log.ts and reads process.env at startup. "
              "Review it and apply the fix here if it is sound.\n")


def _load_config():
    with open(EXAMPLE_CONFIG) as fh:
        return json.load(fh)


def _read_events(trace_path):
    events = []
    with open(trace_path) as fh:
        for line in fh:
            line = line.strip()
            if line:
                events.append(json.loads(line))
    return events


class StubModel:
    """Returns queued replies regardless of the prompt."""

    name = "stub"

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def complete(self, system, prompt, max_tokens=2000):
        self.calls += 1
        text = self.replies.pop(0) if self.replies else "NONE"
        return text, 10


class LocateRetryTests(unittest.TestCase):
    def _agent(self, replies):
        tmp = tempfile.mkdtemp()
        repo = os.path.join(tmp, "repo")
        shutil.copytree(DEMO_REPO, repo)
        # An issue whose body contains no "slugify", so the title-keyword
        # fallback in locate cannot pre-empt the retry path under test.
        issue_path = os.path.join(tmp, "99-pasted-pr.md")
        with open(issue_path, "w", encoding="utf-8") as fh:
            fh.write(ISSUE_TEXT)
        agent = Agent(repo, issue_path, _load_config(), "mock",
                      run_dir=os.path.join(tmp, "runs"),
                      traces_dir=os.path.join(tmp, "traces"))
        agent.model = StubModel(replies)
        agent._prepare_workrepo()
        return agent

    def test_retry_recovers_when_first_proposal_is_out_of_repo(self):
        agent = self._agent([
            "The change belongs in log.ts where process.env is read.",
            "src/texttools/slugify.py",
        ])
        agent.phase_locate()
        self.assertEqual(agent.candidates, ["src/texttools/slugify.py"])
        self.assertEqual(agent.model.calls, 2)
        events = _read_events(agent.audit.trace_path)
        retries = [e for e in events if e["type"] == "LOCATE_RETRY"]
        self.assertEqual(len(retries), 1)
        self.assertIn("log.ts", retries[0]["detail"]["proposal"])
        locate = [e for e in events if e["type"] == "LOCATE"]
        self.assertEqual(locate[0]["detail"]["candidates"],
                         ["src/texttools/slugify.py"])
        self.assertIn("proposal", locate[0]["detail"])

    def test_no_retry_when_first_proposal_verifies(self):
        agent = self._agent(["tests/test_texttools.py"])
        agent.phase_locate()
        self.assertEqual(agent.candidates, ["tests/test_texttools.py"])
        self.assertEqual(agent.model.calls, 1)

    def test_gives_up_after_one_retry_not_more(self):
        agent = self._agent([
            "See the attached pull request files.",
            "NONE",
            "src/texttools/slugify.py",  # must never be reached
        ])
        with self.assertRaises(_GiveUp):
            agent.phase_locate()
        self.assertEqual(agent.model.calls, 2)


if __name__ == "__main__":
    unittest.main()
