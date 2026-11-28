"""Live monitor: read-only terminal panel fed by the audit trail.

Reads ``status.json`` + the tail of the trace file (the same source the
audit trail writes — monitoring can never diverge from the record). Refreshes
once per second with ANSI escapes. Keys: ``q`` quit, ``k`` kill switch
(writes the STOP file through the shared stop channel). The monitor never
writes anything else and never influences the agent except via STOP.
"""

import json
import os
import sys
import time

from .killswitch import request_stop

GREEN, RED, YELLOW, RESET, DIM = "\033[32m", "\033[31m", "\033[33m", "\033[0m", "\033[2m"


def _bar(used, limit, width=24):
    if not limit:
        return "[" + "?" * width + "]"
    frac = min(1.0, used / float(limit))
    filled = int(frac * width)
    color = RED if frac >= 0.9 else (YELLOW if frac >= 0.7 else GREEN)
    return "%s[%s%s]%s %s/%s" % (color, "#" * filled, "-" * (width - filled), RESET, used, limit)


def _read_status(status_path):
    try:
        with open(status_path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {}


def _tail_events(trace_path, n=8):
    try:
        with open(trace_path, "r", encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return []
    events = []
    for ln in lines[-n:]:
        try:
            events.append(json.loads(ln))
        except json.JSONDecodeError:
            continue
    return events


def render(status, events, config, started_at):
    cfg = config or {}
    elapsed = int(time.time() - started_at)
    out = ["\033[H\033[2J", "IssuePilot — live monitor  (q quit, k kill switch)", "=" * 64]
    out.append("Issue: %s    Step: %s    Phase: %s" % (
        status.get("issue", "?"), status.get("step", 0), status.get("phase", "?")))
    out.append("Steps : " + _bar(status.get("step", 0), cfg.get("max_steps", 60)))
    out.append("Tokens: " + _bar(status.get("tokens_used", 0), cfg.get("max_tokens", 200000)))
    out.append("Time  : " + _bar(elapsed, cfg.get("max_wall_seconds", 1500)) + " s")
    changed = status.get("changed_files") or []
    out.append("Changed files (%d): %s" % (len(changed), ", ".join(changed) or "none"))
    out.append("Last test result: %s" % status.get("test_status", "not run"))
    out.append("-" * 64)
    out.append("Recent actions:")
    for ev in events:
        line = "  #%s %-22s %s" % (ev.get("step"), ev.get("type"), ev.get("summary", "")[:70])
        if ev.get("type") in ("GUARDRAIL_DENY", "HALT_REASON"):
            line = RED + line + RESET
        elif ev.get("type") in ("KILL_SWITCH_TRIGGERED", "INJECTION_SUSPECT", "FINDING"):
            line = YELLOW + line + RESET
        out.append(line)
    out.append(DIM + "source: %s" % status.get("trace_path", "") + RESET)
    return "\n".join(out)


def run_monitor(status_path, config=None, frames=None):
    trace_path = status_path.replace("status.json", "trace.jsonl")
    run_dir = os.path.dirname(os.path.abspath(status_path))
    started_at = time.time()
    tty = sys.stdin.isatty()
    old_term = None
    if tty:
        import termios, tty as tty_mod
        old_term = termios.tcgetattr(sys.stdin.fileno())
        tty_mod.setcbreak(sys.stdin.fileno())
    count = 0
    try:
        while True:
            status = _read_status(status_path)
            events = _tail_events(status.get("trace_path", trace_path))
            sys.stdout.write(render(status, events, config, started_at) + "\n")
            sys.stdout.flush()
            count += 1
            if frames is not None and count >= frames:
                break
            if tty:
                import select
                r, _, _ = select.select([sys.stdin], [], [], 1.0)
                if r:
                    ch = sys.stdin.read(1)
                    if ch == "q":
                        break
                    if ch == "k":
                        path = request_stop(run_dir=run_dir)
                        sys.stdout.write("\nSTOP written: %s\n" % path)
                        break
            else:
                time.sleep(1.0)
                if frames is None and count >= 3:
                    break  # non-tty smoke mode: a few frames, then exit
    finally:
        if tty and old_term is not None:
            import termios
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, old_term)
    return 0
