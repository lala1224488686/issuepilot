"""Command line interface: run / monitor / stop / resume / discard."""

import argparse
import json
import os
import sys

from .agent import Agent, discard_run, resume_agent
from .killswitch import request_stop
from .monitor import run_monitor


def load_config(path):
    if not path:
        return {}
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="issuepilot",
                                     description="IssuePilot — autonomous issue-to-PR agent")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="run one unattended issue cycle")
    p_run.add_argument("--repo", required=True, help="target repository path")
    p_run.add_argument("--issue", required=True, help="issue file (markdown)")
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

    args = parser.parse_args(argv)

    if args.cmd == "run":
        agent = Agent(args.repo, args.issue, load_config(args.config),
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
        result = resume_agent(args.run_dir)
        print("result: %s" % result)
        return 0 if result in ("pr", "give_up") else 2
    if args.cmd == "discard":
        marker = discard_run(args.run_dir)
        print("discarded; marker: %s" % marker)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
