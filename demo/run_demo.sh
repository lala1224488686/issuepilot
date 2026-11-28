#!/bin/sh
# One-command demo: run IssuePilot on seed issue 001 against the demo
# target repo. Default backend is the zero-cost deterministic mock;
# pass a backend name as $1 to use a real model, e.g.:
#   ./demo/run_demo.sh cli-sub2api
set -e
cd "$(dirname "$0")/.."
BACKEND="${1:-mock}"
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
python3 -m issuepilot run \
  --repo demo/target-repo \
  --issue demo/issues/001-slugify-bug.md \
  --config issuepilot.example.json \
  --backend "$BACKEND" \
  --traces-dir traces
echo
echo "Artifacts: see demo/.issuepilot-runs/ (plan.md / pr.md / trace.jsonl)"
echo "Exported trace: traces/ (latest run-001-*.jsonl)"
