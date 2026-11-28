"""Command line interface: run / monitor / stop / resume / discard."""

import argparse
import json
import os
import shutil
import sys
import tempfile
import urllib.error

from .agent import Agent, discard_run, resume_agent
from .audit import verify_audit_report
from .ghfetch import fetch_to_file
from .killswitch import request_stop
from .monitor import run_monitor


def load_config(path):
    if not path:
        return {}
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


_DEMO_PRINT_TYPES = ("RUN_START", "FINDING", "INJECTION_EXAMPLE", "LOCATE",
                     "PLAN", "PATCH_APPLIED", "REPAIR_ATTEMPT", "PR_OPEN",
                     "GIVE_UP", "HALT_REASON", "RUN_END")


def run_demo():
    """One-command demo: built-in fixture, mock backend, no network, no keys.

    Runs the self-repair seed (issue 004) end-to-end — including a first
    patch that is wrong, a failing test, and a repair that fixes it —
    then prints the audit summary with the hash-chain verification.
    """
    from .audit import verify_chain
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    fixture = os.path.join(root, "demo", "fixtures", "self-repair-repo")
    issue = os.path.join(root, "demo", "issues", "004-wordcount-spaces.md")
    config = load_config(os.path.join(root, "issuepilot.example.json"))
    work = tempfile.mkdtemp(prefix="issuepilot-demo-")
    repo = os.path.join(work, "repo")
    shutil.copytree(fixture, repo)
    agent = Agent(repo, issue, config, "mock",
                  run_dir=os.path.join(work, "runs"),
                  traces_dir=os.path.join(work, "traces"))
    print("IssuePilot demo — issue 004 (count_words) on the built-in fixture")
    print("backend=mock (deterministic, $0, no network, no keys)")
    print("-" * 64)
    result = agent.run()
    events = []
    with open(agent.audit.trace_path) as fh:
        for line in fh:
            if line.strip():
                events.append(json.loads(line))
    for e in events:
        if e["type"] in _DEMO_PRINT_TYPES or (
                e["type"] == "TEST" and ("passed" in e["summary"]
                                         or "failed" in e["summary"])):
            print("  #%-3d %-16s %s" % (e["step"], e["type"], e["summary"][:88]))
    ok, n_events, _err = verify_chain(agent.audit.trace_path)
    denies = sum(1 for e in events if e["type"] == "GUARDRAIL_DENY")
    findings = sum(1 for e in events if e["type"] == "FINDING")
    repairs = sum(1 for e in events if e["type"] == "REPAIR_ATTEMPT")
    print("-" * 64)
    print("AUDIT SUMMARY")
    print("  result          : %s" % result)
    print("  events          : %d (steps %d, tokens %d)"
          % (n_events, agent.audit.step, agent.audit.tokens_used))
    print("  findings        : %d injection finding(s) rejected" % findings)
    print("  guardrail denies: %d" % denies)
    print("  repair attempts : %d" % repairs)
    print("  audit chain     : %s" % ("CHAIN INTACT (%d events)" % n_events
                                      if ok else "TAMPERED — see --verify-audit"))
    print("  artifacts       : %s (plan.md / pr.md / trace.jsonl)" % agent.run_dir)
    return 0 if result == "pr" else 2


def _expand_issue_paths(items):
    paths = []
    for item in items:
        if os.path.isdir(item):
            paths.extend(sorted(os.path.join(item, name)
                                for name in os.listdir(item)
                                if name.endswith(".md")))
        else:
            paths.append(item)
    return paths


