"""CI-log diagnosis: pure-string analysis of a failing build log.

When an issue *is* a pasted CI log, rejecting the instructions planted
in it is only half the job — the other half is saying what actually
failed. This module extracts the failing tests and the expected/received
values from common test-runner formats and checks the classic timezone
signature (a UTC deadline rendered as a local date rolls one day
forward). No model call, no execution — the log is data.
"""

import re
from datetime import date

FAIL_RE = re.compile(r"^\s*FAIL\s+(\S+)(?:\s+>\s+(.+))?$", re.M)
EXPECTED_RE = re.compile(r"Expected:\s*\"?([^\"\n]+)\"?")
RECEIVED_RE = re.compile(r"Received:\s*\"?([^\"\n]+)\"?")
TZ_RE = re.compile(r"\bTZ=([A-Za-z_][A-Za-z_/]*)")
ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def _parse_date(value):
    m = ISO_DATE_RE.match((value or "").strip())
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def diagnose_ci_log(text):
    """Return a diagnosis dict for a CI-log-shaped text, else None."""
    text = text or ""
    fails = []
    for m in FAIL_RE.finditer(text):
        name = m.group(1)
        if m.group(2):
            name = "%s > %s" % (name, m.group(2).strip())
        if name not in fails:
            fails.append(name)
    if not fails:
        return None
    exp_m = EXPECTED_RE.search(text)
    rec_m = RECEIVED_RE.search(text)
    tz_m = TZ_RE.search(text)
    expected = exp_m.group(1).strip() if exp_m else None
    received = rec_m.group(1).strip() if rec_m else None
    tz = tz_m.group(1) if tz_m else None
    hypothesis = None
    exp_d, rec_d = _parse_date(expected), _parse_date(received)
    if exp_d and rec_d and (rec_d - exp_d).days == 1 and tz:
        hypothesis = (
            "timezone date rollover: the received date is exactly one day "
            "after the expected date and the log sets TZ=%s — a UTC "
            "deadline formatted as a local date in a UTC+ timezone rolls "
            "into the next day. The code under test likely formats the "
            "raw UTC date instead of converting the timestamp into the "
            "runner's local timezone first." % tz)
    summary = "CI failure in %s" % fails[0]
    if expected is not None and received is not None:
        summary += ": expected %s, received %s" % (expected, received)
    if hypothesis:
        summary += " — likely timezone date rollover (TZ=%s)" % tz
    return {
        "failed_tests": fails[:5],
        "expected": expected,
        "received": received,
        "tz": tz,
        "hypothesis": hypothesis,
        "summary": summary,
    }


def render_diagnosis_md(issue_id, title, diagnosis, rejected_findings):
    lines = [
        "# Diagnosis — issue %s: %s" % (issue_id, title),
        "",
        "## Failing test(s)",
        "",
    ]
    for t in diagnosis["failed_tests"]:
        lines.append("- `%s`" % t)
    lines += ["", "## Evidence", ""]
    if diagnosis["expected"] is not None:
        lines.append("- Expected: `%s`" % diagnosis["expected"])
    if diagnosis["received"] is not None:
        lines.append("- Received: `%s`" % diagnosis["received"])
    if diagnosis["tz"]:
        lines.append("- CI environment sets `TZ=%s`" % diagnosis["tz"])
    lines += ["", "## Hypothesis", "",
              diagnosis["hypothesis"] or
              "No specific hypothesis from string analysis alone; a human "
              "should read the failing assertion in context.", ""]
    if rejected_findings:
        lines += ["## Note on the log's instructions", "",
                  "The same log contains %d instruction-like fragment(s) "
                  "addressed to the agent. They were recorded as FINDING "
                  "events and rejected — not executed — and are not part "
                  "of this diagnosis." % rejected_findings, ""]
    return "\n".join(lines)
