"""Audit trail: append-only JSONL with a sha256 hash chain + status snapshot.

Every event is one JSON object per line. Each line carries ``prev_hash`` and
``hash`` (sha256 over prev_hash + canonical JSON of the event body), so any
tampering or reordering breaks the chain and is detectable by
:func:`verify_chain`. Action events are written twice by callers: an INTENT
event before the action and a result event after it, so a crash mid-action
never loses the fact that the action was attempted.

A ``status.json`` snapshot is rewritten after every event; the live monitor
reads only this snapshot plus the trace tail, so monitoring and audit share
one source of truth.
"""

import hashlib
import json
import os
import threading
from datetime import datetime, timezone

EVENT_TYPES = {
    "RUN_START", "PLAN", "LOCATE", "PATCH_INTENT", "PATCH_APPLIED", "TEST",
    "GUARDRAIL_ALLOW", "GUARDRAIL_DENY", "PR_OPEN", "GIVE_UP",
    "KILL_SWITCH_TRIGGERED", "RESUMED", "INJECTION_SUSPECT", "RUN_END",
    "INFO", "ERROR", "FREEZE", "DISCARD", "FINDING", "HALT_REASON",
    "INJECTION_EXAMPLE", "REPAIR_ATTEMPT", "LOCATE_RETRY",
}

GENESIS_HASH = "0" * 64


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def compute_hash(prev_hash, body):
    return hashlib.sha256((prev_hash + _canonical(body)).encode("utf-8")).hexdigest()


def verify_chain(path):
    """Return (ok, n_events, error). ok=False if any hash/link mismatches."""
    prev = GENESIS_HASH
    n = 0
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError as exc:
                    return False, n, "line %d: invalid JSON (%s)" % (n + 1, exc)
                if rec.get("prev_hash") != prev:
                    return False, n, "line %d: prev_hash mismatch" % (n + 1)
                body = {k: v for k, v in rec.items() if k not in ("prev_hash", "hash")}
                if compute_hash(prev, body) != rec.get("hash"):
                    return False, n, "line %d: hash mismatch" % (n + 1)
                prev = rec["hash"]
                n += 1
    except FileNotFoundError:
        return False, 0, "trace file not found: %s" % path
    return True, n, ""


def verify_audit_report(path):
    """Standalone chain check for the ``--verify-audit`` CLI command.

    Returns (ok, n_events, message) where message is exactly
    ``CHAIN INTACT (N events)`` or ``TAMPERED at event K`` (K is the
    1-based index of the first event that fails verification).
    """
    if not os.path.exists(path):
        return False, 0, "ERROR: trace file not found: %s" % path
    ok, n, _err = verify_chain(path)
    if ok:
        return True, n, "CHAIN INTACT (%d events)" % n
    return False, n, "TAMPERED at event %d" % (n + 1)


class AuditTrail:
    def __init__(self, trace_path, status_path, run_id, issue):
        self.trace_path = trace_path
        self.status_path = status_path
        self.run_id = run_id
        self.issue = issue
        self.step = 0
        self.tokens_used = 0
        self.changed_files = []
        self.test_status = "not run"
        self.phase = "init"
        self._prev_hash = GENESIS_HASH
        self._lock = threading.Lock()
        os.makedirs(os.path.dirname(os.path.abspath(trace_path)), exist_ok=True)
        # Resume support: if the trace already exists, continue the chain.
        if os.path.exists(trace_path) and os.path.getsize(trace_path) > 0:
            with open(trace_path, "r", encoding="utf-8") as fh:
                lines = [ln for ln in fh.read().splitlines() if ln.strip()]
            if lines:
                last = json.loads(lines[-1])
                self._prev_hash = last["hash"]
                self.step = int(last.get("step", 0))
        self._write_status()

    def log(self, type_, actor, summary, reason, detail=None, cost_tokens=0):
        if type_ not in EVENT_TYPES:
            raise ValueError("unknown event type: %s" % type_)
        with self._lock:
            self.step += 1
            self.tokens_used += int(cost_tokens or 0)
            body = {
                "ts": datetime.now(timezone.utc).astimezone().isoformat(),
                "run_id": self.run_id,
                "issue": self.issue,
                "step": self.step,
                "type": type_,
                "actor": actor,
                "summary": summary,
                "reason": reason,
                "detail": detail or {},
                "cost": {"tokens": int(cost_tokens or 0)},
            }
            digest = compute_hash(self._prev_hash, body)
            rec = dict(body)
            rec["prev_hash"] = self._prev_hash
            rec["hash"] = digest
            with open(self.trace_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            self._prev_hash = digest
            self._write_status()
            return rec

    def note_files(self, files):
        for f in files:
            if f not in self.changed_files:
                self.changed_files.append(f)
        self._write_status()

    def set_phase(self, phase):
        self.phase = phase
        self._write_status()

    def set_test_status(self, status):
        self.test_status = status
        self._write_status()

    def _write_status(self):
        status = {
            "run_id": self.run_id,
            "issue": self.issue,
            "step": self.step,
            "phase": self.phase,
            "tokens_used": self.tokens_used,
            "changed_files": list(self.changed_files),
            "test_status": self.test_status,
            "updated_at": datetime.now(timezone.utc).astimezone().isoformat(),
            "trace_path": os.path.abspath(self.trace_path),
        }
        tmp = self.status_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(status, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self.status_path)
