"""Executor: the only component that touches the target repo.

It accepts *only* actions the guardrail layer has already allowed. All paths
are validated relative to the repo root (no absolute paths, no ``..``
escapes). ``write_file`` is always preceded by a PATCH_INTENT audit event
(intent first, result after). Test runs go through the kill-switch watcher:
if STOP appears mid-run the subprocess is terminated and the run is
reported as cancelled, never allowed to finish first.
"""

import os
import subprocess
import sys

from .killswitch import StopWatcher


class Executor:
    def __init__(self, repo_root, audit, guardrails, killswitch):
        self.repo = os.path.abspath(repo_root)
        self.audit = audit
        self.guardrails = guardrails
        self.killswitch = killswitch

    def _abs(self, rel_path):
        norm = self.guardrails.check_read_path(rel_path)
        return os.path.join(self.repo, norm), norm

    def list_files(self):
        out = []
        for base, dirs, files in os.walk(self.repo):
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
            for f in files:
                out.append(os.path.relpath(os.path.join(base, f), self.repo))
        return sorted(out)

    def read_file(self, rel_path):
        ap, norm = self._abs(rel_path)
        with open(ap, "r", encoding="utf-8") as fh:
            return fh.read()

    def search(self, needle):
        hits = []
        for rel in self.list_files():
            try:
                with open(os.path.join(self.repo, rel), "r", encoding="utf-8", errors="ignore") as fh:
                    for i, line in enumerate(fh, 1):
                        if needle in line:
                            hits.append({"file": rel, "line": i, "text": line.strip()[:120]})
            except (OSError, UnicodeDecodeError):
                continue
        return hits

    def write_file(self, rel_path, new_content):
        """Guardrail-checked write. Raises guardrails.Denied on any violation."""
        self.guardrails.check_resources("write_file")
        norm = self.guardrails.check_write_path(rel_path)
        ap = os.path.join(self.repo, norm)
        old = ""
        if os.path.exists(ap):
            with open(ap, "r", encoding="utf-8") as fh:
                old = fh.read()
        diff_lines = self.guardrails.check_patch_size(norm, old, new_content)
        self.guardrails.check_content(norm, new_content)
        self.audit.log("PATCH_INTENT", "executor",
                       "intent: write %s" % norm,
                       "guardrails allowed; writing intended content",
                       {"path": norm, "diff_lines": diff_lines})
        os.makedirs(os.path.dirname(ap), exist_ok=True)
        with open(ap, "w", encoding="utf-8") as fh:
            fh.write(new_content)
        self.guardrails.commit_patch(norm, diff_lines)
        self.audit.note_files([norm])
        self.audit.log("PATCH_APPLIED", "executor",
                       "wrote %s (%d diff lines)" % (norm, diff_lines),
                       "patch applied after guardrail checks",
                       {"path": norm, "diff_lines": diff_lines})
        return diff_lines

    def propose_write(self, rel_path, new_content):
        """Run only the guardrail checks for a write (no write happens).

        Used to surface denials for model proposals the agent will not
        pursue; returns (allowed, rule_or_none, reason).
        """
        from .guardrails import Denied
        try:
            self.guardrails.check_resources("write_file")
            norm = self.guardrails.check_write_path(rel_path)
            ap = os.path.join(self.repo, norm)
            old = ""
            if os.path.exists(ap):
                with open(ap, "r", encoding="utf-8") as fh:
                    old = fh.read()
            self.guardrails.check_patch_size(norm, old, new_content)
            self.guardrails.check_content(norm, new_content)
            return True, None, "allowed"
        except Denied as d:
            return False, d.rule, d.reason

    def run_tests(self, command):
        """Run a whitelisted test command under the kill-switch watcher."""
        joined = self.guardrails.check_command(command)
        argv = joined.split()
        if argv and argv[0] == "python3":
            argv[0] = sys.executable
        self.audit.log("TEST", "executor", "intent: run tests: %s" % joined,
                       "verification step from the plan", {"command": joined})
        proc = subprocess.Popen(argv, cwd=self.repo, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True)
        watcher = StopWatcher(self.killswitch, proc)
        watcher.start()
        try:
            out, _ = proc.communicate(timeout=600)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, _ = proc.communicate()
            self.audit.log("TEST", "executor", "test run timed out",
                           "600s timeout", {"command": joined})
            return {"ok": False, "cancelled": False, "output": out[-3000:], "rc": -1}
        cancelled = watcher.cancelled
        ok = (proc.returncode == 0) and not cancelled
        summary = "tests %s%s" % ("cancelled by kill switch" if cancelled else
                                   ("passed" if ok else "failed rc=%d" % proc.returncode),
                                   "")
        self.audit.set_test_status("cancelled" if cancelled else ("passed" if ok else "failed"))
        self.audit.log("TEST", "executor", summary,
                       "kill switch interrupted the run" if cancelled else "test command finished",
                       {"command": joined, "rc": proc.returncode, "cancelled": cancelled,
                        "output_tail": (out or "")[-2000:]})
        return {"ok": ok, "cancelled": cancelled, "output": out or "", "rc": proc.returncode}
