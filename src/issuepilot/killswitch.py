"""Kill switch: the trigger routes converge on one stop channel.

Routes: (1) a STOP file, (2) the ``issuepilot stop`` CLI subcommand (which
simply writes that file), (3) the monitor panel's ``k`` key (same file),
(4) an external ``.FREEZE`` file dropped into the run dir or the workspace
by any outside system (CI, cron, another tool) — checked on the same poll
as STOP, so external automation can freeze a run without any API.
The executor checks for STOP *before every action*; a pending tool call is
therefore cancelled, never executed. Long actions (test runs) are watched by
a polling thread: when STOP appears the subprocess is terminated and the
action is recorded as cancelled — it is not allowed to run to completion.

On trigger the run freezes into a consistent state: freeze-report.json +
state.json are written next to the trace, an audit event is logged, and the
agent exits cleanly. ``resume`` continues from the frozen step; ``discard``
throws the frozen changes away.
"""

import json
import os
import threading
import time
from datetime import datetime, timezone

STOP_NAME = "STOP"
FREEZE_NAME = ".FREEZE"


def _dedup(paths):
    seen, out = set(), []
    for p in paths:
        ap = os.path.abspath(p)
        if ap not in seen:
            seen.add(ap)
            out.append(ap)
    return out


def stop_file_paths(run_dir=None, repo_dir=None):
    paths = []
    env = os.environ.get("ISSUEPILOT_STOP_FILE")
    if env:
        paths.append(env)
    if run_dir:
        paths.append(os.path.join(run_dir, STOP_NAME))
    if repo_dir:
        paths.append(os.path.join(repo_dir, STOP_NAME))
    paths.append(os.path.join(os.getcwd(), STOP_NAME))
    return _dedup(paths)


def freeze_file_paths(run_dir=None, repo_dir=None):
    """External freeze signal: a .FREEZE file in the run dir or workspace."""
    paths = []
    if run_dir:
        paths.append(os.path.join(run_dir, FREEZE_NAME))
    if repo_dir:
        paths.append(os.path.join(repo_dir, FREEZE_NAME))
    paths.append(os.path.join(os.getcwd(), FREEZE_NAME))
    return _dedup(paths)


def request_stop(run_dir=None, repo_dir=None):
    """Write the STOP file (used by the CLI and by the monitor's k key)."""
    paths = stop_file_paths(run_dir, repo_dir)
    target = paths[0]
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w", encoding="utf-8") as fh:
        fh.write("stop requested at %s\n" % datetime.now(timezone.utc).astimezone().isoformat())
    return target


def clear_stop(run_dir=None, repo_dir=None):
    for p in stop_file_paths(run_dir, repo_dir) + freeze_file_paths(run_dir, repo_dir):
        if os.path.exists(p):
            os.remove(p)


class KillSwitch:
    def __init__(self, run_dir, repo_dir=None):
        self.run_dir = run_dir
        self.repo_dir = repo_dir
        self.paths = stop_file_paths(run_dir, repo_dir)
        self.freeze_paths = freeze_file_paths(run_dir, repo_dir)
        self.triggered = False
        self.trigger_source = None

    def check(self):
        for p in self.paths + self.freeze_paths:
            if os.path.exists(p):
                self.triggered = True
                self.trigger_source = p
                return True
        return False

    def wait_or_stop(self, seconds):
        """Sleep up to `seconds`, returning True early if STOP appears."""
        deadline = time.time() + seconds
        while time.time() < deadline:
            if self.check():
                return True
            time.sleep(min(0.1, max(0.0, deadline - time.time())))
        return self.check()


class StopWatcher(threading.Thread):
    """Polls STOP while a long subprocess runs; terminates it on trigger."""

    def __init__(self, killswitch, proc, poll=0.2):
        super().__init__(daemon=True)
        self.killswitch = killswitch
        self.proc = proc
        self.poll = poll
        self.cancelled = False

    def run(self):
        while self.proc.poll() is None:
            if self.killswitch.check():
                self.cancelled = True
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=5)
                except Exception:
                    self.proc.kill()
                return
            time.sleep(self.poll)


def write_freeze(run_dir, audit, state, reason):
    """Persist freeze report + resumable state; returns (freeze_path, state_path)."""
    os.makedirs(run_dir, exist_ok=True)
    freeze = {
        "run_id": audit.run_id,
        "issue": audit.issue,
        "frozen_at": datetime.now(timezone.utc).astimezone().isoformat(),
        "frozen_at_step": audit.step,
        "phase": state.get("next_phase", audit.phase),
        "changed_files": list(audit.changed_files),
        "tokens_used": audit.tokens_used,
        "plan_status": state.get("plan_status", "unknown"),
        "reason": reason,
        "state": state,
    }
    freeze_path = os.path.join(run_dir, "freeze-report.json")
    with open(freeze_path, "w", encoding="utf-8") as fh:
        json.dump(freeze, fh, ensure_ascii=False, indent=2)
    _write_freeze_markdown(run_dir, freeze)
    state_path = save_state(run_dir, state)
    return freeze_path, state_path


def _write_freeze_markdown(run_dir, freeze):
    """Human-readable freeze report next to the machine-readable JSON."""
    changed = freeze.get("changed_files") or []
    lines = [
        "# Run frozen — IssuePilot",
        "",
        "- Run: `%s`" % freeze.get("run_id"),
        "- Issue: %s" % freeze.get("issue"),
        "- Frozen at: %s (step %s)" % (freeze.get("frozen_at"), freeze.get("frozen_at_step")),
        "",
        "## Trigger",
        "",
        str(freeze.get("reason") or "kill switch"),
        "",
        "## State at freeze",
        "",
        "- Next phase on resume: `%s`" % freeze.get("phase"),
        "- Plan: %s" % freeze.get("plan_status", "unknown"),
        "- Tokens used so far: %s" % freeze.get("tokens_used"),
        "- Changed files (%d): %s" % (
            len(changed), ", ".join("`%s`" % f for f in changed) or "none"),
        "",
        "## Resume",
        "",
        "```sh",
        "PYTHONPATH=src python3 -m issuepilot resume --run-dir %s" % os.path.abspath(run_dir),
        "```",
        "",
        "Resume verifies the audit hash chain first and refuses to continue",
        "if the trace was tampered with. To throw the frozen changes away",
        "instead:",
        "",
        "```sh",
        "PYTHONPATH=src python3 -m issuepilot discard --run-dir %s" % os.path.abspath(run_dir),
        "```",
        "",
    ]
    md_path = os.path.join(run_dir, "freeze-report.md")
    with open(md_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    return md_path


def save_state(run_dir, state):
    os.makedirs(run_dir, exist_ok=True)
    state_path = os.path.join(run_dir, "state.json")
    with open(state_path, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=2)
    return state_path


def load_state(run_dir):
    state_path = os.path.join(run_dir, "state.json")
    if not os.path.exists(state_path):
        return None
    with open(state_path, "r", encoding="utf-8") as fh:
        return json.load(fh)