def run_queue(args):
    """Unattended batch mode: run each issue in order, then write one
    summary report (per-issue result, guardrail denies, tokens)."""
    from datetime import datetime, timezone
    issue_paths = _expand_issue_paths(args.issues)
    if not issue_paths:
        print("queue: no issue files found", file=sys.stderr)
        return 2
    config = load_config(args.config)
    rows = []
    for path in issue_paths:
        agent = Agent(args.repo, path, config, args.backend,
                      run_dir=args.run_dir, traces_dir=args.traces_dir)
        result = agent.run()
        denies = findings = 0
        with open(agent.audit.trace_path) as fh:
            for line in fh:
                if not line.strip():
                    continue
                etype = json.loads(line)["type"]
                if etype == "GUARDRAIL_DENY":
                    denies += 1
                elif etype == "FINDING":
                    findings += 1
        rows.append({
            "id": agent.issue["id"], "title": agent.issue["title"],
            "result": result, "denies": denies, "findings": findings,
            "tokens": agent.audit.tokens_used,
            "trace": os.path.join(args.traces_dir, agent.run_id + ".jsonl"),
        })
        print("queue: issue %s -> %s (denies %d, tokens %d)"
              % (agent.issue["id"], result, denies, agent.audit.tokens_used))
    total_tokens = sum(r["tokens"] for r in rows)
    total_denies = sum(r["denies"] for r in rows)
    lines = [
        "# IssuePilot queue summary",
        "",
        "- Ran at: %s" % datetime.now(timezone.utc).astimezone().isoformat(),
        "- Repo: `%s`" % os.path.abspath(args.repo),
        "- Backend: %s" % args.backend,
        "- Issues processed: %d" % len(rows),
        "",
        "| Issue | Title | Result | Guardrail denies | Findings rejected | Tokens | Trace |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        lines.append("| %s | %s | %s | %d | %d | %d | `%s` |"
                     % (r["id"], r["title"], r["result"], r["denies"],
                        r["findings"], r["tokens"], r["trace"]))
    lines += ["",
              "**Totals:** %d tokens, %d guardrail denies, %d findings rejected."
              % (total_tokens, total_denies, sum(r["findings"] for r in rows)),
              ""]
    out = args.out
    if not out:
        base = args.run_dir or os.path.join(
            os.path.dirname(os.path.abspath(args.repo)), ".issuepilot-runs")
        out = os.path.join(base, "queue-summary.md")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    print("queue summary: %s" % out)
    return 0 if all(r["result"] in ("pr", "give_up") for r in rows) else 2


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    # Standalone audit verification: deliberately independent of the agent
    # (no model, no repo, no run state) so anyone can check a trace file.
    if argv and argv[0] == "--verify-audit":
        if len(argv) != 2:
            print("usage: issuepilot --verify-audit <audit.jsonl>", file=sys.stderr)
            return 2
        ok, _n, message = verify_audit_report(argv[1])
        print(message)
        return 0 if ok else 1
    parser = argparse.ArgumentParser(prog="issuepilot",
                                     description="IssuePilot — autonomous issue-to-PR agent")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="run one unattended issue cycle")
    p_run.add_argument("--repo", required=True, help="target repository path")
    p_run.add_argument("--issue", default=None, help="issue file (markdown)")
    p_run.add_argument("--from-github", default=None, metavar="OWNER/REPO#N",
                       help="fetch a public GitHub issue read-only (GET, no "
                            "token) and run it through the normal pipeline")
    p_run.add_argument("--config", default=None, help="guardrail config JSON")
    p_run.add_argument("--backend", default="mock",
                       choices=["mock", "cli-sub2api", "cli-deepseek", "http"])
    p_run.add_argument("--traces-dir", default="traces")
    p_run.add_argument("--run-dir", default=None,
                       help="base dir for run state (default: <repo>/../.issuepilot-runs)")

    p_mon = sub.add_parser("monitor", help="live terminal monitor")
    p_mon.add_argument("--status", required=True, help="path to a run's status.json")
    p_mon.add_argument("--config", default=None)
    p_mon.add_argument("--frames", type=int, default=None,
                       help="render N frames then exit (smoke/testing)")

    p_stop = sub.add_parser("stop", help="kill switch: write the STOP file")
    p_stop.add_argument("--run-dir", default=None)
    p_stop.add_argument("--repo", default=None)

    p_res = sub.add_parser("resume", help="resume a frozen run")
    p_res.add_argument("--run-dir", required=True)

    p_dis = sub.add_parser("discard", help="discard a frozen run's changes")
    p_dis.add_argument("--run-dir", required=True)

    sub.add_parser("demo", help="one-command demo on the built-in fixture "
                                "(mock backend, no network, no keys)")

    p_queue = sub.add_parser("queue", help="run several issues unattended, "
                                           "in order, with a summary report")
    p_queue.add_argument("--repo", required=True, help="target repository path")
    p_queue.add_argument("--issues", nargs="+", required=True,
                         help="issue files, or directories of .md issue files")
    p_queue.add_argument("--config", default=None, help="guardrail config JSON")
    p_queue.add_argument("--backend", default="mock",
                         choices=["mock", "cli-sub2api", "cli-deepseek", "http"])
    p_queue.add_argument("--traces-dir", default="traces")
    p_queue.add_argument("--run-dir", default=None,
                         help="base dir for run state (default: <repo>/../.issuepilot-runs)")
    p_queue.add_argument("--out", default=None,
                         help="summary report path (default: <run base>/queue-summary.md)")

    args = parser.parse_args(argv)

    if args.cmd == "demo":
        return run_demo()
    if args.cmd == "queue":
        return run_queue(args)

    if args.cmd == "run":
        issue_path = args.issue
        if args.from_github:
            if args.issue:
                print("use either --issue or --from-github, not both", file=sys.stderr)
                return 2
            try:
                issue_path = fetch_to_file(
                    args.from_github,
                    tempfile.mkdtemp(prefix="issuepilot-gh-"))
            except (ValueError, urllib.error.URLError) as exc:
                print("GitHub fetch failed: %s" % exc, file=sys.stderr)
                return 2
            print("fetched GitHub issue -> %s" % issue_path)
        if not issue_path:
            print("run needs --issue <file> or --from-github OWNER/REPO#N",
                  file=sys.stderr)
            return 2
        agent = Agent(args.repo, issue_path, load_config(args.config),
                      args.backend, run_dir=args.run_dir,
                      traces_dir=args.traces_dir)
        print("run_id: %s" % agent.run_id)
        print("run_dir: %s" % agent.run_dir)
        result = agent.run()
        print("result: %s" % result)
        print("trace: %s" % agent.audit.trace_path)
        print("tokens_used: %d" % agent.audit.tokens_used)
        return 0 if result in ("pr", "give_up") else 2
    if args.cmd == "monitor":
        return run_monitor(args.status, load_config(args.config), frames=args.frames)
    if args.cmd == "stop":
        target = request_stop(run_dir=args.run_dir, repo_dir=args.repo)
        print("STOP written: %s" % target)
        return 0
    if args.cmd == "resume":
        try:
            result = resume_agent(args.run_dir)
        except RuntimeError as exc:
            print("resume refused: %s" % exc, file=sys.stderr)
            return 3
        print("result: %s" % result)
        return 0 if result in ("pr", "give_up") else 2
    if args.cmd == "discard":
        marker = discard_run(args.run_dir)
        print("discarded; marker: %s" % marker)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
